"""P5-T05 verifier-off ablation driver: isolated evaluation-only answer corpus.

Runs all 100 final_v1 gold items through the **production** chat pipeline
(``stream_chat`` via :func:`packages.eval.run_answer_draft.build_live_chat` —
the same code path POST /chat uses) with the entailment verifier replaced by
the evaluation-only stub from :func:`packages.eval.ablate_all.verifier_off_patched`.
The patch is process-local, applies only inside the ``with`` block, and is
restored on exit; production code and config are never modified (see
``proof/P5/verifier_off_isolation.md``).

What the ablation measures: with every claim fabricated ``supported``, the
removal policy never fires, so citation precision, unsupported-claim rate,
refusal behaviour and (after judging) answer correctness show what the
verifier stage earns. Unverified answers stay labelled ``verifier_off`` in
every artifact and are never displayed through production chat/UI.

Hosted spend: rewrite + answer roles only. Verify is stubbed (zero
entailment calls) and embed/rerank are local (D-P4-04/D-P4-05). The bundled
verifier-on run spent 358 calls / 100 items (~3.6/item including batched
entailment); verifier-off is expected around ~2-2.5/item. ``MAX_HOSTED_CALLS``
is the post-run budget flag and ``MAX_ITEM_CALLS`` the per-item circuit
breaker (a runaway retry loop aborts the run, keeping the partial corpus).

Artifacts (under ``proof/P5/ablation_runs/verifier_off/``):

- ``corpus.jsonl`` + ``answers/<item_id>.json`` + ``removed_claims.jsonl``
  (same record schema as the P4-T08/P5 bundled corpus);
- ``answer_corpus.md`` / ``refusals.md`` / ``draft_metrics.{md,json}``;
- ``full_metrics.json`` — LLM-free :func:`packages.eval.run_full` rescore
  (citation/unsupported/refusal/latency; correctness ``not_judged`` until the
  separate judge procedure scores this corpus);
- ``verifier_off_manifest.json`` — git SHA, config hash, counts, gateway
  totals, budget flag, stub-label audit result.

Authorization follows the P3-T08/P5-T05 retrieval pattern: a
``fixtures_only: false`` settings file beneath ``storage/`` plus
``CITERAG_ALLOW_LIVE_NIM=true`` and ``CITERAG_LIVE_CALL_REASON`` equal to
:data:`LIVE_REASON`. ``NVIDIA_API_KEY`` comes from the environment or the
repo ``.env`` and is never printed. Default mode is a dry run: selection and
identity printed, zero hosted calls, zero writes.

Crash resilience: every completed item is appended+flushed to
``corpus_partial.jsonl``; ``--resume`` re-runs only the missing item ids and
merges the partial into the final artifacts on success (the partial is
deleted only after a complete, audited run).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

PG_DSN = os.environ.get("CITERAG_PG_DSN", "postgresql://postgres@127.0.0.1:55440/citerag_gold")
GOLD_PATH = REPO_ROOT / "packages" / "eval" / "gold" / "final_v1.jsonl"
OUT_DIR = Path(
    os.environ.get("CITERAG_P5_VERIFIER_OFF", str(REPO_ROOT / "proof" / "P5" / "ablation_runs" / "verifier_off"))
)
LIVE_SETTINGS = REPO_ROOT / "storage" / "p5-t05-live.yaml"
LIVE_SETTINGS_DEFAULT = (
    "environment: development\n"
    "fixtures_only: false\n"
    "development_user_id: p5-t05-live\n"
    "log_level: INFO\n"
)
LIVE_REASON = "P5-T05 ablations on the frozen final_v1 gold set"
COLLECTION_ID = 1
# Collection 1 (owner-docs / citerag_gold_chunks) is owned by user 4
# (dev-local@dev.local) in the citerag_gold database; conversations must
# satisfy the collections.user_id FK.
USER_ID = 4
# final_v1 = 85 answerable + 15 unanswerable; the stratified selection over
# those pools covers every item exactly once (same selection logic as the
# bundled verifier-on run, so the two corpora are item-comparable).
N_ANSWERS = 85
N_REFUSALS = 15
# Post-run budget flag: bundled verifier-on spend was 358 calls / 100 items;
# verify is stubbed here so the expectation is well under this cap.
MAX_HOSTED_CALLS = 320
# Per-item circuit breaker: a single item whose gateway total exceeds this
# aborts the run (runaway retry/fallback loop protection); partial kept.
MAX_ITEM_CALLS = 12
# Abort the whole run after this many consecutive per-item failures.
MAX_CONSECUTIVE_FAILURES = 5

from apps.api.config import Settings, load_settings  # noqa: E402
from apps.api.hosted_calls import HostedCallError, assert_hosted_call_allowed  # noqa: E402
from packages.eval.ablate_all import verifier_off_patched  # noqa: E402
from packages.eval.citation_metrics import audit_corpus, measure  # noqa: E402
from packages.eval.run_answer_draft import (  # noqa: E402
    build_live_chat,
    select_corpus_items,
    write_records,
    write_reports,
)
from packages.eval.run_full import run_full  # noqa: E402
from packages.eval.run_retrieval import (  # noqa: E402
    DEFAULT_CONFIG_DIR,
    config_hash,
    git_head_sha,
    load_gold_items,
)
from scripts.run_p3_t08_ablations import _ensure_api_key  # noqa: E402


def plan_offline() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load the frozen gold and select the full 100-item run set (offline)."""
    gold_items = load_gold_items(GOLD_PATH)
    if len(gold_items) != 100:
        raise SystemExit(f"expected the frozen 100-item final_v1 gold set, got {len(gold_items)}")
    selection = select_corpus_items(
        gold_items, n_answers=N_ANSWERS, n_refusal_candidates=N_REFUSALS
    )
    items = selection["answers"] + selection["refusal_candidates"]
    if len(items) != len(gold_items):
        raise SystemExit(f"selection covers {len(items)} of {len(gold_items)} gold items")
    return gold_items, items


def audit_stub_records(records: Sequence[dict[str, Any]]) -> list[str]:
    """Every verifier record in this corpus must carry the ``verifier_off`` label.

    A single unlabelled record means the stub was not active for that item —
    the artifact would misrepresent a real verification as the ablation, so
    the run fails its audit instead of writing artifacts (TASKS.md P5-T05:
    verifier-off is evaluation-only and labelled).
    """
    violations: list[str] = []
    for record in records:
        for verifier_record in record.get("verifier_records") or []:
            if not isinstance(verifier_record, dict) or verifier_record.get("verifier_off") is not True:
                violations.append(f"{record.get('item_id')}: unlabelled verifier record in verifier-off corpus")
    return violations


def _load_live_settings() -> Settings:
    if not LIVE_SETTINGS.exists():
        LIVE_SETTINGS.write_text(LIVE_SETTINGS_DEFAULT, encoding="utf-8")
    if LIVE_SETTINGS.parent.resolve() != (REPO_ROOT / "storage").resolve():
        raise HostedCallError("Live settings must live beneath storage/")
    settings: Settings = load_settings(LIVE_SETTINGS)
    if settings.fixtures_only:
        raise HostedCallError("Live procedure requires fixtures_only: false")
    if not settings.allow_live_nim:
        raise HostedCallError("CITERAG_ALLOW_LIVE_NIM must be true")
    if settings.live_call_reason != LIVE_REASON:
        raise HostedCallError(f"CITERAG_LIVE_CALL_REASON must equal {LIVE_REASON!r}")
    if not settings.nim_api_key:
        raise HostedCallError("NVIDIA_API_KEY is missing")
    return settings


def _load_partial(path: Path) -> dict[str, dict[str, Any]]:
    """Completed item ids from a previous (crashed) run's partial corpus.

    Only ``answer``/``refusal`` outcomes count as done: ``failure`` rows are
    outage casualties (e.g. hosted 502/503/429) and ``--resume`` must retry
    them, never freeze them into the corpus as permanent failures.
    """
    done: dict[str, dict[str, Any]] = {}
    if not path.is_file():
        return done
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        record = json.loads(line)
        if record.get("outcome") in ("answer", "refusal"):
            done[str(record["item_id"])] = record
    return done


def _compact_partial(path: Path, done: dict[str, dict[str, Any]]) -> None:
    """Rewrite the partial keeping only the done rows (drops failure rows)."""
    with path.open("w", encoding="utf-8") as handle:
        for record in done.values():
            handle.write(
                json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
            )


def _gateway_total(record: dict[str, Any]) -> int:
    trace = record.get("trace") or {}
    return int(((trace.get("gateway_calls") or {}).get("total")) or 0)


def _live_run(*, resume: bool) -> int:
    _ensure_api_key()
    settings = _load_live_settings()
    os.environ.setdefault("DATABASE_URL", PG_DSN)
    assert_hosted_call_allowed(settings)

    from apps.api.db.repository import PsycopgRepository
    from apps.api.services.chat_orchestrator import default_chat_services

    _gold_items, items = plan_offline()
    repo = PsycopgRepository(PG_DSN)
    services = default_chat_services(settings, hosted_expected_reason=LIVE_REASON)
    collection = repo.get_collection(collection_id=COLLECTION_ID, user_id=USER_ID)
    if collection is None:
        raise HostedCallError(f"collection {COLLECTION_ID} not found for user {USER_ID}")

    chat = build_live_chat(
        settings=settings,
        repo=repo,
        services=services,
        collection=collection,
        user_id=USER_ID,
        config_hash=config_hash(DEFAULT_CONFIG_DIR),
        git_sha=git_head_sha(),
    )

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    partial_path = OUT_DIR / "corpus_partial.jsonl"
    done = _load_partial(partial_path) if resume else {}
    if resume:
        if partial_path.exists():
            # Drop failure rows from the partial so they are retried, and the
            # append stream below stays clean of duplicates.
            _compact_partial(partial_path, done)
        print(f"resumed: {len(done)} completed items kept from {partial_path}")
    elif partial_path.exists():
        partial_path.unlink()

    records: list[dict[str, Any]] = []
    failures: list[str] = []
    consecutive = 0
    aborted: str | None = None
    run_started = time.perf_counter()
    partial_handle = partial_path.open("a", encoding="utf-8")
    try:
        with verifier_off_patched():
            for item in items:
                item_id = str(item["id"])
                if item_id in done:
                    records.append(done[item_id])
                    continue
                started = time.perf_counter()
                try:
                    record = chat(item)
                except Exception as error:  # noqa: BLE001 - per-item isolation is the contract
                    message = f"{type(error).__name__}: {error}"
                    print(f"{item_id}: FAILED {message}", flush=True)
                    failures.append(f"{item_id}: {message}")
                    consecutive += 1
                    if consecutive >= MAX_CONSECUTIVE_FAILURES:
                        aborted = f"{consecutive} consecutive item failures"
                        break
                    continue
                consecutive = 0
                total = _gateway_total(record)
                if total > MAX_ITEM_CALLS:
                    aborted = f"{item_id}: gateway total {total} exceeds per-item cap {MAX_ITEM_CALLS}"
                    print(f"{item_id}: ABORT {aborted}", flush=True)
                    break
                partial_handle.write(
                    json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
                )
                partial_handle.flush()
                records.append(record)
                print(
                    f"{item_id}: {record.get('outcome')} gateway={total} "
                    f"wall={time.perf_counter() - started:.1f}s",
                    flush=True,
                )
    finally:
        partial_handle.close()

    if aborted:
        print(f"run aborted: {aborted} — partial kept at {partial_path}; rerun with --resume", file=sys.stderr)
        return 3

    label_violations = audit_stub_records(records)
    audit_violations = audit_corpus(records)
    if label_violations or audit_violations:
        for violation in (*label_violations, *audit_violations):
            print(f"  {violation}", file=sys.stderr)
        print(f"audit failed — artifacts not written; partial kept at {partial_path}", file=sys.stderr)
        return 2
    if failures:
        for failure in failures:
            print(f"  {failure}", file=sys.stderr)
        print(f"{len(failures)} items failed — partial kept; rerun with --resume", file=sys.stderr)
        return 3

    # Complete, audited run: write the durable artifacts.
    write_records(records, OUT_DIR)
    metrics = measure(records)
    write_reports(records, OUT_DIR, metrics, audit_violations)
    partial_path.unlink(missing_ok=True)

    total_gateway = sum(_gateway_total(record) for record in records)
    counts = metrics["counts"]
    git_sha = git_head_sha()
    cfg_hash = config_hash(DEFAULT_CONFIG_DIR)
    created_at = datetime.now(UTC).isoformat()
    manifest = {
        "ablation": "verifier_off",
        "isolation": "packages.eval.ablate_all.verifier_off_patched (eval-only stub; restored on exit)",
        "stub_label_audit": "pass (every verifier record labelled verifier_off)",
        "git_sha": git_sha,
        "cfg_hash": cfg_hash,
        "gold": "final_v1 rev-3 (100 items)",
        "created_at": created_at,
        "counts": counts,
        "gateway_total": total_gateway,
        "max_hosted_calls": MAX_HOSTED_CALLS,
        "budget_exceeded": total_gateway > MAX_HOSTED_CALLS,
        "total_wall_s": round(time.perf_counter() - run_started, 1),
    }
    (OUT_DIR / "verifier_off_manifest.json").write_text(
        json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )

    # LLM-free rescore: citation/unsupported/refusal/latency metrics now,
    # correctness fills in after the separate judge procedure.
    result = run_full(GOLD_PATH, OUT_DIR / "corpus.jsonl", DEFAULT_CONFIG_DIR)
    (OUT_DIR / "full_metrics.json").write_text(
        json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )

    print(
        f"done: {counts['records']} runs ({counts['answers']} answers, {counts['refusals']} refusals, "
        f"{counts['failures']} failures) in {manifest['total_wall_s']}s; gateway total {total_gateway} "
        f"(cap {MAX_HOSTED_CALLS}, exceeded={manifest['budget_exceeded']})"
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="P5-T05 verifier-off ablation driver")
    parser.add_argument("--live", action="store_true",
                        help="REQUIRED for hosted calls; without it this is a dry run")
    parser.add_argument("--resume", action="store_true",
                        help="continue a crashed --live run from corpus_partial.jsonl")
    args = parser.parse_args(argv)

    if not args.live:
        gold_items, items = plan_offline()
        answerable = sum(
            1 for item in items if (item.get("answerability") or {}).get("page") == "answerable"
        )
        print(f"dry run: {len(items)} items ({answerable} answerable, {len(items) - answerable} "
              f"unanswerable candidates), zero hosted calls, zero writes")
        for item in items[:5]:
            print(f"  {item['id']} [{item.get('category')}/{item.get('language')}]")
        print("  ...")
        print(f"gold: {GOLD_PATH} ({len(gold_items)} items); out: {OUT_DIR}")
        print("pass --live (with storage/p5-t05-live.yaml + env gates) to run")
        return 0

    if args.resume and not OUT_DIR.joinpath("corpus_partial.jsonl").exists():
        print(f"--resume: no {OUT_DIR / 'corpus_partial.jsonl'} to resume from", file=sys.stderr)
        return 2
    return _live_run(resume=args.resume)


if __name__ == "__main__":
    raise SystemExit(main())