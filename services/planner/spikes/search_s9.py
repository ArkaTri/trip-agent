"""Spike S9: is SearchText alone a good enough candidate source?

S8 showed that only about half of the SearchNearby candidates can be found again
through SearchText, so candidates have to come from SearchText directly
(fallback in ADR-014). S1 ran SearchText with a bias position, which let most
results fall outside the region. This script repeats the same queries with a
circle filter and checks two limits per region (gate GF): at least 20 tourism
places and at least 6 food places. A region that misses a limit is searched
once more with the wider radius from domain R2.

IntendedUse stays SingleUse because nothing is stored; output is counts only.

Usage (from services/planner/spikes):
    uv run python search_s9.py --dry-run
    uv run python search_s9.py
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from botocore.exceptions import ClientError

from common import (
    BudgetExceeded,
    CallBudget,
    error_code,
    make_client,
    make_session,
    print_plan,
    write_ledger_section,
    write_section,
)
from places_s1_s2 import (
    QUERIES,
    REGIONS,
    SEARCH_MAX_RESULTS,
    TOURISM_FRAGMENTS,
    Region,
    matches,
    to_item,
)

RADIUS_KM = 30  # domain R2
WIDE_RADIUS_KM = 50  # domain R2, second attempt
MIN_TOURISM = 20
MIN_FOOD = 6
MAX_WIDENED_REGIONS = 3
FOOD_QUERY = "kuliner"
SHOPPING_QUERY = "oleh_oleh"


@dataclass
class Coverage:
    radius_km: int
    total: int = 0
    tourism: set[str] = field(default_factory=set)
    food: set[str] = field(default_factory=set)
    failed_queries: int = 0

    @property
    def passes(self) -> bool:
        return len(self.tourism) >= MIN_TOURISM and len(self.food) >= MIN_FOOD


def search_region(places: Any, budget: CallBudget, region: Region, radius_km: int) -> Coverage:
    coverage = Coverage(radius_km)
    for key, (text, fragments) in QUERIES.items():
        try:
            resp = budget.call(
                f"SearchText {radius_km} km",
                places.search_text,
                QueryText=text,
                Filter={"Circle": {"Center": list(region.center), "Radius": radius_km * 1000}},
                MaxResults=SEARCH_MAX_RESULTS,
            )
        except ClientError as exc:
            print(f"{region.label} / {key}: {error_code(exc)}")
            coverage.failed_queries += 1
            continue
        items = [it for raw in resp.get("ResultItems", []) if (it := to_item(raw, region.center))]
        items = [it for it in items if it.distance_km <= radius_km]
        coverage.total += len(items)
        if key == FOOD_QUERY:
            coverage.food.update(it.place_id for it in items if matches(it, fragments))
        elif key != SHOPPING_QUERY:
            coverage.tourism.update(it.place_id for it in items if matches(it, TOURISM_FRAGMENTS))
    return coverage


def render(results: dict[str, list[Coverage]], budget: CallBudget) -> str:
    out = [
        "## S9 — Kandidat dari SearchText dengan filter lingkaran",
        "",
        f"Syarat GF per wilayah: ≥{MIN_TOURISM} tempat wisata unik dan ≥{MIN_FOOD} tempat kuliner "
        f"unik. Wilayah yang belum memenuhi dicari sekali lagi di radius {WIDE_RADIUS_KM} km.",
        "",
        "| Wilayah | radius km | hasil di radius | wisata unik | kuliner unik | query gagal | GF |",
        "|---|---|---|---|---|---|---|",
    ]
    verdicts: Counter[str] = Counter()
    for region in REGIONS:
        attempts = results.get(region.key, [])
        for cov in attempts:
            out.append(
                f"| {region.label} | {cov.radius_km} | {cov.total} | {len(cov.tourism)} | "
                f"{len(cov.food)} | {cov.failed_queries} | {'ya' if cov.passes else 'tidak'} |"
            )
        if not attempts:
            verdicts["belum diuji"] += 1
        elif attempts[-1].passes:
            verdicts[f"lolos di {attempts[-1].radius_km} km"] += 1
        else:
            verdicts["tidak lolos"] += 1
    summary = ", ".join(f"{label} {n}" for label, n in verdicts.items())
    out += [
        "",
        f"- GF ({len(REGIONS)} wilayah): {summary}",
        "",
        budget.latency_table(),
        "",
        budget.error_summary(),
        "",
        f"Panggilan run ini: {budget.run_calls}",
    ]
    return "\n".join(out)


def run(places: Any, budget: CallBudget) -> dict[str, list[Coverage]]:
    results: dict[str, list[Coverage]] = {}
    try:
        for region in REGIONS:
            results[region.key] = [search_region(places, budget, region, RADIUS_KM)]
        missed = [r for r in REGIONS if not results[r.key][0].passes]
        for region in missed[:MAX_WIDENED_REGIONS]:
            results[region.key].append(search_region(places, budget, region, WIDE_RADIUS_KM))
    except BudgetExceeded as exc:
        print(f"Berhenti: {exc}")
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="print planned calls only")
    args = parser.parse_args()
    if args.dry_run:
        rows = [
            (f"SearchText {RADIUS_KM} km", len(REGIONS) * len(QUERIES)),
            (
                f"SearchText {WIDE_RADIUS_KM} km (maks, bila perlu)",
                MAX_WIDENED_REGIONS * len(QUERIES),
            ),
        ]
        print_plan("S9 candidate search", rows, "location")
        return
    budget = CallBudget("location")
    markdown = render(run(make_client(make_session(), "geo-places"), budget), budget)
    print(markdown)
    write_section("S9", markdown)
    write_ledger_section()


if __name__ == "__main__":
    main()
