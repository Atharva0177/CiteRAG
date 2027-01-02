"""P4-T08: recorded answer corpus + draft-quality measurement runner.

Selects a stratified, deterministic sample of draft gold questions, drives
each one through the **production** chat pipeline (``stream_chat`` — the same
code path POST /chat uses: rewrite → retrieval → rerank → abstention →
context → verified-answer pipeline → citation resolution), and records every
run as a durable corpus row: answer JSON, verifier records, citations, full
redacted trace, config hash, and git SHA.

Artifacts (task proof paths, under ``--out-dir``, default ``proof/P4``):

- ``answers/<item_id>.json`` — one recorded run per item
- ``corpus.jsonl`` — all runs, one JSON object per line
- ``removed_claims.jsonl`` — every verifier-removed claim with verdict,
  reason, regeneration result, and final-output association
- ``refusals.md`` — refusal examples with their honest mechanism
- ``answer_corpus.md`` — human-readable corpus summary
- ``draft_metrics.md`` / ``draft_metrics.json`` — citation precision,
  unsupported claim rate, citation coverage, and audit violations

Safety: without ``--live`` the runner is a dry run (selection printed, no
artifacts written, zero hosted calls). ``--live`` requires explicit
``--collection-id`` and ``--user-id``, enforces the hosted-call guard
(:mod:`apps.api.hosted_calls`), and spends real quota — one run per selected
item, roughly 4-7 hosted calls each. ``--re-render`` rebuilds reports and
metrics from an existing ``corpus.jsonl`` with zero hosted calls.

The measurement contract lives in :mod:`packages.eval.citation_metrics`;
selection, record assembly, and artifact writing are pure functions so the
whole runner is unit-testable offline with an injected ``chat`` callable.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.eval.citation_metrics import audit_corpus, measure
from packages.eval.run_retrieval import (
    DEFAULT_CONFIG_DIR,
    DEFAULT_GOLD_PATH,
    config_hash,
    git_head_sha,
    load_gold_items,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

APPROVED = "second_pass_approved"
ANSWERABLE = "answerable"

__all__ = [
    "select_corpus_items",
    "build_record",
    "removed_claim_lines",
    "run_corpus",
    "write_records",
    "write_reports",
]


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------


def _rank_key(item: dict[str, Any]) -> tuple[int, str]:
    """Approved-review items first, then stable item id (deterministic)."""
    review = (item.get("review") or {}).get("status")
    return (0 if review == APPROVED else 1, str(item.get("id", "")))


def select_corpus_items(
    gold_items: Sequence[dict[str, Any]],
    *,
    n_answers: int = 30,
    n_refusal_candidates: int = 6,
) -> dict[str, list[dict[str, Any]]]:
    """Stratified deterministic sample: category-proportional answer set.

    Allocation uses largest remainder over the answerable pool's category
    proportions; within a category, approved-review items come first, then
    item id. Refusal candidates come from the non-answerable pool only —
    never from the answer set. Raises ``ValueError`` when a pool cannot
    fill its quota (never silently shrinks the sample).
    """
    answerable = [i for i in gold_items if (i.get("answerability") or {}).get("page") == ANSWERABLE]
    refusal_pool = [i for i in gold_items if i not in answerable]

    by_category: dict[str, list[dict[str, Any]]] = {}
    for item in answerable:
        by_category.setdefault(str(item.get("category", "other")), []).append(item)

    if len(answerable) < n_answers:
        raise ValueError(
            f"answerable pool too small: {len(answerable)} < {n_answers}"
        )

    # Largest remainder allocation over category proportions.
    quotas: dict[str, int] = {}
    fractions: dict[str, float] = {}
    for category, items in by_category.items():
        exact = n_answers * len(items) / len(answerable)
        quotas[category] = int(exact)
        fractions[category] = exact - int(exact)
    leftover = n_answers - sum(quotas.values())
    for category in sorted(fractions, key=lambda c: (-fractions[c], c))[:leftover]:
        quotas[category] += 1

    for category, quota in quotas.items():
        if len(by_category[category]) < quota:
            raise ValueError(
                f"category pool too small: {category} has {len(by_category[category])} < {quota}"
            )

    answers: list[dict[str, Any]] = []
    for category in sorted(quotas):
        ordered = sorted(by_category[category], key=_rank_key)
        answers.extend(ordered[: quotas[category]])

    candidates = sorted(refusal_pool, key=_rank_key)[:n_refusal_candidates]
    return {"answers": answers, "refusal_candidates": candidates}


# ---------------------------------------------------------------------------
# Record assembly
# ---------------------------------------------------------------------------


def build_record(
    item: dict[str, Any],
    *,
    terminal: dict[str, Any],
    assistant_message: Any,
    collection_id: int,
    conversation_id: int,
    config_hash: str,
    git_sha: str,
    created_at: str,
) -> dict[str, Any]:
    """Assemble one corpus record from a terminal frame + persisted message row."""
    data = terminal.get("data") or {}
    event = str(terminal.get("event", ""))
    outcome = event if event in ("answer", "refusal", "failure") else "failure"
    trace = getattr(assistant_message, "trace_json", None) or {}

    refusal_reason: str | None = None
    error: str | None = None
    if outcome == "refusal":
        refusal_reason = data.get("reason") or trace.get("refusal_reason")
    elif outcome == "failure":
        error = data.get("error") or trace.get("error")

    return {
        "schema_version": 1,
        "task": "P4-T08",
        "item_id": str(item.get("id", "")),
        "question": item.get("question"),
        "category": item.get("category"),
        "language": item.get("language"),
        "collection_id": collection_id,
        "conversation_id": conversation_id,
        "trace_id": data.get("trace_id") or trace.get("trace_id"),
        "outcome": outcome,
        "refusal_reason": refusal_reason,
        "error": error,
        "answer_json": getattr(assistant_message, "answer_json", None),
        "verifier_records": list(getattr(assistant_message, "verifier_json", None) or []),
        "trace": trace,
        "gold": {
            "expected_answer": item.get("expected_answer"),
            "expected_sources": item.get("expected_sources") or [],
            "answerability": item.get("answerability") or {},
            "review_status": (item.get("review") or {}).get("status"),
        },
        "config_hash": config_hash,
        "git_sha": git_sha,
        "created_at": created_at,
    }


def _displayed_texts(record: dict[str, Any]) -> tuple[set[str], str]:
    answer_json = record.get("answer_json") or {}
    texts: set[str] = set()
    for paragraph in answer_json.get("paragraphs") or []:
        for sentence in paragraph or []:
            if sentence.get("text"):
                texts.add(str(sentence["text"]))
    return texts, str(answer_json.get("summary") or "")


def removed_claim_lines(record: dict[str, Any]) -> list[dict[str, Any]]:
    """Every verifier-removed claim with verdict, reason, and final association.

    ``regenerated`` reports whether a strict regeneration round ran for this
    item; ``appears_in_final`` must be ``False`` for an honest corpus — the
    audit flags any ``True`` as ``removed_claim_displayed``.
    """
    pipeline = (record.get("trace") or {}).get("pipeline") or {}
    attempts = pipeline.get("attempts") or []
    regenerated = bool(pipeline.get("regenerations")) or len(attempts) > 1
    displayed_texts, summary = _displayed_texts(record)

    lines: list[dict[str, Any]] = []
    for attempt in attempts:
        for removed in attempt.get("removed") or []:
            text = removed.get("text")
            appears = bool(text) and (
                text in displayed_texts or (bool(summary) and str(text) in summary)
            )
            lines.append({
                "item_id": record.get("item_id"),
                "attempt": attempt.get("attempt"),
                "claim_index": removed.get("claim_index"),
                "text": text,
                "status": removed.get("status"),
                "reason": removed.get("reason"),
                "chunk_ids": list(removed.get("chunk_ids") or []),
                "regenerated": regenerated,
                "appears_in_final": appears,
            })
    return lines


# ---------------------------------------------------------------------------
# Artifact writing
# ---------------------------------------------------------------------------


def write_records(records: Sequence[dict[str, Any]], out_dir: Path | str) -> None:
    """Write per-item answer JSON, corpus JSONL, and removed-claims JSONL."""
    out = Path(out_dir)
    answers_dir = out / "answers"
    answers_dir.mkdir(parents=True, exist_ok=True)
    for record in records:
        path = answers_dir / f"{record['item_id']}.json"
        path.write_text(
            json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    with (out / "corpus.jsonl").open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(
                json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                + "\n"
            )
    with (out / "removed_claims.jsonl").open("w", encoding="utf-8") as handle:
        for record in records:
            for line in removed_claim_lines(record):
                handle.write(json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n")


def _refusal_mechanism(record: dict[str, Any]) -> str:
    """Classify one refusal by the mechanism the recorded trace shows.

    - no pipeline row: the abstention gate refused before the answer stage;
    - any attempt ``all_removed``: the verifier removed every claim;
    - every attempt with zero claims and nothing removed: the answerer's own
      abstention (the payload carried ``abstain=true``, so no claim ever
      reached the verifier);
    - otherwise: the removal-policy path refused after partial removals.
    """
    trace = record.get("trace") or {}
    pipeline = trace.get("pipeline")
    if not pipeline:
        return "retrieval abstention (refused before the answer pipeline ran)"
    attempts = pipeline.get("attempts") or []
    for attempt in attempts:
        if attempt.get("all_removed"):
            return "all claims removed by the verifier (model insufficiency)"
    if attempts and all(int(a.get("total_claims") or 0) == 0 for a in attempts):
        return "model abstention (answerer returned abstain=true; context judged insufficient)"
    return "removal-policy refusal"


def write_reports(
    records: Sequence[dict[str, Any]],
    out_dir: Path | str,
    metrics: dict[str, Any],
    violations: Sequence[dict[str, Any]],
) -> None:
    """Write the human-readable proof: corpus summary, refusals, metrics."""
    out = Path(out_dir)

    lines = [
        "# P4-T08 recorded answer corpus (draft v1 questions)",
        "",
        f"Generated: {datetime.now(UTC).isoformat(timespec='seconds')}",
        "",
        f"- Runs: {len(records)} "
        f"({metrics['counts']['answers']} answers, {metrics['counts']['refusals']} refusals, "
        f"{metrics['counts']['failures']} failures)",
        "- Pipeline: production ``stream_chat`` (rewrite → retrieval → rerank → "
        "abstention → verified-answer pipeline → citation resolution)",
        "- Retrieval scope: full collection (production-realistic; gold "
        "``document_scope`` not imposed)",
        "",
        "| item | category | language | outcome | claims | removed | regen | gateway | total ms |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for record in records:
        pipeline = (record.get("trace") or {}).get("pipeline") or {}
        attempts = pipeline.get("attempts") or []
        total_claims = sum(int(a.get("total_claims") or 0) for a in attempts)
        removed_count = sum(int(a.get("removed_count") or 0) for a in attempts)
        gateway = ((record.get("trace") or {}).get("gateway_calls") or {}).get("total", "?")
        latency = ((record.get("trace") or {}).get("latency_ms") or {}).get("total", "?")
        lines.append(
            f"| {record.get('item_id')} | {record.get('category')} | "
            f"{record.get('language')} | {record.get('outcome')} | {total_claims or '-'} | "
            f"{removed_count or '-'} | {pipeline.get('regenerations', '-')} | {gateway} | {latency} |"
        )
    (out / "answer_corpus.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    refusal_lines = [
        "# P4-T08 refusal examples",
        "",
        "Honest refusals only — every candidate ran the real pipeline; a",
        "candidate that produced an answer is recorded as one (not a refusal).",
        "",
    ]
    for record in records:
        if record.get("outcome") != "refusal":
            continue
        refusal_lines += [
            f"## {record.get('item_id')} — {record.get('category')}",
            "",
            f"- Question: {record.get('question')}",
            f"- Mechanism: {_refusal_mechanism(record)}",
            f"- Reason: {record.get('refusal_reason')}",
            f"- Verifier records: {len(record.get('verifier_records') or [])}",
            "",
        ]
    (out / "refusals.md").write_text("\n".join(refusal_lines) + "\n", encoding="utf-8")

    precision = metrics["citation_precision"]
    unsupported = metrics["unsupported_claim_rate"]
    coverage = metrics["citation_coverage"]

    def fmt(value: Any) -> str:
        return "n/a" if value is None else f"{value:.4f}" if isinstance(value, float) else str(value)

    metric_lines = [
        "# P4-T08 draft metrics (draft_v1 questions, recorded corpus)",
        "",
        "Measured on the recorded corpus above; gold labels from draft_v1",
        "``expected_sources``. Citations match exactly on",
        "``(document_id, chunk_id)`` via the trace label map — no heuristics.",
        "",
        f"- Citation precision: **{fmt(precision['precision'])}** "
        f"({precision['matched']}/{precision['displayed']} displayed chips matched gold)",
        f"- Unsupported claim rate: **{fmt(unsupported['rate'])}** "
        f"({unsupported['unsupported']}/{unsupported['claims']} initial claims; "
        f"P4 gate ceiling 3%; fail-closed unavailable/failed counted separately: "
        f"{unsupported['unavailable']})",
        f"- Citation coverage (recall prep): **{fmt(coverage['coverage'])}** "
        f"({coverage['covered']}/{coverage['expected']} gold chunks cited)",
        f"- Audit violations: **{len(violations)}**",
        "",
    ]
    if coverage["missing"]:
        metric_lines += ["Missing expected citations (item-level gold chunks not cited):", ""]
        metric_lines += [
            f"- {item_id}: document `{document_id}` / chunk `{chunk_id}`"
            for item_id, document_id, chunk_id in coverage["missing"]
        ]
        metric_lines.append("")
    if violations:
        metric_lines += ["## Audit violations", ""]
        metric_lines += [f"- {json.dumps(v, ensure_ascii=False, sort_keys=True)}" for v in violations]
        metric_lines.append("")
    (out / "draft_metrics.md").write_text("\n".join(metric_lines) + "\n", encoding="utf-8")
    (out / "draft_metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# Corpus run
# ---------------------------------------------------------------------------


def run_corpus(
    items: Sequence[dict[str, Any]],
    chat: Callable[[dict[str, Any]], dict[str, Any]],
    *,
    out_dir: Path | str,
    config_hash: str,
    git_sha: str,
) -> dict[str, Any]:
    """Run every item through ``chat``, write all artifacts, return the summary.

    ``chat`` maps one gold item to one recorded corpus row; production wiring
    is :func:`build_live_chat`, tests inject a fake. The summary carries the
    audit violations — callers must treat a non-empty list as failure.
    """
    del config_hash, git_sha  # provenance travels inside each record via chat
    records = [chat(item) for item in items]
    write_records(records, out_dir)
    violations = audit_corpus(records)
    metrics = measure(records)
    write_reports(records, out_dir, metrics, violations)
    return {"counts": metrics["counts"], "violations": violations, "metrics": metrics}


# ---------------------------------------------------------------------------
# Live wiring (hosted; requires explicit approval at the CLI flag)
# ---------------------------------------------------------------------------


def build_live_chat(
    *,
    settings: Any,
    repo: Any,
    services: Any,
    collection: Any,
    user_id: int,
    config_hash: str,
    git_sha: str,
    clock: Callable[[], datetime] | None = None,
    gate_off: bool = False,
) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """Production ``chat`` callable: one fresh conversation per item.

    ``gate_off`` passes the orchestrator's explicit abstention overrides
    (``None`` threshold/version -> the ``gate_disabled_uninitialized`` path,
    D-P5-01) so a calibration corpus records model/verifier refusals only.
    The committed frozen config is never touched; the overrides exist for
    tests and draft runs (see chat_orchestrator's ``_UNSET`` sentinels).
    """
    from apps.api.schemas.events import ChatRequest
    from apps.api.services.chat_orchestrator import stream_chat

    clock = clock or (lambda: datetime.now(UTC))
    gate_overrides = (
        {"abstention_threshold": None, "abstention_threshold_version": None}
        if gate_off
        else {}
    )

    def chat(item: dict[str, Any]) -> dict[str, Any]:
        conversation = repo.create_conversation(collection_id=collection.id, user_id=user_id)
        if conversation is None:
            raise RuntimeError("create_conversation returned None")
        body = ChatRequest(
            collection_id=collection.id,
            conversation_id=conversation.id,
            question=item["question"],
            doc_ids=None,  # production-realistic full-collection scope
        )
        frames = list(stream_chat(
            settings=settings,
            repo=repo,
            services=services,
            body=body,
            collection=collection,
            **gate_overrides,
        ))
        if not frames:
            raise RuntimeError(f"stream_chat yielded no frames for {item.get('id')}")
        terminal = frames[-1]
        assistants = [
            message
            for message in repo.list_messages(conversation_id=conversation.id)
            if message.role == "assistant"
        ]
        if not assistants:
            raise RuntimeError(f"no persisted assistant row for {item.get('id')}")
        return build_record(
            item,
            terminal=terminal,
            assistant_message=assistants[-1],
            collection_id=collection.id,
            conversation_id=conversation.id,
            config_hash=config_hash,
            git_sha=git_sha,
            created_at=clock().isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        )

    return chat


def _load_env_file(path: Path) -> dict[str, str]:
    """Parse a .env-style file silently (values are never printed)."""
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="P4-T08 answer-corpus runner")
    parser.add_argument("--gold", default=str(DEFAULT_GOLD_PATH))
    parser.add_argument("--out-dir", default=str(REPO_ROOT / "proof" / "P4"))
    parser.add_argument("--n-answers", type=int, default=30)
    parser.add_argument("--n-refusals", type=int, default=6,
                        help="non-answerable candidates to run (honest refusals only)")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_DIR))
    parser.add_argument("--live", action="store_true",
                        help="REQUIRED for hosted calls; without it this is a dry run")
    parser.add_argument("--re-render", action="store_true",
                        help="rebuild reports/metrics from an existing corpus.jsonl "
                             "(pure functions over recorded rows; zero hosted calls)")
    parser.add_argument("--env-file", default=None, help="optional .env to read silently")
    parser.add_argument("--collection-id", type=int, default=None)
    parser.add_argument("--user-id", type=int, default=None)
    parser.add_argument("--gate-off", action="store_true",
                        help="calibration runs only: pass explicit abstention "
                             "overrides (None) so the gate records "
                             "gate_disabled_uninitialized instead of the frozen "
                             "config threshold; the committed config is untouched")
    args = parser.parse_args(argv)

    if args.gate_off and not args.live:
        print("--gate-off only makes sense with --live", file=sys.stderr)
        return 2

    if args.re_render:
        # Pure re-render over recorded rows: metrics + audit + reports, zero
        # hosted calls, no --live/--collection-id required.
        corpus_path = Path(args.out_dir) / "corpus.jsonl"
        if not corpus_path.exists():
            print(f"--re-render: no corpus.jsonl under {args.out_dir}", file=sys.stderr)
            return 2
        records = [
            json.loads(line)
            for line in corpus_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        violations = audit_corpus(records)
        metrics = measure(records)
        write_reports(records, args.out_dir, metrics, violations)
        counts = metrics["counts"]
        print(f"re-rendered: {counts['records']} records ({counts['answers']} answers, "
              f"{counts['refusals']} refusals, {counts['failures']} failures) "
              f"from {corpus_path}")
        for violation in violations:
            print(f"  {json.dumps(violation, ensure_ascii=False, sort_keys=True)}")
        return 2 if violations else 0

    gold_items = load_gold_items(args.gold)
    selection = select_corpus_items(
        gold_items,
        n_answers=args.n_answers,
        n_refusal_candidates=args.n_refusals,
    )
    items = selection["answers"] + selection["refusal_candidates"]
    print(f"selection: {len(selection['answers'])} answers + "
          f"{len(selection['refusal_candidates'])} refusal candidates = {len(items)} runs")
    for item in items:
        print(f"  {item['id']} [{item['category']}/{item['language']}]")

    if not args.live:
        print("dry run: no artifacts written, zero hosted calls (pass --live to run)")
        return 0

    if args.collection_id is None or args.user_id is None:
        print("--live requires --collection-id and --user-id", file=sys.stderr)
        return 2

    import os

    env: dict[str, str] = {}
    if args.env_file:
        env = _load_env_file(Path(args.env_file))
    dsn = env.get("DATABASE_URL") or os.environ.get("DATABASE_URL", "")
    api_key = env.get("NVIDIA_API_KEY") or os.environ.get("NVIDIA_API_KEY", "")
    if not dsn or not api_key:
        print("--live requires DATABASE_URL and NVIDIA_API_KEY (env or --env-file)",
              file=sys.stderr)
        return 2

    from apps.api.config import Settings
    from apps.api.db.repository import PsycopgRepository
    from apps.api.hosted_calls import assert_hosted_call_allowed
    from apps.api.nim_gateway.transport import LIVE_REASON
    from apps.api.services.chat_orchestrator import default_chat_services

    settings = Settings(
        environment="development",
        fixtures_only=False,
        development_user_id="dev-local",
        log_level="INFO",
        upload_max_bytes=52428800,
        nim_api_key=api_key,
        allow_live_nim=True,
        live_call_reason=LIVE_REASON,
    )
    assert_hosted_call_allowed(settings)

    repo = PsycopgRepository(dsn)
    services = default_chat_services(settings)
    collection = repo.get_collection(collection_id=args.collection_id, user_id=args.user_id)
    if collection is None:
        print(f"collection {args.collection_id} not found for user {args.user_id}",
              file=sys.stderr)
        return 2

    print(f"live run: {len(items)} items through the production pipeline "
          f"(~{len(items) * 6} hosted calls estimated; guard passed)")
    summary = run_corpus(
        items,
        build_live_chat(
            settings=settings,
            repo=repo,
            services=services,
            collection=collection,
            user_id=args.user_id,
            config_hash=config_hash(args.config),
            git_sha=git_head_sha(),
            gate_off=args.gate_off,
        ),
        out_dir=args.out_dir,
        config_hash=config_hash(args.config),
        git_sha=git_head_sha(),
    )
    counts = summary["counts"]
    print(f"done: {counts['records']} runs ({counts['answers']} answers, "
          f"{counts['refusals']} refusals, {counts['failures']} failures)")
    print(f"audit violations: {len(summary['violations'])}")
    for violation in summary["violations"]:
        print(f"  {json.dumps(violation, ensure_ascii=False, sort_keys=True)}")
    return 2 if summary["violations"] else 0


if __name__ == "__main__":
    raise SystemExit(main())