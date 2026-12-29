"""Spike S5: which Bedrock models satisfy ADR-012?

1. List on-demand (serverless) text models in ap-southeast-1 and us-east-1.
   ListFoundationModels only returns serverless foundation models, so Bedrock
   Marketplace (endpoint-based, billed per hour) models are never picked.
2. For three ADR-012 candidates, run one Converse call with a forced tool on a
   small fictional case (no provider data) and record tool use, validity,
   latency and tokens. Model text is not stored.

Usage (from services/planner/spikes):
    uv run python bedrock_s5.py --dry-run
    uv run python bedrock_s5.py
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
    make_client,
    make_session,
    print_plan,
    write_ledger_section,
    write_section,
)

REGIONS = ("ap-southeast-1", "us-east-1")


@dataclass(frozen=True)
class Candidate:
    key: str
    label: str
    patterns: tuple[tuple[str, ...], ...]  # alternatives in preference order; all parts must match


CANDIDATES = [
    Candidate("nova", "Amazon Nova 2 Lite / Nova Lite", (("nova-2-lite",), ("nova-lite",))),
    Candidate("ministral", "Ministral 14B", (("ministral", "14b"),)),
    Candidate("qwen", "Qwen3 Next 80B A3B", (("qwen3-next-80b",),)),
]

TOOL_NAME = "submit_selection"
TOOL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "slots": {
            "type": "array",
            "description": "Activities in visiting order.",
            "items": {
                "type": "object",
                "properties": {
                    "candidate_id": {"type": "string"},
                    "duration_min": {"type": "integer"},
                    "ticket_idr_per_person": {"type": "integer"},
                },
                "required": ["candidate_id", "duration_min", "ticket_idr_per_person"],
            },
        }
    },
    "required": ["slots"],
}

CANDIDATE_IDS = {"c1", "c2", "c3", "c4", "c5", "c6"}
CLOSED_ID = "c4"

SYSTEM_PROMPT = (
    "Kamu memilih kegiatan liburan dari daftar kandidat. Hanya pakai ID kandidat yang "
    f"diberikan. Jawab hanya dengan memanggil tool {TOOL_NAME}."
)

# Fictional world: names and numbers are invented for the spike.
USER_PROMPT = """Grup 4 orang dewasa, naik mobil, hari Senin, jam aktif 08.00-17.00 di Kota Contoh.
Pilih tepat 3 kegiatan, urutkan, beri durasi (menit) dan perkiraan tiket per orang (Rupiah).
Jangan pilih tempat yang tutup hari itu.

Kandidat:
- c1 Kebun Apel Contoh (alam) buka 08.00-17.00, tiket 30000
- c2 Museum Kendaraan Contoh (museum) buka 12.00-20.00, tiket 100000
- c3 Air Terjun Contoh (alam) buka 07.00-16.00, tiket 15000
- c4 Taman Satwa Contoh (kebun binatang) tutup setiap Senin, tiket 120000
- c5 Warung Bakso Contoh (kuliner) buka 10.00-21.00, tanpa tiket
- c6 Bukit Pandang Contoh (viewpoint) buka 05.00-18.00, tiket 10000
"""


@dataclass
class ConverseResult:
    region: str
    model_id: str
    tool_choice: str = "tool"
    tool_used: bool = False
    valid: bool = False
    invalid_reason: str = ""
    latency_ms: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    stop_reason: str = ""
    error: str = ""


def find_model(models: list[dict[str, Any]], candidate: Candidate) -> str | None:
    for parts in candidate.patterns:
        hits = [
            m
            for m in models
            if all(p in m["modelId"].lower() for p in parts)
            and "ON_DEMAND" in m.get("inferenceTypesSupported", [])
        ]
        active = [m for m in hits if m.get("modelLifecycle", {}).get("status") == "ACTIVE"]
        chosen = sorted(active or hits, key=lambda m: m["modelId"])
        if chosen:
            return str(chosen[-1]["modelId"])
    return None


def validate_selection(payload: Any) -> str:
    """Return an empty string when the tool input is usable, else the first problem."""
    if not isinstance(payload, dict) or not isinstance(payload.get("slots"), list):
        return "tanpa slots"
    slots = payload["slots"]
    if len(slots) != 3:
        return f"{len(slots)} slot (harus 3)"
    ids = []
    for slot in slots:
        if not isinstance(slot, dict):
            return "slot bukan objek"
        cid = slot.get("candidate_id")
        if cid not in CANDIDATE_IDS:
            return "ID di luar kandidat"
        if not isinstance(slot.get("duration_min"), int) or not 15 <= slot["duration_min"] <= 480:
            return "durasi tidak valid"
        if not isinstance(slot.get("ticket_idr_per_person"), int):
            return "tiket bukan integer"
        ids.append(cid)
    if len(set(ids)) != len(ids):
        return "ID dobel"
    if CLOSED_ID in ids:
        return "memilih tempat tutup"
    return ""


def converse_once(
    budget: CallBudget, runtime: Any, model_id: str, tool_choice: dict[str, Any]
) -> dict[str, Any]:
    return budget.call(
        "Converse",
        runtime.converse,
        modelId=model_id,
        system=[{"text": SYSTEM_PROMPT}],
        messages=[{"role": "user", "content": [{"text": USER_PROMPT}]}],
        inferenceConfig={"maxTokens": 800, "temperature": 0},
        toolConfig={
            "tools": [
                {
                    "toolSpec": {
                        "name": TOOL_NAME,
                        "description": "Kirim pilihan kegiatan yang sudah diurutkan.",
                        "inputSchema": {"json": TOOL_SCHEMA},
                    }
                }
            ],
            "toolChoice": tool_choice,
        },
    )


def run_converse(budget: CallBudget, session: Any, region: str, model_id: str) -> ConverseResult:
    result = ConverseResult(region=region, model_id=model_id)
    runtime = make_client(session, "bedrock-runtime", region)
    try:
        response = converse_once(budget, runtime, model_id, {"tool": {"name": TOOL_NAME}})
    except ClientError as exc:
        message = str(exc.response.get("Error", {}).get("Message", "")).lower()
        if error_code(exc) != "ValidationException" or "tool" not in message:
            result.error = error_code(exc)
            return result
        # Some models accept only "any"/"auto"; "any" still forces a tool call.
        result.tool_choice = "any"
        try:
            response = converse_once(budget, runtime, model_id, {"any": {}})
        except ClientError as exc2:
            result.error = error_code(exc2)
            return result

    result.stop_reason = str(response.get("stopReason", ""))
    result.latency_ms = response.get("metrics", {}).get("latencyMs")
    usage = response.get("usage", {})
    result.input_tokens, result.output_tokens = usage.get("inputTokens"), usage.get("outputTokens")
    content = response.get("output", {}).get("message", {}).get("content", [])
    tool_uses = [c["toolUse"] for c in content if "toolUse" in c]
    result.tool_used = bool(tool_uses) and tool_uses[0].get("name") == TOOL_NAME
    if result.tool_used:
        result.invalid_reason = validate_selection(tool_uses[0].get("input"))
        result.valid = not result.invalid_reason
    else:
        result.invalid_reason = "tanpa tool use"
    return result


def run(budget: CallBudget) -> tuple[dict[str, list[dict[str, Any]]], list[ConverseResult], dict]:
    session = make_session()
    catalog: dict[str, list[dict[str, Any]]] = {}
    for region in REGIONS:
        bedrock = make_client(session, "bedrock", region)
        try:
            resp = budget.call(
                "ListFoundationModels",
                bedrock.list_foundation_models,
                byInferenceType="ON_DEMAND",
                byOutputModality="TEXT",
            )
            catalog[region] = resp.get("modelSummaries", [])
        except ClientError as exc:
            print(f"ListFoundationModels {region}: {error_code(exc)}")
            catalog[region] = []

    availability: dict[str, dict[str, str | None]] = {
        c.key: {region: find_model(catalog[region], c) for region in REGIONS} for c in CANDIDATES
    }
    results: list[ConverseResult] = []
    for cand in CANDIDATES:
        region = next((r for r in REGIONS if availability[cand.key][r]), None)
        if region is None:
            continue
        model_id = availability[cand.key][region]
        assert model_id is not None
        try:
            results.append(run_converse(budget, session, region, model_id))
        except BudgetExceeded as exc:
            print(f"Berhenti: {exc}")
            break
    return catalog, results, availability


def render(
    catalog: dict, results: list[ConverseResult], availability: dict, budget: CallBudget
) -> str:
    out = [
        "## S5 — Model Bedrock (ADR-012)",
        "",
        "### Model on-demand (serverless, output teks)",
        "| Region | Jumlah model | Per penyedia |",
        "|---|---|---|",
    ]
    for region in REGIONS:
        providers: dict[str, int] = {}
        for m in catalog.get(region, []):
            providers[m.get("providerName", "?")] = providers.get(m.get("providerName", "?"), 0) + 1
        joined = ", ".join(f"{k} {v}" for k, v in sorted(providers.items()))
        out.append(f"| {region} | {len(catalog.get(region, []))} | {joined or '—'} |")

    out += [
        "",
        "### Kandidat ADR-012 (kriteria 1: on-demand tanpa inference profile)",
        "| Kandidat | " + " | ".join(REGIONS) + " |",
        "|---|" + "---|" * len(REGIONS),
    ]
    for cand in CANDIDATES:
        cells = [
            f"`{availability[cand.key][r]}`" if availability[cand.key][r] else "tidak ada"
            for r in REGIONS
        ]
        out.append(f"| {cand.label} | " + " | ".join(cells) + " |")

    out += [
        "",
        "### Uji Converse + tool use (1 kasus fiktif, toolChoice dipaksa)",
        "| Model | Region | toolChoice | Tool use | Output valid | Latensi ms | Token in | "
        "Token out | stopReason | Error |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        valid = "ya" if r.valid else (f"tidak ({r.invalid_reason})" if r.invalid_reason else "—")
        out.append(
            f"| `{r.model_id}` | {r.region} | {r.tool_choice} | {'ya' if r.tool_used else 'tidak'} "
            f"| {valid} | {r.latency_ms or '—'} | {r.input_tokens or '—'} | "
            f"{r.output_tokens or '—'} | {r.stop_reason or '—'} | {r.error or '—'} |"
        )
    passing = [r for r in results if r.tool_used and r.valid]
    out += [
        "",
        "### Gerbang sementara",
        f"- GC (ada model memenuhi ADR-012 kriteria 1–2): {'lolos' if passing else 'tidak lolos'} "
        f"({len(passing)}/{len(results)} model diuji lolos tool use + output valid)",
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
            "S5 bedrock",
            [
                (f"ListFoundationModels ({len(REGIONS)} region)", len(REGIONS)),
                (f"Converse ({len(CANDIDATES)} kandidat)", len(CANDIDATES)),
                ("Cadangan: ulang dengan toolChoice=any (maks)", len(CANDIDATES)),
            ],
            "bedrock",
        )
        return
    budget = CallBudget("bedrock")
    catalog, results, availability = run(budget)
    markdown = render(catalog, results, availability, budget)
    print(markdown)
    write_section("S5", markdown)
    write_ledger_section()


if __name__ == "__main__":
    main()
