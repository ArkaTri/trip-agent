"""Spike S8: can a chosen candidate be found again through SearchText + Storage?

SearchNearby is the candidate source, but only SearchText accepts
IntendedUse=Storage in the GrabMaps regions (ADR-014). For a sample of
candidates per region this script searches the candidate name again inside a
small circle and checks whether the same PlaceId comes back (gate GE, 80%).
It also counts food candidates per region, which S1 did not cover.

Names and PlaceIds are compared in memory only; output is aggregated counts.

Usage (from services/planner/spikes):
    uv run python resolve_s8.py --dry-run
    uv run python resolve_s8.py
"""

from __future__ import annotations

import argparse
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from botocore.exceptions import ClientError

from common import (
    LIMITS,
    BudgetExceeded,
    CallBudget,
    error_code,
    haversine_km,
    make_client,
    make_session,
    pct,
    print_plan,
    write_ledger_section,
    write_section,
)
from places_s1_s2 import (
    NEARBY_MAX_RESULTS,
    NEARBY_TOURISM_CATEGORIES,
    RADIUS_KM,
    REGIONS,
    Region,
)

# Food category ids observed in the S1 taxonomy.
FOOD_CATEGORIES = ["restaurant", "casual_dining", "food_market-stall"]

SAMPLE_TOURISM = 7
SAMPLE_FOOD = 3
RESOLVE_RADIUS_M = 1000
RESOLVE_MAX_RESULTS = 10
NEAR_KM = 0.1
GATE = 0.80
MAX_CONSECUTIVE_ERRORS = 3

OUTCOMES = {
    "same_id": "PlaceId sama",
    "same_name": "nama sama ≤100 m, PlaceId beda",
    "other": "hanya tempat lain",
    "empty": "0 hasil",
    "error": "error API",
}


@dataclass(frozen=True)
class Candidate:
    place_id: str
    title: str
    position: tuple[float, float]  # (lng, lat)


@dataclass
class RegionStats:
    tourism: int = 0
    food: int = 0
    outcomes: dict[str, Counter[str]] = field(
        default_factory=lambda: {"wisata": Counter(), "kuliner": Counter()}
    )


def normalize(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def to_candidate(raw: dict[str, Any]) -> Candidate | None:
    position = raw.get("Position")
    if not raw.get("PlaceId") or not raw.get("Title") or not position:
        return None
    return Candidate(raw["PlaceId"], raw["Title"], (position[0], position[1]))


def evenly_spaced(items: list[Candidate], n: int) -> list[Candidate]:
    """Deterministic sample across the whole list instead of only the nearest results."""
    if len(items) <= n:
        return items
    step = len(items) / n
    return [items[int(i * step)] for i in range(n)]


def classify(candidate: Candidate, results: list[dict[str, Any]]) -> str:
    if not results:
        return "empty"
    if any(raw.get("PlaceId") == candidate.place_id for raw in results):
        return "same_id"
    for raw in results:
        found = to_candidate(raw)
        if (
            found
            and normalize(found.title) == normalize(candidate.title)
            and haversine_km(found.position, candidate.position) <= NEAR_KM
        ):
            return "same_name"
    return "other"


def plan_rows() -> list[tuple[str, int]]:
    n = len(REGIONS)
    return [
        (f"SearchNearby kategori wisata ({n} wilayah)", n),
        (f"SearchNearby kategori kuliner ({n} wilayah)", n),
        (
            f"SearchText + Storage ({n} wilayah x {SAMPLE_TOURISM + SAMPLE_FOOD} tempat)",
            n * (SAMPLE_TOURISM + SAMPLE_FOOD),
        ),
    ]


class Spike:
    def __init__(self, places: Any, budget: CallBudget) -> None:
        self.places = places
        self.budget = budget
        self.stats = {r.key: RegionStats() for r in REGIONS}
        self.buckets: Counter[str] = Counter()
        self.stopped = ""
        self.complete = False

    def nearby(self, region: Region, categories: list[str]) -> list[Candidate]:
        try:
            resp = self.budget.call(
                "SearchNearby",
                self.places.search_nearby,
                QueryPosition=list(region.center),
                QueryRadius=int(RADIUS_KM * 1000),
                MaxResults=NEARBY_MAX_RESULTS,
                Filter={"IncludeCategories": categories},
            )
        except ClientError:
            return []
        found = [c for raw in resp.get("ResultItems", []) if (c := to_candidate(raw))]
        return [c for c in found if haversine_km(region.center, c.position) <= RADIUS_KM]

    def resolve(self, candidate: Candidate) -> str:
        try:
            resp = self.budget.call(
                "SearchText+Storage",
                self.places.search_text,
                QueryText=candidate.title,
                Filter={"Circle": {"Center": list(candidate.position), "Radius": RESOLVE_RADIUS_M}},
                MaxResults=RESOLVE_MAX_RESULTS,
                IntendedUse="Storage",
            )
        except ClientError as exc:
            self.stopped = error_code(exc)
            return "error"
        self.buckets[str(resp.get("PricingBucket", "—"))] += 1
        return classify(candidate, resp.get("ResultItems", []))

    def run(self) -> None:
        """Resolve the sample of every region; ``complete`` stays False after an early stop."""
        errors_in_a_row = 0
        for region in REGIONS:
            stats = self.stats[region.key]
            tourism = self.nearby(region, NEARBY_TOURISM_CATEGORIES)
            food = self.nearby(region, FOOD_CATEGORIES)
            stats.tourism, stats.food = len(tourism), len(food)
            samples = {
                "wisata": evenly_spaced(tourism, SAMPLE_TOURISM),
                "kuliner": evenly_spaced(food, SAMPLE_FOOD),
            }
            for kind, candidates in samples.items():
                for candidate in candidates:
                    outcome = self.resolve(candidate)
                    stats.outcomes[kind][outcome] += 1
                    errors_in_a_row = errors_in_a_row + 1 if outcome == "error" else 0
                    if errors_in_a_row >= MAX_CONSECUTIVE_ERRORS:
                        # A persistent error would spend the remaining quota for nothing.
                        print(f"Berhenti: {errors_in_a_row} error berturut-turut ({self.stopped})")
                        return
        self.complete = not self.budget.errors


def render(spike: Spike) -> str:
    out = [
        "## S8 — Kandidat kuliner dan pencarian ulang tempat terpilih",
        "",
        f"Sampel merata dari hasil `SearchNearby` (≤{RADIUS_KM:.0f} km), lalu `SearchText` + "
        f"`IntendedUse=Storage` dengan nama tempat di lingkaran {RESOLVE_RADIUS_M} m.",
        "",
        "| Wilayah | kandidat wisata | kandidat kuliner | " + " | ".join(OUTCOMES.values()) + " |",
        "|" + "---|" * (len(OUTCOMES) + 3),
    ]
    by_kind: dict[str, Counter[str]] = {"wisata": Counter(), "kuliner": Counter()}
    for region in REGIONS:
        stats = spike.stats[region.key]
        row: Counter[str] = Counter()
        for kind, counts in stats.outcomes.items():
            row.update(counts)
            by_kind[kind].update(counts)
        cells = " | ".join(str(row[key]) for key in OUTCOMES)
        out.append(f"| {region.label} | {stats.tourism} | {stats.food} | {cells} |")

    out.append("")
    for kind, counts in by_kind.items():
        n = counts.total()
        out.append(f"- PlaceId sama, {kind}: {counts['same_id']}/{n} ({pct(counts['same_id'], n)})")
    total = by_kind["wisata"] + by_kind["kuliner"]
    n = total.total()
    if not spike.complete or not n:
        verdict = "belum bisa diputuskan (ada error API atau run berhenti lebih awal)"
    else:
        verdict = "lolos" if total["same_id"] / n >= GATE else "tidak lolos"
    buckets = ", ".join(f"`{k}` {v}" for k, v in spike.buckets.items()) or "—"
    out += [
        f"- GE (PlaceId sama ≥{GATE:.0%}): {verdict} — {total['same_id']}/{n} "
        f"({pct(total['same_id'], n)})",
        f"- PricingBucket `SearchText` + `Storage`: {buckets}",
        "",
        spike.budget.latency_table(),
        "",
        spike.budget.error_summary(),
        "",
        f"Panggilan run ini: {spike.budget.run_calls}",
    ]
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="print planned calls only")
    args = parser.parse_args()
    if args.dry_run:
        print_plan("S8 resolve", plan_rows(), "location")
        return
    budget = CallBudget("location")
    needed = sum(n for _, n in plan_rows())
    if budget.remaining() < needed:
        raise SystemExit(
            f"Kuota tersisa {budget.remaining()} dari {LIMITS['location']}, butuh {needed}."
        )
    spike = Spike(make_client(make_session(), "geo-places"), budget)
    try:
        spike.run()
    except BudgetExceeded as exc:
        print(f"Berhenti: {exc}")
    markdown = render(spike)
    print(markdown)
    write_section("S8", markdown)
    write_ledger_section()


if __name__ == "__main__":
    main()
