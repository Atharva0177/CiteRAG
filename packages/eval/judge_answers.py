"""P5-T06 judge: score final verified answers against gold answers.

LLM-free by default. This module builds judge requests from the frozen gold
set and a P4/P5-style answer corpus, parses judge output strictly, and
records every raw judgment for offline replay. It never calls a hosted model
by itself: the live transport lives in :func:`run_live`, which is gated by the
same explicit authorization boundary as every other hosted procedure
(``CITERAG_ALLOW_LIVE_NIM`` + ``CITERAG_LIVE_CALL_REASON`` equal to
:data:`JUDGE_LIVE_REASON`).

Judge model per DECISION.md D-P5-07: ``qwen/qwen4-35b-a3b`` on the
integrate.api.nvidia.com chat route. The P5-designated Ultra model
(``nvidia/nemotron-3-ultra-550b-a55b``, D-F03/D-F08 addendum) is not
provisioned for this account — the catalog still lists it, but the chat
route returns a deterministic account-level 404 (recorded in D-P5-07).
qwen4-35b-a3b is the former verify primary (vetted in P4), is not used by
the answer or verify roles of the evaluated pipeline, and passed the real
judge prompt with strict-JSON parse before the swap. Structured output is
unsupported for the substitute as well, so judge JSON stays prompted and is
parsed strictly here — same policy as the verifier since D-P4-02/D-P5-04.
A parse failure is recorded per item (``parse_error``), never silently
dropped and never retried within the run: the correctness mean only covers
items with a valid recorded judgment.

Score files are ``{item_id, score}`` JSONL rows accepted by
:func:`packages.eval.schemas.validate_judge_scores` and consumed by
:mod:`packages.eval.run_full` via ``--judge``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from apps.api.config import Settings, load_settings
from apps.api.hosted_calls import HostedCallError, assert_hosted_call_allowed

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_GOLD_PATH = REPO_ROOT / "packages" / "eval" / "gold" / "final_v1.jsonl"
DEFAULT_PROMPT_PATH = REPO_ROOT / "config" / "prompts" / "judge.txt"
DEFAULT_MODELS_PATH = REPO_ROOT / "config" / "models.yaml"

# Judge model per DECISION.md D-P5-07 (swap from the P5-designated Ultra
# model, which is not provisioned for this account: deterministic
# account-level 404 on the chat route). Structured output is unsupported,
# so the judge request pins temperature 0 and reasoning_effort "none" for
# determinism.
JUDGE_MODEL = "qwen/qwen4-35b-a3b"
JUDGE_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
JUDGE_LIVE_REASON = "P5-T06 judge of final verified answers"
JUDGE_MAX_TOKENS = 512
# Serial pacing floor shared with the gateway contract (config/models.yaml
# gateway.min_start_interval_seconds); the judge is an evaluation tool, not a
# production role, so it paces itself instead of routing through the frozen
# role gateway.
MIN_START_INTERVAL_SECONDS = 1.6
LANGUAGES = ("en", "hi", "mr")

_VERSION_RE = re.compile(r"^#?\s*version:\s*(\S+)\s*$", re.MULTILINE)


class JudgeParseError(ValueError):
    """Judge output or a recorded judgment violates the strict contract."""


@dataclass(frozen=True)
class JudgePrompt:
    """Versioned judge prompt; ``#`` comment lines stay out of the body."""

    version: str
    body: str
    sha256: str  # of the whole prompt file, comments included (provenance)


def load_judge_prompt(path: Path | str = DEFAULT_PROMPT_PATH) -> JudgePrompt:
    """Load the versioned judge prompt; a ``version:`` header is mandatory."""
    file_path = Path(path)
    try:
        text = file_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"cannot read judge prompt {path}: {exc}") from exc
    match = _VERSION_RE.search(text)
    if match is None:
        raise ValueError(f"judge prompt {path} is missing a 'version:' header")
    body = "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    ).strip()
    if not body:
        raise ValueError(f"judge prompt {path} has an empty body")
    return JudgePrompt(
        version=match.group(1),
        body=body,
        sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )


def candidate_answer_text(answer_json: Any) -> str:
    """Flatten an answer payload (summary + paragraphs of sentences) to text."""
    if not isinstance(answer_json, dict):
        return ""
    parts: list[str] = []
    summary = answer_json.get("summary")
    if isinstance(summary, str) and summary.strip():
        parts.append(summary.strip())
    paragraphs = answer_json.get("paragraphs")
    if isinstance(paragraphs, list):
        for paragraph in paragraphs:
            if not isinstance(paragraph, list):
                continue
            sentences: list[str] = []
            for sentence in paragraph:
                if not isinstance(sentence, dict):
                    continue
                text = sentence.get("text")
                if isinstance(text, str) and text.strip():
                    sentences.append(text.strip())
            if sentences:
                parts.append(" ".join(sentences))
    return "\n\n".join(parts)


def judge_population(
    gold_items: Sequence[dict[str, Any]],
    records: Sequence[dict[str, Any]],
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Pairs of (gold item, corpus record) for every judgeable answered item.

    Judgeable means ``outcome == "answer"`` with a non-empty ``answer_json``;
    refusals and failures are covered by refusal accuracy, not the judge.
    Unknown gold ids fail explicitly (same posture as :mod:`run_full`).
    """
    gold_by_id = {str(item["id"]): item for item in gold_items}
    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for record in records:
        if record.get("outcome") != "answer" or not record.get("answer_json"):
            continue
        item_id = str(record.get("item_id"))
        gold = gold_by_id.get(item_id)
        if gold is None:
            raise ValueError(f"corpus records reference unknown gold id {item_id!r}")
        pairs.append((gold, record))
    return pairs


def build_judge_body(
    gold_item: dict[str, Any],
    record: dict[str, Any],
    *,
    prompt: JudgePrompt,
) -> dict[str, Any]:
    """One deterministic judge request body (temperature 0, reasoning off)."""
    user_content = (
        f"Question: {gold_item.get('question')}\n"
        f"Gold answer: {gold_item.get('expected_answer')}\n"
        f"Candidate answer:\n{candidate_answer_text(record.get('answer_json'))}"
    )
    return {
        "model": JUDGE_MODEL,
        "messages": [
            {"role": "system", "content": prompt.body},
            {"role": "user", "content": user_content},
        ],
        "temperature": 0,
        "max_tokens": JUDGE_MAX_TOKENS,
        "reasoning_effort": "none",
    }


def parse_judge_output(content: Any) -> tuple[float, str]:
    """Strict judge-output parse: raw JSON object ``{"score", "rationale"}`` only."""
    if not isinstance(content, str):
        raise JudgeParseError("judge output must be a string")
    stripped = content.strip()
    if not stripped.startswith("{"):
        raise JudgeParseError("judge output must be a raw JSON object (no fences or commentary)")
    try:
        payload = json.loads(stripped)
    except (json.JSONDecodeError, ValueError) as exc:
        raise JudgeParseError(f"judge output is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise JudgeParseError("judge output must be a JSON object")
    missing = {"score", "rationale"} - set(payload)
    if missing:
        raise JudgeParseError(f"judge output is missing keys {sorted(missing)}")
    score = payload["score"]
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        raise JudgeParseError(f"judge score {score!r} is not a number")
    if not 0.0 <= float(score) <= 1.0:
        raise JudgeParseError(f"judge score {score!r} outside [0, 1]")
    rationale = payload["rationale"]
    if not isinstance(rationale, str) or not rationale.strip():
        raise JudgeParseError("judge rationale must be a non-empty string")
    return float(score), rationale.strip()


@dataclass(frozen=True)
class JudgeRun:
    """Completed judge run: raw records (every item), scores (valid rows only)."""

    raw_records: list[dict[str, Any]]
    scores: dict[str, float]
    counts: dict[str, int]


def run_judge(
    pairs: Sequence[tuple[dict[str, Any], dict[str, Any]]],
    *,
    call: Callable[[dict[str, Any]], dict[str, Any]],
    prompt: JudgePrompt,
    judged_at: str | None = None,
    on_row: Callable[[dict[str, Any]], None] | None = None,
) -> JudgeRun:
    """Judge every pair through ``call`` (chat-completion response bodies).

    Per-item failures are recorded, never raised: a transport-level failure
    (HTTP error, read timeout, malformed response body) is ``transport_error``
    and the run continues with the remaining items; unparseable judge output is
    ``parse_error``; only valid rows enter ``scores``. ``on_row`` — when given —
    receives every completed row in order (checkpointing hook for live runs).
    """
    stamp = judged_at or datetime.now(UTC).isoformat()
    raw_records: list[dict[str, Any]] = []
    scores: dict[str, float] = {}
    counts = {"ok": 0, "parse_error": 0, "transport_error": 0}
    for gold_item, record in pairs:
        item_id = str(record.get("item_id"))
        body = build_judge_body(gold_item, record, prompt=prompt)
        row: dict[str, Any] = {
            "item_id": item_id,
            "language": str(gold_item.get("language") or record.get("language") or ""),
            "question": gold_item.get("question"),
            "gold_answer": gold_item.get("expected_answer"),
            "candidate_answer": candidate_answer_text(record.get("answer_json")),
            "model": JUDGE_MODEL,
            "prompt_version": prompt.version,
            "prompt_sha256": prompt.sha256,
            "raw_output": None,
            "score": None,
            "rationale": None,
            "status": None,
            "judged_at": stamp,
        }
        try:
            response = call(body)
            content = response["choices"][0]["message"]["content"]
        except Exception as error:  # noqa: BLE001 - per-item isolation is the contract
            row["status"] = "transport_error"
            row["error"] = f"{type(error).__name__}: {error}"
            counts["transport_error"] += 1
            raw_records.append(row)
            if on_row is not None:
                on_row(row)
            continue
        row["raw_output"] = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
        try:
            score, rationale = parse_judge_output(content)
        except JudgeParseError:
            row["status"] = "parse_error"
            counts["parse_error"] += 1
            raw_records.append(row)
            if on_row is not None:
                on_row(row)
            continue
        row["status"] = "ok"
        row["score"] = score
        row["rationale"] = rationale
        counts["ok"] += 1
        scores[item_id] = score
        raw_records.append(row)
        if on_row is not None:
            on_row(row)
    return JudgeRun(raw_records=raw_records, scores=scores, counts=counts)


def load_progress_rows(path: Path | str) -> tuple[list[dict[str, Any]], set[str]]:
    """Split a checkpoint file into kept rows and item ids to retry.

    ``ok`` and ``parse_error`` rows are final (a parse failure is never retried
    within or across runs); ``transport_error`` item ids are returned for
    retry. A missing file means "nothing to resume from".
    """
    file_path = Path(path)
    if not file_path.exists():
        return [], set()
    kept: list[dict[str, Any]] = []
    retry_ids: set[str] = set()
    for line in file_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        item_id = str(row.get("item_id"))
        if row.get("status") == "transport_error":
            retry_ids.add(item_id)
        else:
            kept.append(row)
    return kept, retry_ids


def replay_raw_judgments(path: Path | str) -> tuple[list[dict[str, Any]], dict[str, float]]:
    """Recompute scores from recorded raw judgments with zero hosted calls.

    Every ``ok`` row's stored score is re-parsed from its raw output and must
    match — a mismatch means the recorded judgments were tampered with and the
    replay fails explicitly.
    """
    raw_records: list[dict[str, Any]] = []
    scores: dict[str, float] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        raw_records.append(row)
        if row.get("status") != "ok":
            continue
        score, _rationale = parse_judge_output(row.get("raw_output"))
        stored = row.get("score")
        if stored is None or abs(float(stored) - score) > 1e-9:
            raise JudgeParseError(
                f"recorded judgment for {row.get('item_id')!r} was tampered with: "
                f"stored score {stored!r} does not match re-parsed {score}"
            )
        scores[str(row["item_id"])] = score
    return raw_records, scores


def language_slices(
    raw_records: Sequence[dict[str, Any]],
    scores: dict[str, float],
) -> dict[str, dict[str, Any]]:
    """Per-language (en/hi/mr) + combined correctness means over judged items."""
    buckets: dict[str, list[float]] = {lang: [] for lang in LANGUAGES}
    for row in raw_records:
        if row.get("status") != "ok":
            continue
        language = str(row.get("language") or "")
        if language in buckets:
            buckets[language].append(float(row["score"]))
    slices: dict[str, dict[str, Any]] = {}
    for language, values in buckets.items():
        slices[language] = {"n": len(values), "mean": (sum(values) / len(values)) if values else None}
    combined = [value for values in buckets.values() for value in values]
    slices["combined"] = {
        "n": len(combined),
        "mean": (sum(combined) / len(combined)) if combined else None,
    }
    return slices


def assert_judge_live_allowed(settings: Settings) -> None:
    """Judge live calls require the shared hosted-call gate and the judge reason."""
    assert_hosted_call_allowed(settings)
    if settings.live_call_reason != JUDGE_LIVE_REASON:
        raise HostedCallError(f"CITERAG_LIVE_CALL_REASON must equal {JUDGE_LIVE_REASON!r}")


def _live_caller(settings: Settings, *, min_interval_seconds: float):
    """Build the serial, paced live caller for judge requests."""
    import httpx

    client = httpx.Client(
        follow_redirects=False,
        trust_env=False,
        timeout=httpx.Timeout(300.0, connect=10.0),
    )
    last_start = 0.0

    def call(body: dict[str, Any]) -> dict[str, Any]:
        nonlocal last_start
        wait = min_interval_seconds - (time.monotonic() - last_start)
        if wait > 0:
            time.sleep(wait)
        last_start = time.monotonic()
        response = client.post(
            JUDGE_URL,
            json=body,
            headers={
                "Authorization": f"Bearer {settings.nim_api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        response.raise_for_status()
        return response.json()

    return call, client.close


def write_judge_outputs(
    out_dir: Path | str,
    run: JudgeRun | tuple[list[dict[str, Any]], dict[str, float]],
    *,
    slices: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Path]:
    """Persist raw judgments, run_full-compatible scores, and the slice summary."""
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    if isinstance(run, JudgeRun):
        raw_records, scores = run.raw_records, run.scores
    else:
        raw_records, scores = run
    raw_path = directory / "raw_judgments.jsonl"
    raw_path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in raw_records) + "\n",
        encoding="utf-8",
    )
    scores_path = directory / "judge_scores.jsonl"
    scores_path.write_text(
        "\n".join(
            json.dumps({"item_id": item_id, "score": score})
            for item_id, score in sorted(scores.items())
        )
        + ("\n" if scores else ""),
        encoding="utf-8",
    )
    summary_path = directory / "language_summary.json"
    summary_path.write_text(
        json.dumps(slices or {}, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    return {"raw": raw_path, "scores": scores_path, "summary": summary_path}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="P5-T06 judge (live or replay)")
    parser.add_argument("--gold", default=str(DEFAULT_GOLD_PATH))
    parser.add_argument("--corpus", default=None, help="answer corpus JSONL (live mode)")
    parser.add_argument("--out-dir", default=str(REPO_ROOT / "proof" / "P5" / "judge"))
    parser.add_argument("--prompt", default=str(DEFAULT_PROMPT_PATH))
    parser.add_argument(
        "--replay",
        default=None,
        help="recompute scores from a recorded raw_judgments.jsonl (offline, no quota)",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="run the separately authorized live judge procedure (P5-T06)",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="continue from out-dir/raw_judgments_partial.jsonl: keep final rows "
        "(ok/parse_error), retry transport_error items",
    )
    parser.add_argument(
        "--settings",
        default=None,
        help="optional settings YAML for the live procedure (e.g. a gitignored "
        "storage/*-live.yaml with fixtures_only: false, per the P3-T08/P5-T05 "
        "pattern); defaults to config/settings.yaml",
    )
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir)
    try:
        if args.replay:
            raw_records, scores = replay_raw_judgments(args.replay)
            write_judge_outputs(out_dir, (raw_records, scores))
            print(f"replayed {len(raw_records)} recorded judgments; {len(scores)} scored")
            return 0
        if not args.live:
            print("judge runs need --live (authorized procedure) or --replay (offline)", file=sys.stderr)
            return 2
        settings = load_settings(args.settings) if args.settings else load_settings()
        assert_judge_live_allowed(settings)
        from packages.eval.run_full import load_jsonl

        gold_items = load_jsonl(args.gold)
        records = load_jsonl(args.corpus)
        prompt = load_judge_prompt(args.prompt)
        pairs = judge_population(gold_items, records)
        # Incremental checkpointing: every completed row is appended to
        # raw_judgments_partial.jsonl and flushed, so a crash (or Ctrl-C)
        # preserves finished judgments. ``--resume`` keeps final rows and
        # retries only transport_error items.
        partial_path = out_dir / "raw_judgments_partial.jsonl"
        if args.resume and partial_path.exists():
            kept_rows, retry_ids = load_progress_rows(partial_path)
        else:
            kept_rows, retry_ids = [], set()
            partial_path.unlink(missing_ok=True)
        if kept_rows:
            done_ids = {str(row["item_id"]) for row in kept_rows}
            pairs = [pair for pair in pairs if str(pair[1]["item_id"]) not in done_ids]
        print(
            f"resumed with {len(kept_rows)} kept rows, {len(retry_ids)} transport retries, "
            f"{len(pairs)} items to judge",
            file=sys.stderr,
        )
        out_dir.mkdir(parents=True, exist_ok=True)
        call, close = _live_caller(settings, min_interval_seconds=MIN_START_INTERVAL_SECONDS)
        partial = partial_path.open("a", encoding="utf-8")

        def on_row(row: dict[str, Any]) -> None:
            partial.write(json.dumps(row, ensure_ascii=False) + "\n")
            partial.flush()

        try:
            run = run_judge(pairs, call=call, prompt=prompt, on_row=on_row)
        finally:
            partial.close()
            close()
        # Merge resumed rows with this session's rows into the final record set.
        all_rows = kept_rows + run.raw_records
        all_scores = {
            str(row["item_id"]): float(row["score"]) for row in all_rows if row["status"] == "ok"
        }
        all_counts = {"ok": 0, "parse_error": 0, "transport_error": 0}
        for row in all_rows:
            status = str(row.get("status"))
            if status in all_counts:
                all_counts[status] += 1
        run = JudgeRun(raw_records=all_rows, scores=all_scores, counts=all_counts)
        partial_path.unlink(missing_ok=True)
    except (HostedCallError, ValueError) as error:
        print(f"judge failed: {error}", file=sys.stderr)
        return 2
    slices = language_slices(run.raw_records, run.scores)
    paths = write_judge_outputs(out_dir, run, slices=slices)
    print(
        f"judged {run.counts['ok']} ok / {run.counts['parse_error']} parse_error / "
        f"{run.counts['transport_error']} transport_error",
        file=sys.stderr,
    )
    print(json.dumps(slices, sort_keys=True))
    print(f"wrote {paths['raw']}, {paths['scores']}, {paths['summary']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())