"""Spike S1 + S2: GrabMaps place coverage and opening-hours availability.

S1 answers "are there enough relevant candidates per destination?" (gate GA),
S2 answers "how often do places carry opening hours?" (gate GB). A few probe
calls first check which operations and parameters the GrabMaps regions accept,
because the API reference says GetPlace in ap-southeast-1 supports neither
opening hours, contacts nor IntendedUse.

Responses are processed in memory only; output is aggregated counts.

Usage (from services/planner/spikes):
    uv run python places_s1_s2.py --dry-run
    uv run python places_s1_s2.py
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
    haversine_km,
    make_client,
    make_session,
    pct,
    print_plan,
    write_ledger_section,
    write_section,
)

RADIUS_KM = 30.0  # domain R2
SEARCH_MAX_RESULTS = 50
NEARBY_MAX_RESULTS = 100
GETPLACE_PER_REGION = 20
MAX_CONSECUTIVE_ERRORS = 3


@dataclass(frozen=True)
class Region:
    key: str
    label: str
    geocode_text: str
    center: tuple[float, float]  # (lng, lat) of a public landmark, written by hand


REGIONS = [
    Region("batu", "Batu", "Kota Batu, Jawa Timur", (112.5266, -7.8713)),
    Region("bromo", "Bromo", "Gunung Bromo, Jawa Timur", (112.9580, -7.9310)),
    Region("lembang", "Lembang", "Lembang, Jawa Barat", (107.6170, -6.8115)),
    Region("yogyakarta", "Yogyakarta", "Yogyakarta", (110.3671, -7.7829)),
    Region("banyuwangi", "Banyuwangi", "Banyuwangi, Jawa Timur", (114.3700, -8.2135)),
]

# Query text per activity category (domain T8) and the category-id fragments that
# count as a match for it. Fragments are a heuristic; the run also reports the
# most common category ids so the mapping can be checked.
QUERIES: dict[str, tuple[str, tuple[str, ...]]] = {
    "alam": (
        "wisata alam air terjun",
        ("park", "nature", "waterfall", "forest", "garden", "lake", "mountain", "natural", "camp"),
    ),
    "pantai": ("pantai", ("beach", "coast", "bay")),
    "hiburan": (
        "taman hiburan kebun binatang",
        ("amusement", "theme", "zoo", "water_park", "recreation", "aquarium", "entertainment"),
    ),
    "museum": ("museum", ("museum", "gallery", "exhibition")),
    "budaya": (
        "candi situs budaya",
        (
            "temple",
            "historic",
            "monument",
            "heritage",
            "cultural",
            "landmark",
            "religious",
            "palace",
        ),
    ),
    "viewpoint": (
        "bukit tempat wisata pemandangan",
        ("viewpoint", "scenic", "lookout", "hill", "tourist", "attraction", "mountain"),
    ),
    "kuliner": (
        "kuliner restoran",
        ("restaurant", "food", "cafe", "coffee", "eat", "dining", "bakery"),
    ),
    "oleh_oleh": (
        "oleh-oleh",
        ("shop", "store", "souvenir", "market", "gift", "bakery", "mall", "retail"),
    ),
}

TOURISM_FRAGMENTS = tuple(
    sorted(
        {f for k, (_, frags) in QUERIES.items() if k not in ("kuliner", "oleh_oleh") for f in frags}
    )
)


@dataclass
class Item:
    place_id: str
    distance_km: float
    category_ids: tuple[str, ...]
    has_hours: bool
    has_contacts: bool


@dataclass
class RegionResult:
    by_query: dict[str, list[Item]] = field(default_factory=dict)
    nearby: list[Item] = field(default_factory=list)
    nearby_filtered: list[Item] = field(default_factory=list)
    geocode_offset_km: float | None = None
    details: list[dict[str, bool]] = field(default_factory=list)
    detail_fields: Counter[str] = field(default_factory=Counter)


@dataclass
class Probe:
    name: str
    outcome: str = "tidak dijalankan"


def to_item(raw: dict[str, Any], center: tuple[float, float]) -> Item | None:
    position = raw.get("Position")
    if not raw.get("PlaceId") or not position:
        return None
    contacts = raw.get("Contacts") or {}
    return Item(
        place_id=raw["PlaceId"],
        distance_km=haversine_km(center, (position[0], position[1])),
        category_ids=tuple(c.get("Id", "") for c in raw.get("Categories") or []),
        has_hours=bool(raw.get("OpeningHours")),
        has_contacts=any(bool(v) for v in contacts.values()),
    )


# "park" also matches parking garages; those are never activity candidates.
EXCLUDED_FRAGMENTS = ("parking",)


def matches(item: Item, fragments: tuple[str, ...]) -> bool:
    return any(
        frag in cid.lower() and not any(x in cid.lower() for x in EXCLUDED_FRAGMENTS)
        for cid in item.category_ids
        for frag in fragments
    )


def relevant(items: list[Item]) -> list[Item]:
    return [i for i in items if i.distance_km <= RADIUS_KM and i.category_ids]


def plan_rows() -> list[tuple[str, int]]:
    n = len(REGIONS)
    return [
        ("Probe Geocode (1 per wilayah)", n),
        ("Probe GetPlace AdditionalFeatures=Contact", 1),
        ("Probe GetPlace IntendedUse=Storage", 1),
        ("Probe SearchText IntendedUse=Storage", 1),
        (f"S1 SearchText ({n} wilayah x {len(QUERIES)} kategori)", n * len(QUERIES)),
        (f"S1 SearchNearby ({n} wilayah x 2)", n * 2),
        (f"S2 GetPlace ({n} wilayah x {GETPLACE_PER_REGION})", n * GETPLACE_PER_REGION),
    ]


class Spike:
    def __init__(self) -> None:
        session = make_session()
        self.places = make_client(session, "geo-places")
        self.budget = CallBudget("location")
        self.results: dict[str, RegionResult] = {r.key: RegionResult() for r in REGIONS}
        self.unsupported: dict[str, str] = {}
        self.consecutive_errors: Counter[str] = Counter()
        self.probes = {
            "geocode": Probe("Geocode"),
            "nearby": Probe("SearchNearby (tanpa filter)"),
            "nearby_filter": Probe("SearchNearby + IncludeCategories"),
            "getplace_contact": Probe("GetPlace AdditionalFeatures=[Contact]"),
            "getplace_storage": Probe("GetPlace IntendedUse=Storage"),
            "search_storage": Probe("SearchText IntendedUse=Storage"),
        }

    def _try(self, probe_key: str | None, op: str, fn: Any, **kwargs: Any) -> dict[str, Any] | None:
        """Call once; on API error record it and, for probes, stop using that operation."""
        if op in self.unsupported:
            return None
        try:
            response = self.budget.call(op, fn, **kwargs)
        except ClientError as exc:
            code = error_code(exc)
            self.consecutive_errors[op] += 1
            if probe_key:
                self.probes[probe_key].outcome = f"ditolak ({code})"
                self.unsupported[op] = code
            elif self.consecutive_errors[op] >= MAX_CONSECUTIVE_ERRORS:
                # A persistent error (access, validation) would burn the budget for nothing.
                self.unsupported[op] = code
                print(f"{op}: {MAX_CONSECUTIVE_ERRORS} error berturut-turut ({code}), dihentikan")
            return None
        self.consecutive_errors[op] = 0
        if probe_key and self.probes[probe_key].outcome == "tidak dijalankan":
            self.probes[probe_key].outcome = "diterima"
        return response

    def run_geocode(self) -> None:
        for region in REGIONS:
            resp = self._try(
                "geocode",
                "Geocode",
                self.places.geocode,
                QueryText=region.geocode_text,
                MaxResults=1,
                Filter={"IncludeCountries": ["IDN"]},
            )
            if resp and resp.get("ResultItems"):
                pos = resp["ResultItems"][0].get("Position")
                if pos:
                    self.results[region.key].geocode_offset_km = haversine_km(
                        region.center, (pos[0], pos[1])
                    )

    def run_search(self) -> None:
        for region in REGIONS:
            res = self.results[region.key]
            for key, (text, _) in QUERIES.items():
                resp = self._try(
                    None,
                    "SearchText",
                    self.places.search_text,
                    QueryText=text,
                    BiasPosition=list(region.center),
                    MaxResults=SEARCH_MAX_RESULTS,
                )
                raw_items = (resp or {}).get("ResultItems", [])
                res.by_query[key] = [it for raw in raw_items if (it := to_item(raw, region.center))]

    def tourism_category_ids(self) -> list[str]:
        counts: Counter[str] = Counter()
        for res in self.results.values():
            for items in res.by_query.values():
                for item in items:
                    for cid in item.category_ids:
                        if any(frag in cid.lower() for frag in TOURISM_FRAGMENTS):
                            counts[cid] += 1
        return [cid for cid, _ in counts.most_common(10)]

    def run_nearby(self) -> None:
        include = self.tourism_category_ids()
        for region in REGIONS:
            res = self.results[region.key]
            base = {
                "QueryPosition": list(region.center),
                "QueryRadius": int(RADIUS_KM * 1000),
                "MaxResults": NEARBY_MAX_RESULTS,
            }
            resp = self._try("nearby", "SearchNearby", self.places.search_nearby, **base)
            res.nearby = [
                it
                for raw in (resp or {}).get("ResultItems", [])
                if (it := to_item(raw, region.center))
            ]
            if include and "SearchNearby" not in self.unsupported:
                resp = self._try(
                    "nearby_filter",
                    "SearchNearbyFiltered",
                    self.places.search_nearby,
                    Filter={"IncludeCategories": include},
                    **base,
                )
                res.nearby_filtered = [
                    it
                    for raw in (resp or {}).get("ResultItems", [])
                    if (it := to_item(raw, region.center))
                ]

    def pick_for_details(self, region_key: str) -> list[str]:
        """Round-robin over query categories so every category is represented."""
        res = self.results[region_key]
        queues: dict[str, list[str]] = {}
        for key, (_, frags) in QUERIES.items():
            rel = relevant(res.by_query.get(key, []))
            ordered = [i for i in rel if matches(i, frags)] + [
                i for i in rel if not matches(i, frags)
            ]
            queues[key] = [i.place_id for i in ordered]
        chosen: list[str] = []
        while len(chosen) < GETPLACE_PER_REGION and any(queues.values()):
            for queue in queues.values():
                while queue and queue[0] in chosen:
                    queue.pop(0)
                if queue and len(chosen) < GETPLACE_PER_REGION:
                    chosen.append(queue.pop(0))
        return chosen

    def run_probes_on_place(self) -> None:
        sample = next((ids[0] for r in REGIONS if (ids := self.pick_for_details(r.key))), None)
        if sample is None:
            return
        resp = self._try(
            "getplace_contact",
            "GetPlace+Contact",
            self.places.get_place,
            PlaceId=sample,
            AdditionalFeatures=["Contact"],
        )
        if resp is not None:
            hours = "ada" if resp.get("OpeningHours") else "tidak ada"
            self.probes["getplace_contact"].outcome = f"diterima; OpeningHours {hours} (1 tempat)"
        self._try(
            "getplace_storage",
            "GetPlace+Storage",
            self.places.get_place,
            PlaceId=sample,
            IntendedUse="Storage",
        )
        first = REGIONS[0]
        self._try(
            "search_storage",
            "SearchText+Storage",
            self.places.search_text,
            QueryText=QUERIES["alam"][0],
            BiasPosition=list(first.center),
            MaxResults=1,
            IntendedUse="Storage",
        )

    def run_details(self) -> None:
        for region in REGIONS:
            res = self.results[region.key]
            for place_id in self.pick_for_details(region.key):
                resp = self._try(None, "GetPlace", self.places.get_place, PlaceId=place_id)
                if not resp:
                    continue
                contacts = resp.get("Contacts") or {}
                res.detail_fields.update(
                    k for k, v in resp.items() if k != "ResponseMetadata" and v
                )
                res.details.append(
                    {
                        "hours": bool(resp.get("OpeningHours")),
                        "contacts": any(bool(v) for v in contacts.values()),
                        "categories": bool(resp.get("Categories")),
                        "food": bool(resp.get("FoodTypes")),
                        "timezone": bool(resp.get("TimeZone")),
                    }
                )

    def run(self) -> None:
        steps = [
            self.run_geocode,
            self.run_search,
            self.run_nearby,
            self.run_probes_on_place,
            self.run_details,
        ]
        try:
            for step in steps:
                step()
        except BudgetExceeded as exc:
            print(f"Berhenti: {exc}")


def render(spike: Spike) -> str:
    out: list[str] = ["## S1 + S2 — Data tempat dan jam buka (GrabMaps, ap-southeast-1)", ""]
    out += ["### Uji dukungan operasi/parameter", "| Uji | Hasil |", "|---|---|"]
    out += [f"| {p.name} | {p.outcome} |" for p in spike.probes.values()]

    out += [
        "",
        "### S1 — Kandidat dari SearchText",
        f"Relevan = PlaceId unik, ≤{RADIUS_KM:.0f} km dari pusat, punya ≥1 kategori. "
        "Cocok = ID kategori cocok dengan kategori query (heuristik fragmen).",
        "",
    ]
    header = "| Wilayah | " + " | ".join(QUERIES) + " | unik relevan | unik cocok | GA ≥20 |"
    out += [header, "|" + "---|" * (len(QUERIES) + 4)]
    ga_pass = 0
    for region in REGIONS:
        res = spike.results[region.key]
        cells, all_rel, all_match = [], set(), set()
        for key, (_, frags) in QUERIES.items():
            rel = relevant(res.by_query.get(key, []))
            good = [i for i in rel if matches(i, frags)]
            all_rel.update(i.place_id for i in rel)
            all_match.update(i.place_id for i in good)
            cells.append(f"{len(good)}/{len(rel)}/{len(res.by_query.get(key, []))}")
        ok = len(all_match) >= 20
        ga_pass += ok
        out.append(
            f"| {region.label} | "
            + " | ".join(cells)
            + f" | {len(all_rel)} | {len(all_match)} | {'ya' if ok else 'tidak'} |"
        )
    out += ["", "Sel = cocok/relevan/total hasil."]

    out += [
        "",
        "### S1 — SearchNearby (radius 30 km)",
        "| Wilayah | tanpa filter: total / ≤30 km | filter kategori wisata: total / ≤30 km |",
        "|---|---|---|",
    ]
    for region in REGIONS:
        res = spike.results[region.key]
        out.append(
            f"| {region.label} | {len(res.nearby)} / {len(relevant(res.nearby))} | "
            f"{len(res.nearby_filtered)} / {len(relevant(res.nearby_filtered))} |"
        )

    out += ["", "### Geocode", "| Wilayah | jarak hasil ke titik pusat (km) |", "|---|---|"]
    for region in REGIONS:
        off = spike.results[region.key].geocode_offset_km
        out.append(f"| {region.label} | {'—' if off is None else f'{off:.1f}'} |")

    search_items = [i for r in spike.results.values() for v in r.by_query.values() for i in v]
    n_search = len(search_items)
    out += [
        "",
        "### Field di hasil pencarian (SearchText, semua wilayah)",
        f"- Total item: {len(search_items)}",
        f"- Dengan OpeningHours: {pct(sum(i.has_hours for i in search_items), len(search_items))}",
        f"- Dengan Contacts: {pct(sum(i.has_contacts for i in search_items), len(search_items))}",
        f"- Dengan Categories: {pct(sum(bool(i.category_ids) for i in search_items), n_search)}",
    ]

    cat_counts: Counter[str] = Counter(cid for i in search_items for cid in i.category_ids)
    out += [
        "",
        "### ID kategori paling sering (taksonomi penyedia, jumlah kemunculan)",
        ", ".join(f"`{cid}` {n}" for cid, n in cat_counts.most_common(25)) or "—",
    ]

    out += [
        "",
        f"### S2 — GetPlace tanpa AdditionalFeatures ({GETPLACE_PER_REGION} tempat/wilayah)",
        "| Wilayah | n | OpeningHours | Contacts | Categories | FoodTypes | TimeZone |",
        "|---|---|---|---|---|---|---|",
    ]
    all_details: list[dict[str, bool]] = []
    fields: Counter[str] = Counter()
    for region in REGIONS:
        res = spike.results[region.key]
        d = res.details
        all_details += d
        fields += res.detail_fields
        out.append(
            f"| {region.label} | {len(d)} | "
            + " | ".join(
                pct(sum(x[k] for x in d), len(d))
                for k in ("hours", "contacts", "categories", "food", "timezone")
            )
            + " |"
        )
    total_hours = sum(x["hours"] for x in all_details)
    gb = bool(all_details) and total_hours / len(all_details) >= 0.30
    out += [
        f"| **Total** | {len(all_details)} | {pct(total_hours, len(all_details))} | "
        + " | ".join(
            pct(sum(x[k] for x in all_details), len(all_details))
            for k in ("contacts", "categories", "food", "timezone")
        )
        + " |"
    ]
    rating = any("rating" in f.lower() for f in fields)
    out += [
        "",
        f"- Field rating ada di respons GetPlace: {'ya' if rating else 'tidak'}",
        "- Field top-level terisi (jumlah tempat): "
        + ", ".join(f"`{k}` {n}" for k, n in fields.most_common()),
        "",
        "### Gerbang sementara",
        f"- GA (≥20 kandidat cocok per wilayah): {ga_pass}/{len(REGIONS)} wilayah lolos",
        f"- GB (jam buka ≥30% tempat): {'lolos' if gb else 'tidak lolos'} "
        f"({pct(total_hours, len(all_details))})",
        "",
        "### Latensi dan error",
        spike.budget.latency_table(),
        "",
        spike.budget.error_summary(),
        "",
        f"Panggilan run ini: {spike.budget.run_calls}",
    ]
    return "\n".join(out)


# Explicit tourism category ids taken from the taxonomy observed in the first run.
NEARBY_TOURISM_CATEGORIES = [
    "tourist_attraction",
    "landmark-attraction",
    "historical_monument",
    "history_museum",
    "museum",
    "art_museum",
    "science_museum",
    "zoo",
    "wild_animal_park",
    "park-recreation_area",
]


def followup_rows() -> list[tuple[str, int]]:
    return [
        ("Probe Geocode tanpa Filter (1 wilayah)", 1),
        ("SearchText MaxResults=1 (cek PricingBucket)", 1),
        ("GetPlace 1 tempat (cek PricingBucket)", 1),
        (f"SearchNearby kategori wisata eksplisit ({len(REGIONS)} wilayah)", len(REGIONS)),
    ]


def run_followup() -> str:
    """Second pass after the first run: retry Geocode without the country filter,
    read the billing bucket labels, and redo the filtered SearchNearby with an
    explicit category list (the first pass accidentally included parking garages).
    """
    places = make_client(make_session(), "geo-places")
    budget = CallBudget("location")
    out = ["## S1 + S2 — Run lanjutan", ""]

    first = REGIONS[0]
    try:
        resp = budget.call("Geocode", places.geocode, QueryText=first.geocode_text, MaxResults=1)
        items = resp.get("ResultItems") or []
        if items and items[0].get("Position"):
            offset = haversine_km(first.center, tuple(items[0]["Position"][:2]))
            out.append(f"- Geocode tanpa Filter: diterima; jarak hasil ke pusat {offset:.1f} km")
        else:
            out.append("- Geocode tanpa Filter: diterima; 0 hasil")
    except ClientError as exc:
        out.append(f"- Geocode tanpa Filter: ditolak ({error_code(exc)})")

    try:
        resp = budget.call(
            "SearchText",
            places.search_text,
            QueryText=QUERIES["museum"][0],
            BiasPosition=list(first.center),
            MaxResults=1,
        )
        out.append(f"- PricingBucket SearchText: `{resp.get('PricingBucket', '—')}`")
        items = resp.get("ResultItems") or []
        if items:
            detail = budget.call("GetPlace", places.get_place, PlaceId=items[0]["PlaceId"])
            out.append(f"- PricingBucket GetPlace: `{detail.get('PricingBucket', '—')}`")
    except ClientError as exc:
        out.append(f"- Cek PricingBucket: ditolak ({error_code(exc)})")

    out += [
        "",
        "### SearchNearby dengan kategori wisata eksplisit (radius 30 km, MaxResults 100)",
        "Kategori: " + ", ".join(f"`{c}`" for c in NEARBY_TOURISM_CATEGORIES),
        "",
        "| Wilayah | total | ≤30 km | per kategori (≤30 km) | GA ≥20 |",
        "|---|---|---|---|---|",
    ]
    ga_pass = 0
    for region in REGIONS:
        try:
            resp = budget.call(
                "SearchNearbyFiltered",
                places.search_nearby,
                QueryPosition=list(region.center),
                QueryRadius=int(RADIUS_KM * 1000),
                MaxResults=NEARBY_MAX_RESULTS,
                Filter={"IncludeCategories": NEARBY_TOURISM_CATEGORIES},
            )
        except ClientError as exc:
            out.append(f"| {region.label} | {error_code(exc)} | | | |")
            continue
        items = [it for raw in resp.get("ResultItems", []) if (it := to_item(raw, region.center))]
        near = [i for i in items if i.distance_km <= RADIUS_KM]
        per_cat: Counter[str] = Counter(
            cid for i in near for cid in i.category_ids if cid in NEARBY_TOURISM_CATEGORIES
        )
        ok = len(near) >= 20
        ga_pass += ok
        breakdown = ", ".join(f"{c} {n}" for c, n in per_cat.most_common())
        out.append(
            f"| {region.label} | {len(items)} | {len(near)} | {breakdown or '—'} "
            f"| {'ya' if ok else 'tidak'} |"
        )
    out += [
        "",
        f"GA versi SearchNearby: {ga_pass}/{len(REGIONS)} wilayah lolos.",
        "",
        budget.latency_table(),
        "",
        budget.error_summary(),
        "",
        f"Panggilan run ini: {budget.run_calls}",
    ]
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="print planned calls only")
    parser.add_argument("--followup", action="store_true", help="run only the second pass")
    args = parser.parse_args()
    if args.followup:
        if args.dry_run:
            print_plan("S1 + S2 run lanjutan", followup_rows(), "location")
            return
        markdown = run_followup()
        print(markdown)
        write_section("S1S2B", markdown)
        write_ledger_section()
        return
    if args.dry_run:
        print_plan("S1 + S2 places", plan_rows(), "location")
        return
    spike = Spike()
    spike.run()
    markdown = render(spike)
    print(markdown)
    write_section("S1S2", markdown)
    write_ledger_section()


if __name__ == "__main__":
    main()
