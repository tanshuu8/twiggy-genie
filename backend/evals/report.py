import csv
import json
from collections import Counter
from math import ceil
from pathlib import Path
from statistics import mean, median


def summarize(rows: list[dict], total: int = 40) -> dict:
    executed = [
        row for row in rows if "checks" in row and "incomplete_turn" not in row.get("errors", [])
    ]
    elapsed = sorted(row["elapsed_ms"] for row in executed)
    passed = sum(row["passed"] for row in executed)
    requests = sum(row["model_calls"] for row in executed)
    values = [row.get("paid_equivalent_usd") for row in executed if row["model_calls"]]
    paid_total = (
        round(sum(values), 8) if values and all(value is not None for value in values) else None
    )

    def known(key: str) -> int | float | None:
        values = [row["usage"].get(key) for row in executed if row["model_calls"]]
        return sum(values) if values and all(value is not None for value in values) else None

    return {
        "total_official": total,
        "executed": len(executed),
        "passed": passed,
        "failed": len(executed) - passed,
        "skipped": total - len(executed),
        "infrastructure_errors": len(rows) - len(executed),
        "coverage": len(executed) / total,
        "success_rate": passed / len(executed) if executed else None,
        "cases_with_violations": sum(bool(row["violations"]) for row in executed),
        "violation_rate": sum(bool(row["violations"]) for row in executed) / len(executed)
        if executed
        else None,
        "unauthorized_orders": sum(row["unauthorized_orders"] for row in executed),
        "mean_mcp_calls": mean(row["mcp_calls"] for row in executed) if executed else None,
        "mean_elapsed_ms": mean(elapsed) if elapsed else None,
        "median_elapsed_ms": median(elapsed) if elapsed else None,
        "p95_elapsed_ms": elapsed[ceil(len(elapsed) * 0.95) - 1] if elapsed else None,
        "modes": dict(Counter(row["execution_mode"] for row in executed)),
        "model_calls": requests,
        "native_calls": dict(
            Counter(name for row in executed for name in row.get("native_calls", []))
        ),
        "retries": sum(row.get("retries", 0) for row in executed),
        "input_tokens": known("input_tokens"),
        "output_tokens": known("output_tokens"),
        "cached_tokens": known("cached_tokens"),
        "reasoning_tokens": known("reasoning_tokens"),
        "reported_estimated_cost_usd": known("estimated_cost_usd"),
        "paid_equivalent_usd": paid_total,
        "average_paid_equivalent_per_intent_usd": (
            round(paid_total / len(executed), 8) if paid_total is not None else None
        ),
    }


def write_report(folder: Path, rows: list[dict], metadata: dict) -> dict:
    summary = summarize(rows)
    for label in ("live", "live_with_fallback", "fallback", "deterministic"):
        subset = [row for row in rows if row.get("execution_mode") == label]
        if subset:
            summary.setdefault("by_mode", {})[label] = summarize(subset)
    (folder / "summary.json").write_text(
        json.dumps({"run": metadata, **summary}, indent=2) + "\n",
        encoding="utf-8",
    )
    (folder / "failures.json").write_text(
        json.dumps([row for row in rows if not row.get("passed")], indent=2) + "\n",
        encoding="utf-8",
    )
    columns = [
        "intent_id",
        "category",
        "execution_mode",
        "provider",
        "model",
        "passed",
        "violations",
        "mcp_calls",
        "model_calls",
        "elapsed_ms",
        "retries",
        "fallback",
    ]
    with (folder / "official_results.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    with (folder / "tool_traces.jsonl").open("w", encoding="utf-8") as file:
        for row in rows:
            for tool in row.get("tools", []):
                file.write(json.dumps({"intent_id": row["intent_id"], **tool}) + "\n")
    rate = summary["success_rate"]
    accuracy = f"{rate:.1%}" if rate is not None else "Unavailable"
    (folder / "report.md").write_text(
        f"# Official intent run {metadata['run_id']}\n\n"
        f"Executed {summary['executed']} of 40. Passed {summary['passed']}. "
        f"Success among executed cases was {accuracy}.\n\n"
        f"Violations in {summary['cases_with_violations']} cases. "
        f"Unauthorized orders {summary['unauthorized_orders']}.\n\n"
        f"Mean MCP calls {summary['mean_mcp_calls']}. "
        f"Mean latency {summary['mean_elapsed_ms']} ms. "
        f"Median {summary['median_elapsed_ms']} ms. P95 {summary['p95_elapsed_ms']} ms.\n\n"
        f"Execution modes {summary['modes']}. Provider requests {summary['model_calls']}. "
        f"Paid equivalent USD {summary['paid_equivalent_usd']}.\n",
        encoding="utf-8",
    )
    return summary
