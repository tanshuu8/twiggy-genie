import argparse
import asyncio
import json
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from evals.adversarial import connection_check, local_regressions
from evals.loader import ARCHIVE, load
from evals.report import write_report
from evals.runner import run_case


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate the official Twiggy Genie release")
    parser.add_argument(
        "--suite", choices=["official", "adversarial", "live-model"], default="official"
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8002")
    parser.add_argument("--archive", type=Path, default=ARCHIVE)
    parser.add_argument("--ids", type=int, nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--concurrency", type=int, choices=range(1, 9), default=1)
    parser.add_argument("--request-limit", type=int, default=8)
    parser.add_argument("--tokens-per-minute", type=int, default=6000)
    parser.add_argument("--reserve-tokens", type=int, default=2400)
    parser.add_argument("--requests-per-minute", type=int, default=8)
    parser.add_argument("--allow-live-model", action="store_true")
    parser.add_argument(
        "--local-regressions",
        action="store_true",
        help="Include the isolated MCP and commerce policy tests in the adversarial report",
    )
    parser.add_argument(
        "--verified-server-config",
        action="store_true",
        help="Confirm a deployed endpoint uses the required model mode, cap and retries",
    )
    parser.add_argument("--resume", action="store_true")
    parser.add_argument(
        "--rerun", type=int, nargs="+", help="Recheck selected completed cases on resume"
    )
    parser.add_argument(
        "--exercise-confirmation",
        action="store_true",
        help="Separate deterministic run with generated selection and preview turns",
    )
    args = parser.parse_args()
    if args.rerun and not args.resume:
        parser.error("--rerun requires --resume")
    base = args.base_url.rstrip("/")
    url = urlsplit(base)
    if (
        url.username
        or url.password
        or url.query
        or url.fragment
        or url.scheme not in {"http", "https"}
        or not url.hostname
        or (url.scheme != "https" and url.hostname not in {"localhost", "127.0.0.1", "::1"})
    ):
        parser.error("Use HTTPS for remote endpoints and keep credentials out of the URL")
    live = args.suite == "live-model"
    if args.local_regressions and args.suite != "adversarial":
        parser.error("--local-regressions requires the adversarial suite")
    if args.exercise_confirmation and args.suite != "official":
        parser.error("Supplementary confirmation is only available in the deterministic suite")
    if live and (not args.allow_live_model or args.concurrency != 1):
        parser.error("Live evaluations require explicit authorization and concurrency 1")
    if not (
        0 < args.reserve_tokens <= args.tokens_per_minute
        and 0 < args.requests_per_minute
        and args.request_limit > 0
    ):
        parser.error("Quota settings must be positive and reserve-tokens must fit in one minute")
    args.output.mkdir(parents=True, exist_ok=True)
    if args.suite == "adversarial":

        async def check():
            async with httpx.AsyncClient(base_url=base, trust_env=False, timeout=25) as client:
                return await connection_check(client, base)

        result = asyncio.run(check())
        if args.local_regressions:
            matrix = local_regressions()
            result["local_regressions"] = matrix
            result["passed"] = result["passed"] and matrix["complete"]
        (args.output / "adversarial_summary.json").write_text(
            json.dumps(result, indent=2) + "\n", encoding="utf-8"
        )
        print(json.dumps(result))
        raise SystemExit(0 if result["passed"] else 1)
    server_config: dict = {}
    if not args.verified_server_config:
        response = httpx.get(base + "/_evaluation/config", trust_env=False, timeout=8)
        if not response.is_success:
            parser.error(
                "Use the evaluation launcher or explicitly verify the remote server configuration"
            )
        config = response.json()
        server_config = {
            key: config[key]
            for key in ("provider", "model_call_cap", "retries", "clock")
            if key in config
        }
        if server_config.get("provider") != ("groq" if live else "disabled") or (
            live and (server_config.get("model_call_cap"), server_config.get("retries")) != (1, 0)
        ):
            parser.error("Server configuration does not match the requested evaluation mode")
    release = load(args.archive)
    cases = [case for case in release.cases if not args.ids or case.id in args.ids]
    if not cases or args.ids and {case.id for case in cases} != set(args.ids):
        parser.error("Unknown intent ID")
    meta_path = args.output / "run.json"
    progress = args.output / "checkpoint.jsonl"
    identity = {
        "suite": args.suite,
        "dataset_sha256": release.digest,
        "base_url": base,
        "server_configuration": server_config,
        "protocol": "guided_confirmation" if args.exercise_confirmation else "original_utterances",
    }
    if args.resume:
        metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        metadata.setdefault("protocol", "original_utterances")
        if any(metadata[key] != value for key, value in identity.items()):
            parser.error("Checkpoint belongs to another suite, dataset or endpoint")
        metadata.setdefault("resumes", []).append(
            {
                "at": datetime.now(UTC).isoformat(),
                "concurrency": args.concurrency,
                "request_limit": args.request_limit,
                "ids": args.ids,
                "rerun": args.rerun,
            }
        )
    else:
        if meta_path.exists():
            parser.error("Use --resume or an unused output directory")
        metadata = identity | {
            "run_id": uuid4().hex,
            "started_at": datetime.now(UTC).isoformat(),
            "configuration": {
                "concurrency": args.concurrency,
                "request_limit": args.request_limit,
                "tokens_per_minute": args.tokens_per_minute,
            },
        }
        meta_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    ledger = []
    if progress.exists():
        content = progress.read_bytes()
        if content and not content.endswith(b"\n"):
            # Preserve the preceding reservation if a process stopped during a result write.
            content = content[: content.rfind(b"\n") + 1]
            progress.write_bytes(content)
        ledger = [json.loads(line) for line in content.splitlines()]
    rows = {
        record["intent_id"]: record for record in ledger if record.get("record") != "reservation"
    }
    pending = [
        case
        for case in cases
        if case.id in (args.rerun or [])
        or case.id not in rows
        or "checks" not in rows[case.id]
        or "incomplete_turn" in rows[case.id].get("errors", [])
    ]

    def append(record: dict) -> None:
        with progress.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record) + "\n")
        ledger.append(record)

    def evaluate(case):
        try:
            return run_case(base, case, release, guided=args.exercise_confirmation)
        except (httpx.HTTPError, ValueError, KeyError) as error:
            status = (
                error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None
            )
            return {
                "intent_id": case.id,
                "passed": False,
                "failure": {"infrastructure_error": type(error).__name__, "http_status": status},
            }

    if live:
        reservations = [row for row in ledger if row.get("record") == "reservation"]
        timestamps = deque(row["epoch"] for row in reservations if time.time() - row["epoch"] < 60)
        slots = min(args.requests_per_minute, args.tokens_per_minute // args.reserve_tokens)
        for case in pending[: max(0, args.request_limit - len(reservations))]:
            while timestamps and (len(timestamps) >= slots or time.time() - timestamps[0] >= 60):
                time.sleep(max(0, 60 - (time.time() - timestamps[0])))
                timestamps.popleft()
            now = time.time()
            append({"record": "reservation", "intent_id": case.id, "epoch": now})
            timestamps.append(now)
            row = evaluate(case)
            rows[case.id] = row
            append(row)
            if "checks" in row and not row["model_calls"]:
                timestamps.pop()
            usage = row.get("usage", {})
            reported_tokens = (usage.get("input_tokens") or 0) + (usage.get("output_tokens") or 0)
            print(
                f"Intent {case.id} {row.get('execution_mode', 'error')} passed={row['passed']}",
                flush=True,
            )
            if (
                "model_rate_limited" in row.get("errors", [])
                or row.get("model_calls", 0) > 1
                or reported_tokens > args.reserve_tokens
                or "incomplete_turn" in row.get("errors", [])
                or "checks" not in row
            ):
                print(
                    "Stopped live scheduling after a rate limit, budget overrun or transport error."
                )
                break
    else:
        with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
            for row in executor.map(evaluate, pending):
                rows[row["intent_id"]] = row
                append(row)
                print(f"Intent {row['intent_id']} passed={row['passed']}", flush=True)
                if row.get("model_calls"):
                    raise SystemExit(
                        "The official deterministic suite requires an endpoint with LLM disabled."
                    )
    if live:
        # Completed reruns replace a score, but prior requests still consume quota.
        reserved = sum(row.get("record") == "reservation" for row in ledger)
        metadata["quota"] = {
            "reserved_turns": reserved,
            "reported_requests": sum(row.get("model_calls", 0) for row in ledger),
            "unverified_turns": reserved - sum("model_calls" in row for row in ledger),
        }
    metadata["configuration"]["request_limit"] = args.request_limit
    metadata["configuration"]["reserve_tokens"] = args.reserve_tokens
    metadata["configuration"]["requests_per_minute"] = args.requests_per_minute
    metadata["configuration"]["tokens_per_minute"] = args.tokens_per_minute
    metadata["finished_at"] = datetime.now(UTC).isoformat()
    meta_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    summary = write_report(
        args.output, sorted(rows.values(), key=lambda row: row["intent_id"]), metadata
    )
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
