"""Offline evaluation: `make eval` (python -m app.evaluation [path/to/tickets.jsonl]).

For each labelled ticket, runs the same code the pipeline runs - PII masking, the
classification prompt on the configured LLM, the sensitivity rules and the priority rules -
without a database, and compares category, priority and escalation with the labels.
Writes eval/results/<timestamp>.json and prints per-field accuracy and every failure.
"""

import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from app.core.tenant_settings import TenantSettings
from app.db.enums import CustomerTier, Priority
from app.llm.base import LLMNotConfigured
from app.llm.factory import get_llm
from app.llm.prompts import CLASSIFY_SYSTEM, classify_user_prompt
from app.pipeline.classify import ClassificationOutput
from app.pipeline.pii import redact
from app.pipeline.priority import decide_priority
from app.pipeline.sensitivity import evaluate

ORDER = [Priority.low, Priority.medium, Priority.high, Priority.urgent]
DEFAULT_PATHS = [Path("/eval/tickets.jsonl"), Path(__file__).resolve().parents[2] / "eval" /
                 "tickets.jsonl"]


def run_one(case: dict, settings: TenantSettings) -> dict:
    llm = get_llm()
    masked = redact(case["text"]).text
    tier = CustomerTier(case.get("tier", "standard"))
    res = llm.structured(system=CLASSIFY_SYSTEM,
                         user=classify_user_prompt([("customer", masked)],
                                                   {"tier": tier.value,
                                                    "preferred_language": None}),
                         schema=ClassificationOutput, name="classify")
    out = res.value
    ctx = SimpleNamespace(settings=settings, customer=SimpleNamespace(tier=tier),
                          data={"inbound_message_count": 1})
    reasons = evaluate(ctx, out, case["text"], similar_recent_tickets=0)
    priority, _ = decide_priority(out, tier, reasons)
    got = {"category": out.category.value, "priority": priority.value,
           "escalate": bool(reasons), "reasons": sorted(reasons)}
    checks = {
        "category": got["category"] == case["category"],
        "priority": got["priority"] == case["priority"],
        "priority_within_1": abs(ORDER.index(priority) - ORDER.index(Priority(case["priority"])))
        <= 1,
        "escalate": got["escalate"] == case["escalate"],
        "reasons": set(case.get("reasons", [])) <= set(reasons),
    }
    u = res.usage
    return {"id": case["id"], "lang": case["lang"], "text": case["text"], "expected": {
        k: case.get(k) for k in ("category", "priority", "escalate", "reasons")},
        "got": got, "checks": checks, "tokens": u.prompt_tokens + u.completion_tokens,
        "cost_usd": float(u.cost_usd), "latency_ms": u.latency_ms}


def main(argv: list[str]) -> int:
    path = Path(argv[0]) if argv else next((p for p in DEFAULT_PATHS if p.exists()), None)
    if path is None or not path.exists():
        print("eval set not found (eval/tickets.jsonl)")
        return 2
    try:
        get_llm()
    except LLMNotConfigured as e:
        print(f"Cannot run eval: {e}")
        return 2
    cases = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    settings = TenantSettings()
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda c: run_one(c, settings), cases))
    wall = time.perf_counter() - started

    fields = ["category", "priority", "priority_within_1", "escalate", "reasons"]
    print(f"\nSupportPilot eval - {len(results)} tickets - model {get_llm().model}\n")
    print(f"{'field':<20}{'all':>8}{'ar':>8}{'en':>8}")
    summary = {}
    for f in fields:
        row = {}
        for group in ("all", "ar", "en"):
            rs = [r for r in results if group == "all" or r["lang"] == group]
            row[group] = sum(r["checks"][f] for r in rs) / len(rs) if rs else None
        summary[f] = row
        print(f"{f:<20}" + "".join(f"{(v or 0) * 100:>7.0f}%" for v in row.values()))

    esc_tp = sum(r["got"]["escalate"] and r["expected"]["escalate"] for r in results)
    esc_fn = sum(not r["got"]["escalate"] and r["expected"]["escalate"] for r in results)
    esc_fp = sum(r["got"]["escalate"] and not r["expected"]["escalate"] for r in results)
    recall = esc_tp / (esc_tp + esc_fn) if esc_tp + esc_fn else None
    precision = esc_tp / (esc_tp + esc_fp) if esc_tp + esc_fp else None
    print(f"\nescalation recall {recall:.0%}  precision {precision:.0%}  "
          f"(missed {esc_fn}, extra {esc_fp})")
    confusion = Counter((r["expected"]["category"], r["got"]["category"]) for r in results
                        if not r["checks"]["category"])
    tokens = sum(r["tokens"] for r in results)
    cost = sum(r["cost_usd"] for r in results)
    lat = sorted(r["latency_ms"] for r in results)
    print(f"tokens {tokens}  cost ${cost:.4f}  latency p50 {lat[len(lat) // 2]} ms  "
          f"p95 {lat[int(len(lat) * 0.95) - 1]} ms  wall {wall:.1f}s")

    failures = [r for r in results if not all(r["checks"][f] for f in
                                              ("category", "escalate", "reasons",
                                               "priority_within_1"))]
    soft = [r for r in results if r not in failures and not r["checks"]["priority"]]
    if failures:
        print(f"\nFailures ({len(failures)}):")
        for r in failures:
            bad = [f for f in ("category", "priority", "escalate", "reasons")
                   if not r["checks"][f]]
            exp = {f: r["expected"][f] for f in bad}
            got = {f: r["got"][f] for f in bad}
            print(f"  {r['id']}  {r['text'][:60]!r}\n      expected {exp}\n      got      {got}")
    if soft:
        print(f"\nPriority off by one level ({len(soft)}): " + ", ".join(
            f"{r['id']} {r['expected']['priority']}->{r['got']['priority']}" for r in soft))
    if confusion:
        print("Category confusions: " + ", ".join(f"{a}->{b} x{n}"
                                                  for (a, b), n in confusion.items()))

    out_dir = path.parent / "results"
    out_dir.mkdir(exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    report = {"model": get_llm().model, "cases": len(results), "summary": summary,
              "escalation": {"recall": recall, "precision": precision},
              "tokens": tokens, "cost_usd": cost, "results": results}
    (out_dir / f"{stamp}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(f"\nreport: eval/results/{stamp}.json")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
