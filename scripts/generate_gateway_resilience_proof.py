"""P2-T05 proof generator: gateway resilience report + offline test log.

Writes:
- proof/P2/gateway_resilience.md — the frozen gateway controls, cache-key
  scheme, executed-fallback audit shapes, redaction guarantees, and the
  demonstration scenarios replayed offline through HostedCallGateway.
- proof/P2/offline_gateway_tests.log — captured output of running
  tests/test_nim_resilience.py offline (zero hosted calls, zero quota).

Deterministic: injected clocks/sleepers/rand; no network access anywhere.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from apps.api.nim_gateway.rate_limit import CallLedger  # noqa: E402
from apps.api.nim_gateway.resilience import (  # noqa: E402
    HostedCallGateway,
    load_gateway_controls,
)
from apps.api.nim_gateway.transport import TransportResponse  # noqa: E402

MODELS_YAML = REPO_ROOT / "config" / "models.yaml"
PROOF_DIR = REPO_ROOT / "proof" / "P2"
FIXED_NOW = None  # set below via datetime import inside main


def _scripted_sender(script):
    class _Sender:
        def __init__(self):
            self.calls = []

        def send(self, request):
            self.calls.append(request)
            step = script.pop(0)
            if isinstance(step, Exception):
                raise step
            return step

    return _Sender()


def main() -> int:
    from datetime import UTC, datetime

    global FIXED_NOW
    FIXED_NOW = datetime(2026, 12, 15, 12, 0, 0, tzinfo=UTC)

    controls = load_gateway_controls(MODELS_YAML)
    PROOF_DIR.mkdir(parents=True, exist_ok=True)

    # Offline demo: throttled embed → success → cache hit; answer 404 → fallback.
    embed_body = {"model": "nvidia/nemotron-3.5-embed-8b", "data": [{"embedding": [0.1]}], "usage": {"total_tokens": 2}}
    script = [
        TransportResponse(429, {"retry-after": "1"}, {"error": {"message": "Rate limit exceeded"}}),
        TransportResponse(200, {"content-type": "application/json"}, embed_body),
    ]
    sender = _scripted_sender(script)
    delays: list[float] = []
    gateway = HostedCallGateway(
        sender,
        controls=controls,
        ledger=CallLedger(clock=lambda: FIXED_NOW),
        sleeper=delays.append,
        rand=lambda: 0.5,
        monotonic_clock=lambda: 0.0,
        clock=lambda: FIXED_NOW,
    )
    first = gateway.call("embed", {"input": ["What makes a citation verifiable?"], "input_type": "query"})
    sends_before_hit = len(sender.calls)
    second = gateway.call("embed", {"input": ["What makes a citation verifiable?"], "input_type": "query"})
    sends_during_hit = len(sender.calls) - sends_before_hit

    answer_body = {"model": "llama-3.3-nemotron-super-49b-v1.5", "choices": [{"message": {"content": "ok"}}]}
    fallback_script = [
        TransportResponse(404, {}, {"error": {"message": "model not found"}}),
        TransportResponse(200, {}, answer_body),
    ]
    fallback_sender = _scripted_sender(fallback_script)
    fallback_gateway = HostedCallGateway(
        fallback_sender,
        controls=controls,
        ledger=CallLedger(clock=lambda: FIXED_NOW),
        sleeper=lambda _s: None,
        rand=lambda: 0.5,
        monotonic_clock=lambda: 0.0,
        clock=lambda: FIXED_NOW,
    )
    answer = fallback_gateway.call("answer", {"messages": [{"role": "user", "content": "hi"}]})

    # Batch/char rejections without any send.
    reject_sender = _scripted_sender([])
    reject_gateway = HostedCallGateway(
        reject_sender,
        controls=controls,
        ledger=CallLedger(clock=lambda: FIXED_NOW),
        sleeper=lambda _s: None,
        rand=lambda: 0.5,
        monotonic_clock=lambda: 0.0,
        clock=lambda: FIXED_NOW,
    )
    over_batch = reject_gateway.call("embed", {"input": [f"t{i}" for i in range(33)]})
    over_chars = reject_gateway.call("embed", {"input": ["a" * (controls.embed_safe_max_chars + 1)]})

    # Offline test log (pytest run of the resilience suite).
    log_path = PROOF_DIR / "offline_gateway_tests.log"
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_nim_resilience.py", "-q"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=600,
    )
    log_path.write_text(proc.stdout + ("\n" + proc.stderr if proc.stderr else ""), encoding="utf-8")

    bucket_row = (
        f"| Token bucket | capacity {controls.token_bucket_capacity:g}, "
        f"refill {controls.token_bucket_refill_per_second:g}/s "
        "| P0-T08 freeze (nominal 40 RPM, unconfirmed third-party figure) |"
    )
    retry_row = (
        f"| Retry | max {controls.retry_max_attempts} attempts, "
        f"{controls.retry_base_delay_seconds:g}→{controls.retry_max_delay_seconds:g}s, "
        f"jitter {controls.retry_jitter_ratio:g}, retry-after wins "
        "| P0-T08 freeze; bounded — no retry storms |"
    )
    breaker_row = (
        f"| Circuit breaker | {controls.breaker_failure_threshold} failures / "
        f"{controls.breaker_recovery_seconds:g}s recovery, per model "
        "| P0-T08 freeze; no cross-model leakage |"
    )
    concurrency_row = (
        f"| Concurrency | max {controls.max_concurrency} in-flight sends "
        "| added P2-T05 (D-F10); conservative, not a measured provider limit |"
    )
    report = f"""# P2-T05 Gateway Resilience Report

Generated by `scripts/generate_gateway_resilience_proof.py` (deterministic;
injected clocks/sleepers; zero hosted calls, zero quota).

## Frozen controls (config/models.yaml `gateway`, loaded by `load_gateway_controls`)

| Control | Value | Provenance |
|---|---|---|
{bucket_row}
{retry_row}
{breaker_row}
{concurrency_row}
| Embed batch limit | {controls.embed_batch_limit} inputs | largest observed batch (D-P0-04) |
| Embed char cap | {controls.embed_safe_max_chars} chars/input (hard cap 65536) | P2-T04 frozen margin |
| Min start interval | {controls.min_start_interval_seconds:g}s | measured pacing floor (P0-T06) |

## Central call path (`HostedCallGateway`)

One path for all five roles: contract allowlist (approved model/route only),
measured embed batch/char rejection **before any send**, bucket pacing,
bounded retries, per-model breakers, concurrency cap, content-keyed cache,
executed PRD-named fallbacks, redaction, and a full call ledger.

- Cache key: `sha256(canonical JSON of role + full request body)` — key order
  irrelevant, content-addressed (D-F03: cache by text hash). Hits record
  ledger outcome `cache_hit` and send nothing.
- Fallbacks (D-F03, executed + audited, never silent, never unnamed):
  answer HTTP 404/410 → `{controls.answer_fallback_model}`;
  verify timeout/429 → `{controls.verify_fallback_model}` (lower claim batch).
  Every other role/failure combination returns without fallback.

## Offline demonstrations (this run)

1. **Throttled embed** — first attempt 429 with `retry-after: 1`, then 200:
   ok={first.ok}, cache_hit={first.cache_hit}, recorded backoff delay(s)={[round(d, 3) for d in delays]}
   (retry-after honored; jitter neutral at rand=0.5).
2. **Cache hit** — identical embed input again: ok={second.ok}, cache_hit={second.cache_hit},
   sends added by the cached call={sends_during_hit} (demo 1 spent {sends_before_hit} sends:
   one throttled attempt + one success).
3. **Answer withdrawal fallback** — primary 404 → fallback executed:
   ok={answer.ok}, fallback={json.dumps(answer.fallback, ensure_ascii=False)}.
4. **Batch rejection** — 33 inputs: ok={over_batch.ok}, kind={over_batch.error['kind']},
   sends={len(reject_sender.calls)} (rejected before transport).
5. **Char rejection** — {controls.embed_safe_max_chars + 1}-char input: ok={over_chars.ok},
   kind={over_chars.error['kind']}, sends still {len(reject_sender.calls)}.

## Redaction (D-F10)

All returned bodies, errors, and ledger entries pass through
`apps.api.observability.redact`; ledger headers are filtered to the
ratelimit allowlist, so keys/Authorization never reach logs or audits.
Tests assert injected secrets and `Bearer` tokens are absent from every
serialized artifact.

## Offline test log

[`offline_gateway_tests.log`](offline_gateway_tests.log) — captured
`pytest tests/test_nim_resilience.py -q` run (no network; the suite's
senders are scripted offline fixtures).

## Verdict

Gateway is the sole hosted-call path for production role calls; measured
limits are enforced before transport; cache/fallback/circuit transitions are
audited in the ledger; ordinary tests replay fixtures with zero quota.
"""
    report_path = PROOF_DIR / "gateway_resilience.md"
    report_path.write_text(report, encoding="utf-8")

    print(f"wrote {report_path.relative_to(REPO_ROOT)}")
    print(f"wrote {log_path.relative_to(REPO_ROOT)} (pytest exit {proc.returncode})")
    return 0 if proc.returncode == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())