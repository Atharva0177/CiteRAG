"""P6-T07: live citation-gate driver — run the frozen gold set through the
production chat pipeline and audit 20 sampled citation highlights.

Drives every gold item through ``stream_chat`` (the same code path POST
/chat uses: rewrite → retrieval → rerank → abstention → verified answer →
citation resolution) against the live local stack (PG 55440 + Qdrant 6333 +
vLLM embed/rerank) and the sanctioned hosted NIM path (``--live`` only,
frozen :data:`LIVE_REASON` guard).

Artifacts (default under ``proof/P6``):

- ``live_citation_records.jsonl`` — one record per gold item:
  ``{gold_id, question, outcome, refusal, citations, trace_id}`` where
  ``citations`` are the wire citation-resolution rows (blocks carry
  ``block_id``/``page_no``/``bbox_pdf``/``class``/``html``).
- ``live_gate_gold.jsonl`` — the answerable subset of the frozen gold set
  (unanswerable items are refusal-verified separately, not citation-audited;
  the subset filter is answerability-only, never verdict-based).
- ``highlight_audit.csv`` — the 20-row audit sample written by
  :mod:`packages.eval.audit_highlights` (deterministic rarest-category-first
  round-robin; verdicts are not consulted).

Usage (live, spends hosted quota):

    python -m packages.eval.run_p6_t07_gate --live \\
        --collection-id 1 --user-id 4 --env-file .env

Without ``--live`` this is a dry run: the selection is printed, zero hosted
calls, zero artifacts.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.eval.run_answer_draft import _load_env_file
from packages.eval.run_retrieval import load_gold_items

REPO_ROOT = Path(__file__).resolve().parents[2]
# The frozen P5-T01 gold set — never the draft corpus.
DEFAULT_GOLD = REPO_ROOT / "packages" / "eval" / "gold" / "final_v1.jsonl"

TERMINAL_OUTCOMES = ("answer", "refusal", "failure")


def extract_record(item: dict[str, Any], terminal: dict[str, Any]) -> dict[str, Any]:
    """One auditable record from a gold item + terminal stream frame."""
    event = str(terminal.get("event", ""))
    data = terminal.get("data") or {}
    outcome = event if event in TERMINAL_OUTCOMES else "failure"
    return {
        "gold_id": str(item.get("id", "")),
        "question": item.get("question"),
        "outcome": outcome,
        "refusal": outcome == "refusal",
        "citations": list(data.get("citations") or []),
        "trace_id": data.get("trace_id"),
    }


def split_gold(rows: Sequence[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Answerability-only split — the citation gate audits answerable rows."""
    answerable: list[dict[str, Any]] = []
    unanswerable: list[dict[str, Any]] = []
    for row in rows:
        answerability = row.get("answerability") or {}
        if answerability.get("chunk") == "unanswerable" or not (row.get("expected_sources") or []):
            unanswerable.append(row)
        else:
            answerable.append(row)
    return answerable, unanswerable


def write_jsonl(rows: Sequence[dict[str, Any]], path: Path | str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def build_live_chat(
    *,
    settings: Any,
    repo: Any,
    services: Any,
    collection: Any,
    user_id: int,
    clock: Callable[[], datetime] | None = None,
) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """Production ``chat`` callable: one fresh conversation per gold item."""
    from apps.api.schemas.events import ChatRequest
    from apps.api.services.chat_orchestrator import stream_chat

    clock = clock or (lambda: datetime.now(UTC))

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
        ))
        if not frames:
            raise RuntimeError(f"stream_chat yielded no frames for {item.get('id')}")
        record = extract_record(item, frames[-1])
        record["conversation_id"] = conversation.id
        record["run_at"] = clock().isoformat(timespec="seconds").replace("+00:00", "Z")
        return record

    return chat


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--gold", default=str(DEFAULT_GOLD))
    parser.add_argument("--out-dir", default=str(REPO_ROOT / "proof" / "P6"))
    parser.add_argument("--sample", type=int, default=20, help="audit sample size (0 = all)")
    parser.add_argument("--live", action="store_true",
                        help="REQUIRED for hosted calls; without it this is a dry run")
    parser.add_argument("--env-file", default=None, help="optional .env to read silently")
    parser.add_argument("--collection-id", type=int, default=None)
    parser.add_argument("--user-id", type=int, default=None)
    parser.add_argument("--only-records", type=Path, default=None,
                        help="skip the live run and audit these existing records instead")
    args = parser.parse_args(argv)

    from packages.eval.audit_highlights import main as audit_main

    gold_items = load_gold_items(args.gold)
    answerable, unanswerable = split_gold(gold_items)
    out_dir = Path(args.out_dir)
    records_path = out_dir / "live_citation_records.jsonl"
    subset_path = out_dir / "live_gate_gold.jsonl"

    if args.only_records is not None:
        records_path = args.only_records
    elif not args.live:
        print(f"dry run: {len(answerable)} answerable + {len(unanswerable)} unanswerable "
              f"= {len(gold_items)} items; zero hosted calls (pass --live to run)")
        for item in gold_items:
            print(f"  {item['id']} [{item.get('category')}/{item.get('language')}]")
        return 0

    if args.only_records is None:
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

        print(f"live run: {len(gold_items)} items through the production pipeline "
              f"(~{len(gold_items) * 6} hosted calls estimated; guard passed)")
        chat = build_live_chat(
            settings=settings,
            repo=repo,
            services=services,
            collection=collection,
            user_id=args.user_id,
        )
        records: list[dict[str, Any]] = []
        for index, item in enumerate(gold_items, start=1):
            record = chat(item)
            records.append(record)
            write_jsonl(records, records_path)  # crash-safe: every run persisted
            print(f"  [{index}/{len(gold_items)}] {record['gold_id']} -> {record['outcome']}",
                  flush=True)
        print(f"live run done: {len(records)} records -> {records_path}")

    # Audit: answerable subset only — refusal rows are UC5 territory, not
    # citation highlights. The subset filter is answerability-only.
    write_jsonl(answerable, subset_path)
    audit_args = [
        "--gold", str(subset_path),
        "--actual", str(records_path),
        "--out", str(out_dir / "highlight_audit.csv"),
        "--sample", str(args.sample),
        # The gate samples citations: only rows the run answered with
        # citation records have a highlight to audit. Refusal/failure rows
        # are printed by the audit (excluded counts) and documented in the
        # proof — never silently dropped.
        "--population", "gate",
    ]
    print(f"audit: python -m packages.eval.audit_highlights {' '.join(audit_args)}")
    return audit_main(audit_args)


if __name__ == "__main__":
    raise SystemExit(main())