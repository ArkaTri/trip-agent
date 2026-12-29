"""Spike S3: are GrabMaps travel times plausible for car and scooter?

Five fixed legs between public landmarks (coordinates written by hand, not taken
from the provider) are routed with TravelMode Car and Scooter. Distance and
duration are printed to the terminal for a manual comparison and never written to
disk (ADR-015); the results file only records whether a route was found and
whether it detours far from the straight line.

Usage (from services/planner/spikes):
    uv run python routes_s3.py --dry-run
    uv run python routes_s3.py
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from typing import Any

from botocore.exceptions import ClientError

from common import (
    BudgetExceeded,
    CallBudget,
    error_code,
    haversine_km,
    make_client,
    make_session,
    print_plan,
    write_ledger_section,
    write_section,
)

MODES = ("Car", "Scooter")
DETOUR_RATIO = 3.0


@dataclass(frozen=True)
class LegSpec:
    label: str
    origin: tuple[float, float]  # (lng, lat)
    destination: tuple[float, float]


LEGS = [
    LegSpec("Alun-alun Batu → Jatim Park 2", (112.5266, -7.8713), (112.5292, -7.8869)),
    LegSpec("Malang Kota Baru → Cemoro Lawang (Bromo)", (112.6370, -7.9773), (112.9580, -7.9310)),
    LegSpec("Gedung Sate → Lembang", (107.6188, -6.9025), (107.6170, -6.8115)),
    LegSpec("Tugu Yogyakarta → Candi Prambanan", (110.3671, -7.7829), (110.4915, -7.7520)),
    LegSpec("Banyuwangi → Paltuding (Ijen)", (114.3700, -8.2135), (114.2280, -8.0470)),
]


@dataclass
class LegResult:
    distance_km: float | None = None
    duration_min: float | None = None
    error: str | None = None


def summarize(response: dict[str, Any]) -> tuple[float, float] | None:
    """Distance (km) and duration (min) of the first route.

    Uses the route-level Summary when present, otherwise sums the per-leg
    overviews (vehicle or pedestrian details), which GrabMaps always returns.
    """
    routes = response.get("Routes") or []
    if not routes:
        return None
    route = routes[0]
    summary = route.get("Summary") or {}
    if "Distance" in summary and "Duration" in summary:
        return summary["Distance"] / 1000, summary["Duration"] / 60
    distance = duration = 0.0
    for leg in route.get("Legs") or []:
        details = leg.get("VehicleLegDetails") or leg.get("PedestrianLegDetails") or {}
        overview = (details.get("Summary") or {}).get("Overview") or {}
        distance += overview.get("Distance", 0)
        duration += overview.get("Duration", 0)
    return (distance / 1000, duration / 60) if duration else None


def run(budget: CallBudget) -> dict[tuple[int, str], LegResult]:
    routes = make_client(make_session(), "geo-routes")
    results: dict[tuple[int, str], LegResult] = {}
    rejected_modes: set[str] = set()
    for idx, leg in enumerate(LEGS):
        for mode in MODES:
            res = LegResult()
            results[(idx, mode)] = res
            if mode in rejected_modes:
                res.error = "dilewati"
                continue
            try:
                response = budget.call(
                    f"CalculateRoutes {mode}",
                    routes.calculate_routes,
                    Origin=list(leg.origin),
                    Destination=list(leg.destination),
                    TravelMode=mode,
                    LegAdditionalFeatures=["Summary"],
                )
            except BudgetExceeded as exc:
                print(f"Berhenti: {exc}")
                return results
            except ClientError as exc:
                res.error = error_code(exc)
                if res.error == "ValidationException":
                    # Same parameters would be rejected for every leg.
                    rejected_modes.add(mode)
                continue
            summary = summarize(response)
            if summary:
                res.distance_km, res.duration_min = summary
            else:
                res.error = "tanpa rute"
    return results


def render_terminal(results: dict[tuple[int, str], LegResult]) -> str:
    """Full numbers for the manual comparison; for the terminal only."""
    out = [
        "## S3 — Waktu tempuh (hanya di terminal)",
        "",
        "Titik awal/akhir = landmark publik dengan koordinat manual. Rasio = jarak rute / garis "
        "lurus. Kolom Google Maps diisi manual (durasi tanpa lalu lintas atau jam yang sama).",
        "",
        "| Leg | Garis lurus km | Car km | Car mnt | Scooter km | Scooter mnt | Rasio Car "
        "| Google Maps mobil mnt | Google Maps motor mnt |",
        "|---|---|---|---|---|---|---|---|---|",
    ]

    def cell(res: LegResult, attr: str) -> str:
        if res.error:
            return res.error
        value = getattr(res, attr)
        return (
            "—" if value is None else f"{value:.0f}" if attr == "duration_min" else f"{value:.1f}"
        )

    for idx, leg in enumerate(LEGS):
        straight = haversine_km(leg.origin, leg.destination)
        car, scooter = (
            results.get((idx, "Car"), LegResult()),
            results.get((idx, "Scooter"), LegResult()),
        )
        ratio = f"{car.distance_km / straight:.2f}" if car.distance_km and straight else "—"
        out.append(
            f"| {leg.label} | {straight:.1f} | {cell(car, 'distance_km')} | "
            f"{cell(car, 'duration_min')} | {cell(scooter, 'distance_km')} | "
            f"{cell(scooter, 'duration_min')} | {ratio} |  |  |"
        )
    return "\n".join(out)


def render_results(results: dict[tuple[int, str], LegResult], budget: CallBudget) -> str:
    """Section for the results file, without provider distances or durations."""
    out = [
        "## S3 — Waktu tempuh (CalculateRoutes, ap-southeast-1)",
        "",
        "Titik awal/akhir = landmark publik dengan koordinat manual. Memutar = jarak rute mobil "
        f"lebih dari {DETOUR_RATIO:.0f}x garis lurus. Menit dan km tidak dicatat (ADR-015). "
        "Kolom selisih diisi manual dalam persen terhadap Google Maps.",
        "",
        "| Leg | Rute mobil | Rute motor | Memutar | Selisih mobil | Selisih motor |",
        "|---|---|---|---|---|---|",
    ]

    def status(res: LegResult) -> str:
        return res.error or ("ada" if res.duration_min else "—")

    for idx, leg in enumerate(LEGS):
        car = results.get((idx, "Car"), LegResult())
        scooter = results.get((idx, "Scooter"), LegResult())
        straight = haversine_km(leg.origin, leg.destination)
        detour = "—"
        if car.distance_km:
            detour = "ya" if car.distance_km > DETOUR_RATIO * straight else "tidak"
        out.append(f"| {leg.label} | {status(car)} | {status(scooter)} | {detour} |  |  |")
    out += [
        "",
        "### Latensi dan error",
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
    args = parser.parse_args()
    if args.dry_run:
        print_plan(
            "S3 routes",
            [(f"CalculateRoutes ({len(LEGS)} leg x {len(MODES)} mode)", len(LEGS) * len(MODES))],
            "location",
        )
        return
    budget = CallBudget("location")
    results = run(budget)
    print(render_terminal(results))
    write_section("S3", render_results(results, budget))
    write_ledger_section()


if __name__ == "__main__":
    main()
