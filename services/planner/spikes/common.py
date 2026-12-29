"""Shared helpers for the spike scripts.

The spike must stay inside a hard call budget (300 Amazon Location requests and
10 Bedrock requests across all runs) and must never persist raw provider
responses. This module enforces the first rule with a small on-disk ledger that
stores only counts, and supports the second by giving scripts a single place to
write aggregated numbers into ``docs/spike-results.md``.
"""

from __future__ import annotations

import json
import math
import statistics
import time
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, ParamValidationError

AWS_PROFILE = "trip-agent"
LOCATION_REGION = "ap-southeast-1"

LIMITS = {"location": 300, "bedrock": 10}

SPIKES_DIR = Path(__file__).resolve().parent
REPO_ROOT = SPIKES_DIR.parents[2]
LEDGER_PATH = SPIKES_DIR / ".call-ledger.json"
RESULTS_PATH = REPO_ROOT / "docs" / "spike-results.md"

# One attempt per call: botocore's automatic retries would send extra billable
# requests that the ledger could not see.
NO_RETRY = Config(retries={"total_max_attempts": 1, "mode": "standard"})


class BudgetExceeded(RuntimeError):
    """Raised before sending a request that would exceed the spike budget."""


def make_session() -> boto3.Session:
    """Session for the profile created by ``aws login`` (needs botocore[crt])."""
    return boto3.Session(profile_name=AWS_PROFILE)


def make_client(session: boto3.Session, service: str, region: str = LOCATION_REGION) -> Any:
    return session.client(service, region_name=region, config=NO_RETRY)


def _read_ledger() -> dict[str, int]:
    if LEDGER_PATH.exists():
        data: dict[str, int] = json.loads(LEDGER_PATH.read_text())
        return data
    return {key: 0 for key in LIMITS}


def _write_ledger(ledger: dict[str, int]) -> None:
    LEDGER_PATH.write_text(json.dumps(ledger, indent=2) + "\n")


class CallBudget:
    """Counts every paid request and refuses to send one past the cumulative limit.

    A request is counted before it is sent, so failed requests (which may still
    be billed or throttled) also consume budget. Client-side parameter errors
    never reach AWS and are refunded.
    """

    def __init__(self, service: str) -> None:
        if service not in LIMITS:
            raise ValueError(f"unknown budget service: {service}")
        self.service = service
        self.run_calls = 0
        self.latency_ms: dict[str, list[float]] = defaultdict(list)
        self.errors: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))

    def used(self) -> int:
        return _read_ledger().get(self.service, 0)

    def remaining(self) -> int:
        return LIMITS[self.service] - self.used()

    def _bump(self, delta: int) -> None:
        ledger = _read_ledger()
        ledger[self.service] = ledger.get(self.service, 0) + delta
        _write_ledger(ledger)
        self.run_calls += delta

    def call(self, op: str, fn: Callable[..., dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
        """Send one request. Raises ``ClientError`` on API errors after counting it."""
        if self.remaining() <= 0:
            raise BudgetExceeded(f"{self.service} budget of {LIMITS[self.service]} reached")
        self._bump(1)
        start = time.perf_counter()
        try:
            response = fn(**kwargs)
        except ParamValidationError:
            self._bump(-1)
            raise
        except ClientError as exc:
            self.errors[op][error_code(exc)] += 1
            raise
        self.latency_ms[op].append((time.perf_counter() - start) * 1000)
        return response

    def latency_table(self) -> str:
        rows = ["| Operasi | n sukses | p50 ms | p95 ms |", "|---|---|---|---|"]
        for op, values in sorted(self.latency_ms.items()):
            rows.append(
                f"| {op} | {len(values)} | {percentile(values, 50):.0f} | "
                f"{percentile(values, 95):.0f} |"
            )
        return "\n".join(rows)

    def error_summary(self) -> str:
        if not self.errors:
            return "Tidak ada error API."
        parts = []
        for op, codes in sorted(self.errors.items()):
            joined = ", ".join(f"{code} ×{n}" for code, n in sorted(codes.items()))
            parts.append(f"- {op}: {joined}")
        return "\n".join(parts)


def error_code(exc: ClientError) -> str:
    return str(exc.response.get("Error", {}).get("Code", "Unknown"))


def percentile(values: list[float], pct: int) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]
    return statistics.quantiles(values, n=100, method="inclusive")[pct - 1]


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great-circle distance; points are (lng, lat) to match Amazon Location order."""
    lng1, lat1 = map(math.radians, a)
    lng2, lat2 = map(math.radians, b)
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    )
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def pct(part: int, whole: int) -> str:
    return f"{(100 * part / whole):.0f}%" if whole else "—"


_TEMPLATE = """# Hasil spike awal

Angka S1, S2, S3, S5, S8, dan S9 berasal dari skrip di `services/planner/spikes/`; S4, S6, dan S7
dari dokumentasi resmi dan perhitungan. Hanya angka ringkasan; tidak ada respons mentah, nama
tempat, alamat, koordinat hasil, atau PlaceId dari penyedia.

<!-- SUMMARY:start -->
<!-- SUMMARY:end -->

<!-- S1S2:start -->
<!-- S1S2:end -->

<!-- S1S2B:start -->
<!-- S1S2B:end -->

<!-- S3:start -->
<!-- S3:end -->

<!-- S5:start -->
<!-- S5:end -->

<!-- S8:start -->
<!-- S8:end -->

<!-- S9:start -->
<!-- S9:end -->

## S4 — Harga Amazon Location

## S6 — Syarat tampilan & penyimpanan

## S7 — Biaya per rencana

<!-- LEDGER:start -->
<!-- LEDGER:end -->
"""


def write_section(code: str, markdown: str) -> None:
    """Replace the block between ``<!-- CODE:start -->`` and ``<!-- CODE:end -->``."""
    text = RESULTS_PATH.read_text() if RESULTS_PATH.exists() else _TEMPLATE
    start, end = f"<!-- {code}:start -->", f"<!-- {code}:end -->"
    if start not in text or end not in text:
        raise ValueError(f"section markers for {code} missing in {RESULTS_PATH}")
    head, rest = text.split(start, 1)
    _, tail = rest.split(end, 1)
    RESULTS_PATH.write_text(f"{head}{start}\n{markdown.strip()}\n{end}{tail}")


def write_ledger_section() -> None:
    ledger = _read_ledger()
    body = (
        "## Pemakaian kuota spike (kumulatif)\n"
        "| Layanan | Panggilan | Batas |\n|---|---|---|\n"
        + "\n".join(f"| {k} | {ledger.get(k, 0)} | {v} |" for k, v in LIMITS.items())
    )
    write_section("LEDGER", body)


def print_plan(title: str, rows: list[tuple[str, int]], service: str) -> None:
    total = sum(n for _, n in rows)
    print(f"[dry-run] {title}")
    for label, n in rows:
        print(f"  {label:<55} {n:>4}")
    used = _read_ledger().get(service, 0)
    print(
        f"  {'TOTAL ' + service:<55} {total:>4}  (sudah terpakai {used}, batas {LIMITS[service]})"
    )
