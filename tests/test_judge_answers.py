"""P5-T06 judge: offline tests — recorded-fixture call path, zero hosted quota.

Every test here exercises the judge driver with an injected fake ``call``
function (or a replay of recorded raw judgments); none may touch the network.
"""

import hashlib
import json

import pytest

from apps.api.config import Settings
from apps.api.hosted_calls import HostedCallError
from packages.eval.judge_answers import (
    JUDGE_LIVE_REASON,
    JUDGE_MODEL,
    JudgeParseError,
    JudgePrompt,
    assert_judge_live_allowed,
    build_judge_body,
    candidate_answer_text,
    judge_population,
    language_slices,
    load_judge_prompt,
    parse_judge_output,
    replay_raw_judgments,
    run_judge,
)

SECRET = "unit-test-secret-value"


def settings(**changes):
    values = {
        "environment": "test",
        "fixtures_only": False,
        "development_user_id": "dev-local",
        "log_level": "INFO",
        "nim_api_key": SECRET,
        "allow_live_nim": True,
        "live_call_reason": JUDGE_LIVE_REASON,
    }
    return Settings(**(values | changes))


def gold_item(item_id: str = "gold-final-v1-001", language: str = "en") -> dict:
    return {
        "id": item_id,
        "language": language,
        "question": "What are the standard working hours?",
        "expected_answer": "9:30 a.m. to 6:00 p.m., Monday through Friday.",
    }


def answer_record(item_id: str = "gold-final-v1-001", language: str = "en", **extra) -> dict:
    record = {
        "item_id": item_id,
        "language": language,
        "outcome": "answer",
        "answer_json": {
            "abstain": False,
            "abstain_reason": None,
            "summary": "Standard hours are 9:30 to 6:00.",
            "paragraphs": [
                [
                    {"text": "Work runs 9:30 a.m.", "type": "fact", "chunk_ids": ["C1"], "quote": None},
                    {"text": "through 6:00 p.m.", "type": "fact", "chunk_ids": ["C1"], "quote": None},
                ],
                [{"text": "A meal break is 45 minutes.", "type": "fact", "chunk_ids": ["C1"], "quote": None}],
            ],
        },
    }
    record.update(extra)
    return record


def fake_prompt(body: str = "RUBRIC") -> JudgePrompt:
    return JudgePrompt(version="p5-t06-judge-v1", body=body, sha256="y" * 64)


def fake_call(content: str = '{"score": 1.0, "rationale": "matches gold"}'):
    """A call function returning one canned chat-completion response body."""
    calls: list[dict] = []

    def call(body: dict) -> dict:
        calls.append(body)
        return {"choices": [{"message": {"content": content}}]}

    return call, calls


def test_judge_model_is_the_dp5_07_substitute():
    # D-P5-07: Ultra is not provisioned for this account (deterministic
    # account-level 404 on the chat route, catalog still lists it); the P5
    # judge swaps to qwen4-35b-a3b — the former verify primary (vetted in
    # P4), not used by the answer or verify roles of the evaluated pipeline.
    assert JUDGE_MODEL == "qwen/qwen4-35b-a3b"


def test_load_judge_prompt_reads_version_body_and_hash(tmp_path):
    path = tmp_path / "judge.txt"
    text = "# version: p5-t06-judge-v1\n# comment stays out of the body\nJudge the candidate answer.\n"
    path.write_text(text, encoding="utf-8")
    prompt = load_judge_prompt(path)
    assert prompt.version == "p5-t06-judge-v1"
    assert prompt.body == "Judge the candidate answer."
    # The provenance hash covers the whole file, comments included.
    assert prompt.sha256 == hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_load_judge_prompt_requires_a_version_line(tmp_path):
    path = tmp_path / "judge.txt"
    path.write_text("Judge the candidate answer.\n", encoding="utf-8")
    with pytest.raises(ValueError, match="version"):
        load_judge_prompt(path)


def test_candidate_answer_text_flattens_summary_and_paragraphs():
    text = candidate_answer_text(answer_record()["answer_json"])
    assert "Standard hours are 9:30 to 6:00." in text
    assert "Work runs 9:30 a.m." in text
    assert "through 6:00 p.m." in text
    assert "A meal break is 45 minutes." in text


def test_candidate_answer_text_is_empty_without_payload():
    assert candidate_answer_text(None) == ""
    assert candidate_answer_text({}) == ""


def test_judge_population_selects_answered_items_with_payloads_only():
    golds = [gold_item(f"gold-final-v1-{i:03d}") for i in range(1, 5)]
    records = [
        answer_record("gold-final-v1-001"),
        {"item_id": "gold-final-v1-002", "outcome": "refusal", "answer_json": None},
        {"item_id": "gold-final-v1-003", "outcome": "failure", "answer_json": None},
        answer_record("gold-final-v1-004", answer_json=None),
    ]
    pairs = judge_population(golds, records)
    assert [(item["id"], record["item_id"]) for item, record in pairs] == [
        ("gold-final-v1-001", "gold-final-v1-001")
    ]


def test_judge_population_rejects_unknown_gold_ids():
    with pytest.raises(ValueError, match="unknown gold"):
        judge_population([gold_item()], [answer_record("gold-final-v1-999")])


def test_build_judge_body_pins_model_temperature_and_prompt():
    prompt = fake_prompt("RUBRIC TEXT")
    body = build_judge_body(gold_item(), answer_record(), prompt=prompt)
    assert body["model"] == JUDGE_MODEL
    assert body["temperature"] == 0
    assert body["reasoning_effort"] == "none"
    assert body["messages"][0] == {"role": "system", "content": "RUBRIC TEXT"}
    user_content = body["messages"][1]["content"]
    item = gold_item()
    record = answer_record()
    assert item["question"] in user_content
    assert item["expected_answer"] in user_content
    assert candidate_answer_text(record["answer_json"]) in user_content


def test_parse_judge_output_accepts_strict_json():
    score, rationale = parse_judge_output('{"score": 1.0, "rationale": "fully matches gold"}')
    assert score == 1.0
    assert rationale == "fully matches gold"


def test_parse_judge_output_accepts_integer_scores():
    score, _ = parse_judge_output('{"score": 0, "rationale": "wrong"}')
    assert score == 0.0


@pytest.mark.parametrize(
    "content",
    [
        '{"score": 1.5, "rationale": "out of range"}',
        '{"score": true, "rationale": "bool is not a score"}',
        '{"score": 1.0}',
        '{"rationale": "no score"}',
        '{"score": "1.0", "rationale": "string score"}',
        '```json\n{"score": 1.0, "rationale": "fenced"}\n```',
        "not json at all",
        '{"score": 1.0, "rationale": "   "}',
    ],
)
def test_parse_judge_output_rejects_malformed_content(content):
    with pytest.raises(JudgeParseError):
        parse_judge_output(content)


def test_run_judge_scores_answered_items_and_records_raw_outputs():
    prompt = fake_prompt()
    call, calls = fake_call()
    pairs = [(gold_item(f"gold-final-v1-{i:03d}"), answer_record(f"gold-final-v1-{i:03d}")) for i in (1, 2)]
    result = run_judge(pairs, call=call, prompt=prompt, judged_at="2026-12-24T00:00:00+00:00")
    assert len(calls) == 2
    assert result.scores == {"gold-final-v1-001": 1.0, "gold-final-v1-002": 1.0}
    assert result.counts == {"ok": 2, "parse_error": 0, "transport_error": 0}
    row = result.raw_records[0]
    assert row["item_id"] == "gold-final-v1-001"
    assert row["status"] == "ok"
    assert row["model"] == JUDGE_MODEL
    assert row["prompt_version"] == "p5-t06-judge-v1"
    assert row["prompt_sha256"] == "y" * 64
    assert row["raw_output"] == '{"score": 1.0, "rationale": "matches gold"}'
    assert row["score"] == 1.0
    assert row["rationale"] == "matches gold"
    assert row["judged_at"] == "2026-12-24T00:00:00+00:00"
    assert row["language"] == "en"
    assert row["gold_answer"] == gold_item()["expected_answer"]


def test_run_judge_records_parse_failures_without_raising():
    prompt = fake_prompt()

    def flaky_call(body: dict) -> dict:
        content = '{"score": 1.0, "rationale": "matches gold"}'
        if "UNIQUE-999" in body["messages"][1]["content"]:
            content = "garbage"
        return {"choices": [{"message": {"content": content}}]}

    bad_gold = {**gold_item("gold-final-v1-999"), "question": "UNIQUE-999 working hours?"}
    pairs = [
        (gold_item("gold-final-v1-001"), answer_record("gold-final-v1-001")),
        (bad_gold, answer_record("gold-final-v1-999")),
    ]
    result = run_judge(pairs, call=flaky_call, prompt=prompt, judged_at="t")
    assert result.scores == {"gold-final-v1-001": 1.0}
    assert result.counts == {"ok": 1, "parse_error": 1, "transport_error": 0}
    failed = [row for row in result.raw_records if row["status"] == "parse_error"][0]
    assert failed["item_id"] == "gold-final-v1-999"
    assert failed["score"] is None
    assert failed["raw_output"] == "garbage"


def test_run_judge_records_transport_errors_without_raising():
    prompt = fake_prompt()
    pairs = [(gold_item(), answer_record())]
    result = run_judge(pairs, call=lambda body: {"choices": []}, prompt=prompt, judged_at="t")
    assert result.scores == {}
    assert result.counts == {"ok": 0, "parse_error": 0, "transport_error": 1}
    assert result.raw_records[0]["status"] == "transport_error"


def test_run_judge_records_transport_exceptions_as_transport_error_and_continues():
    # D-P5-07 live-run incident: an httpx ReadTimeout propagated out of call()
    # (the old catch only covered malformed response bodies) and killed the
    # whole run, losing every completed judgment. Transport-level exceptions
    # must be recorded per item like any other transport failure.
    prompt = fake_prompt()

    def timeout_on_second(body: dict) -> dict:
        if "UNIQUE-999" in body["messages"][1]["content"]:
            raise TimeoutError("The read operation timed out")
        return {"choices": [{"message": {"content": '{"score": 1.0, "rationale": "ok"}'}}]}

    bad_gold = {**gold_item("gold-final-v1-999"), "question": "UNIQUE-999 working hours?"}
    pairs = [
        (gold_item("gold-final-v1-001"), answer_record("gold-final-v1-001")),
        (bad_gold, answer_record("gold-final-v1-999")),
        (gold_item("gold-final-v1-002"), answer_record("gold-final-v1-002")),
    ]
    result = run_judge(pairs, call=timeout_on_second, prompt=prompt, judged_at="t")
    assert result.counts == {"ok": 2, "parse_error": 0, "transport_error": 1}
    statuses = {row["item_id"]: row["status"] for row in result.raw_records}
    assert statuses["gold-final-v1-999"] == "transport_error"
    assert result.scores == {"gold-final-v1-001": 1.0, "gold-final-v1-002": 1.0}


def test_run_judge_on_row_receives_every_completed_row_in_order():
    prompt = fake_prompt()
    pairs = [(gold_item(f"gold-final-v1-{i:03d}"), answer_record(f"gold-final-v1-{i:03d}")) for i in (1, 2)]
    seen: list[dict] = []
    result = run_judge(
        pairs,
        call=lambda body: {"choices": [{"message": {"content": '{"score": 1.0, "rationale": "ok"}'}}]},
        prompt=prompt,
        judged_at="t",
        on_row=seen.append,
    )
    assert [row["item_id"] for row in seen] == ["gold-final-v1-001", "gold-final-v1-002"]
    assert seen == result.raw_records


def test_load_progress_rows_keeps_final_rows_and_marks_transport_for_retry(tmp_path):
    from packages.eval.judge_answers import load_progress_rows

    path = tmp_path / "raw_judgments_partial.jsonl"
    rows = [
        {"item_id": "a", "status": "ok", "raw_output": '{"score": 1.0, "rationale": "x"}', "score": 1.0},
        {"item_id": "b", "status": "parse_error", "raw_output": "garbage", "score": None},
        {"item_id": "c", "status": "transport_error", "raw_output": None, "score": None},
    ]
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
    kept, retry_ids = load_progress_rows(path)
    assert [row["item_id"] for row in kept] == ["a", "b"]
    assert retry_ids == {"c"}


def test_load_progress_rows_missing_file_is_empty(tmp_path):
    from packages.eval.judge_answers import load_progress_rows

    kept, retry_ids = load_progress_rows(tmp_path / "nope.jsonl")
    assert kept == []
    assert retry_ids == set()


def test_replay_raw_judgments_recomputes_scores_offline(tmp_path):
    prompt = fake_prompt()
    call, _ = fake_call('{"score": 0.5, "rationale": "partial"}')
    pairs = [(gold_item(), answer_record())]
    result = run_judge(pairs, call=call, prompt=prompt, judged_at="t")
    path = tmp_path / "raw_judgments.jsonl"
    path.write_text(
        "\n".join(json.dumps(row) for row in result.raw_records) + "\n", encoding="utf-8"
    )
    raw_records, scores = replay_raw_judgments(path)
    assert scores == {"gold-final-v1-001": 0.5}
    assert raw_records[0]["status"] == "ok"


def test_replay_raw_judgments_excludes_failed_rows(tmp_path):
    prompt = fake_prompt()

    def flaky_call(body: dict) -> dict:
        return {"choices": [{"message": {"content": "garbage"}}]}

    pairs = [(gold_item(), answer_record())]
    result = run_judge(pairs, call=flaky_call, prompt=prompt, judged_at="t")
    path = tmp_path / "raw_judgments.jsonl"
    path.write_text(json.dumps(result.raw_records[0]) + "\n", encoding="utf-8")
    _raw, scores = replay_raw_judgments(path)
    assert scores == {}


def test_replay_raw_judgments_detects_tampered_scores(tmp_path):
    prompt = fake_prompt()
    call, _ = fake_call()
    pairs = [(gold_item(), answer_record())]
    result = run_judge(pairs, call=call, prompt=prompt, judged_at="t")
    row = dict(result.raw_records[0])
    row["score"] = 0.0  # tampered: raw output parses to 1.0
    path = tmp_path / "raw_judgments.jsonl"
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    with pytest.raises(JudgeParseError, match="tamper"):
        replay_raw_judgments(path)


def test_language_slices_report_per_language_and_combined():
    rows = []
    for i, (language, score) in enumerate([("en", 1.0), ("en", 0.5), ("hi", 0.0)]):
        rows.append(
            {
                "item_id": f"gold-final-v1-{i:03d}",
                "language": language,
                "status": "ok",
                "score": score,
            }
        )
    scores = {row["item_id"]: row["score"] for row in rows}
    slices = language_slices(rows, scores)
    assert slices["en"] == {"n": 2, "mean": 0.75}
    assert slices["hi"] == {"n": 1, "mean": 0.0}
    assert slices["mr"] == {"n": 0, "mean": None}
    assert slices["combined"] == {"n": 3, "mean": 0.5}


def test_language_slices_skip_failed_rows():
    rows = [{"item_id": "gold-final-v1-001", "language": "en", "status": "parse_error", "score": None}]
    slices = language_slices(rows, {})
    assert slices["combined"] == {"n": 0, "mean": None}


def test_judge_live_guard_accepts_the_designated_reason():
    assert_judge_live_allowed(settings())


def test_judge_live_guard_rejects_other_procedure_reasons():
    other = settings(live_call_reason="P0-T04 provider availability and contract validation")
    with pytest.raises(HostedCallError, match="CITERAG_LIVE_CALL_REASON"):
        assert_judge_live_allowed(other)


def test_judge_live_guard_rejects_live_disabled():
    with pytest.raises(HostedCallError, match="CITERAG_ALLOW_LIVE_NIM"):
        assert_judge_live_allowed(settings(allow_live_nim=False))


def test_judge_live_guard_rejects_fixture_mode():
    with pytest.raises(HostedCallError, match="fixtures only"):
        assert_judge_live_allowed(settings(fixtures_only=True))