"""P0-T06 burst procedure: offline error-fixture replay and a live-gated quota burst.

Offline replay never touches the network. Live burst requires the explicit
hosted-call authorization boundary (CITERAG_ALLOW_LIVE_NIM + reason) and runs
serially with pacing; the 60-call budget and RPM cap come from PRD §11.
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from apps.api.config import Settings, load_settings
from apps.api.hosted_calls import assert_hosted_call_allowed
from apps.api.nim_gateway.contracts import ROLE_NAMES, load_contracts
from apps.api.nim_gateway.rate_limit import CallLedger, ModelBuckets, reconcile
from apps.api.nim_gateway.retry import (
    CircuitBreaker,
    RetryPolicy,
    replay_scenario,
    send_with_resilience,
)
from apps.api.nim_gateway.transport import HttpxSender

LIVE_REASON = "P0-T06 quota/credit measurement and gateway resilience burst"
DEFAULT_PROOF = Path("proof/P0")
BURST_CALLS = 60
MIN_START_INTERVAL_SECONDS = 1.6
BUCKET_CAPACITY = 40
BUCKET_REFILL_PER_SECOND = 40.0 / 60.0
ERROR_FIXTURES = Path("tests/fixtures/nim/errors")


def run_offline_replay(fixture_dir: Path = ERROR_FIXTURES) -> dict[str, Any]:
    """Replay every committed error scenario deterministically; zero network."""
    from apps.api.nim_gateway.retry import SequenceSender

    sender = SequenceSender(fixture_dir)
    report: dict[str, Any] = {"scenarios": {}}
    for scenario in sender.scenarios():
        _, result = replay_scenario(fixture_dir, scenario)
        report["scenarios"][scenario] = {
            "attempts": result.attempts,
            "status_code": result.status_code,
            "error_kind": result.error_kind,
            "gave_up": result.gave_up,
        }
    return report


def _iso_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def run_live_burst(
    settings: Settings,
    proof_root: Path = DEFAULT_PROOF,
    *,
    calls: int = BURST_CALLS,
    min_interval_seconds: float = MIN_START_INTERVAL_SECONDS,
    policy: RetryPolicy | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Serial paced burst across the five roles; writes ledger CSV + report MD."""
    assert_hosted_call_allowed(settings)
    if settings.live_call_reason != LIVE_REASON:
        raise PermissionError(f"CITERAG_LIVE_CALL_REASON must equal {LIVE_REASON!r}")
    if calls < 1 or calls > BURST_CALLS:
        raise ValueError(f"calls must be within [1, {BURST_CALLS}]")

    catalog = load_contracts()
    ledger = CallLedger(secrets=(settings.nim_api_key,) if settings.nim_api_key else ())
    buckets = ModelBuckets(BUCKET_CAPACITY, BUCKET_REFILL_PER_SECOND)
    breaker = CircuitBreaker(failure_threshold=10, recovery_seconds=30.0)
    policy = policy or RetryPolicy()

    proof_root = proof_root.resolve()
    proof_root.mkdir(parents=True, exist_ok=True)
    secrets = (settings.nim_api_key,) if settings.nim_api_key else ()

    with HttpxSender(settings, expected_reason=LIVE_REASON) as sender:
        last_start = 0.0
        for index in range(calls):
            role = ROLE_NAMES[index % len(ROLE_NAMES)]
            request = sender_requests(catalog)[role]
            now = clock()
            wait = min_interval_seconds - (now - last_start)
            if wait > 0:
                time.sleep(wait)
            last_start = clock()
            send_with_resilience(
                sender,
                request,
                policy=policy,
                breaker=breaker,
                ledger=ledger,
                buckets=buckets,
            )
            if breaker.state == "open":
                break

    summary = reconcile(list(ledger.entries))
    ledger_path = proof_root / "quota_ledger.csv"
    ledger.write_csv(ledger_path)
    report = {
        "schema_version": 1,
        "task": "P0-T06",
        "reason": LIVE_REASON,
        "started_at": _iso_now(),
        "calls_requested": calls,
        "breaker_state": breaker.state,
        "summary": summary,
        "ledger": str(ledger_path),
        "limits": {
            "max_calls": BURST_CALLS,
            "min_start_interval_seconds": min_interval_seconds,
            "bucket_capacity": BUCKET_CAPACITY,
            "bucket_refill_per_second": BUCKET_REFILL_PER_SECOND,
        },
        "secrets": secrets,
    }
    (proof_root / "burst_report.json").write_text(
        json.dumps({k: v for k, v in report.items() if k != "secrets"}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (proof_root / "burst_report.md").write_text(_render_report(report), encoding="utf-8")
    return {k: v for k, v in report.items() if k != "secrets"}


def sender_requests(catalog: Any) -> dict[str, Any]:
    from apps.api.nim_gateway.smoke_inputs import build_smoke_requests

    return build_smoke_requests(catalog)


def _render_report(report: dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        "# P0-T06 burst report",
        "",
        f"- reason: `{report['reason']}`",
        f"- generated: {report['started_at']}",
        f"- calls requested: {report['calls_requested']} (max {report['limits']['max_calls']})",
        f"- breaker final state: {report['breaker_state']}",
        f"- attempted: {summary['attempted']}",
        f"- outcomes: {json.dumps(summary['by_outcome'])}",
        f"- total retries: {summary['total_retries']}",
        f"- usage tokens total: {summary['usage_tokens_total']}",
        f"- measured RPM: {summary['measured_rpm']} over {summary['window_seconds']}s window",
        f"- ledger: `{report['ledger']}`",
        "",
        "Credit mapping (credits per token/call) is unmeasured until live usage headers are",
        "correlated; `x-ratelimit-*` headers are captured per call in the ledger.",
        "",
    ]
    return "\n".join(lines)


def _load_live_settings(path: Path) -> Settings:
    from apps.api.hosted_calls import HostedCallError

    root = Path("storage").resolve()
    resolved = path.resolve()
    if root not in resolved.parents:
        raise HostedCallError("Live settings must be an ignored file beneath storage/")
    settings = load_settings(resolved)
    if settings.fixtures_only:
        raise HostedCallError("Live procedure requires fixtures_only: false")
    if settings.live_call_reason != LIVE_REASON:
        raise HostedCallError(f"CITERAG_LIVE_CALL_REASON must equal {LIVE_REASON!r}")
    return settings


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="P0-T06 burst: offline replay by default, --live for hosted burst")
    parser.add_argument("--proof", type=Path, default=DEFAULT_PROOF, help="proof output root (default proof/P0)")
    parser.add_argument("--calls", type=int, default=BURST_CALLS, help=f"live burst size, 1..{BURST_CALLS}")
    parser.add_argument("--live", action="store_true", help="run the authorized hosted burst (requires env gate)")
    parser.add_argument(
        "--settings",
        type=Path,
        default=Path("storage/p0-t06-live.yaml"),
        help="ignored live settings file beneath storage/",
    )
    parser.add_argument("--fixtures", type=Path, default=ERROR_FIXTURES, help="error fixture dir for offline replay")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.live:
        settings = _load_live_settings(args.settings)
        report = run_live_burst(settings, args.proof, calls=args.calls)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    report = run_offline_replay(args.fixtures)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
