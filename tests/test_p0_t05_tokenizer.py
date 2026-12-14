import json
import sys
from collections import UserDict
from types import SimpleNamespace

import pytest

from apps.api.nim_gateway.capabilities import (
    HOSTED_INPUT_LIMIT,
    PINNED_TOKENIZER_REPOSITORY,
    PINNED_TOKENIZER_REVISION,
    HuggingFaceEmbedTokenizer,
    build_boundary_text,
    calibrate_hosted_delta,
    load_pinned_embed_tokenizer,
)
from apps.api.nim_gateway.roles import ResponseValidationError


class FixtureTokenizer:
    def raw_count(self, text):
        return len(text.split())

    def templated_count(self, text, *, input_type):
        assert input_type in {"query", "passage"}
        return self.raw_count(text) + 2

    def repeat_unit(self):
        return "token"

    def metadata(self):
        return {"kind": "fixture_whitespace", "template_overhead": 2, "repeat_unit": "token"}


def test_first_single_passage_calibrates_raw_templated_and_hosted_counts():
    tokenizer = FixtureTokenizer()
    text = "alpha beta"

    assert tokenizer.raw_count(text) == 2
    assert tokenizer.templated_count(text, input_type="passage") == 4
    delta = calibrate_hosted_delta(
        tokenizer,
        [text],
        input_type="passage",
        usage={"total_tokens": 5},
    )

    assert delta == 1


def test_known_delta_must_hold_for_every_input_in_later_batches():
    tokenizer = FixtureTokenizer()

    assert calibrate_hosted_delta(
        tokenizer,
        ["alpha beta", "gamma"],
        input_type="passage",
        usage={"total_tokens": 9},
        known_delta=1,
    ) == 1

    with pytest.raises(ResponseValidationError, match="hosted token usage"):
        calibrate_hosted_delta(
            tokenizer,
            ["alpha beta", "gamma"],
            input_type="passage",
            usage={"total_tokens": 10},
            known_delta=1,
        )


def test_calibration_rejects_missing_nonintegral_or_unanchored_counts():
    tokenizer = FixtureTokenizer()

    for usage in [{}, {"total_tokens": 5.0}, {"total_tokens": True}, {"total_tokens": -1}]:
        with pytest.raises(ResponseValidationError, match="total_tokens"):
            calibrate_hosted_delta(tokenizer, ["alpha"], input_type="passage", usage=usage)

    with pytest.raises(ValueError, match="one input"):
        calibrate_hosted_delta(
            tokenizer,
            ["alpha", "beta"],
            input_type="passage",
            usage={"total_tokens": 6},
        )


def test_boundary_text_hits_exact_hosted_predictions_with_token_counts_not_characters():
    tokenizer = FixtureTokenizer()
    at_limit = build_boundary_text(
        tokenizer,
        target_hosted_tokens=HOSTED_INPUT_LIMIT,
        input_type="passage",
        hosted_delta=1,
    )
    over_limit = build_boundary_text(
        tokenizer,
        target_hosted_tokens=HOSTED_INPUT_LIMIT + 1,
        input_type="passage",
        hosted_delta=1,
    )

    assert tokenizer.raw_count(at_limit) == 10237
    assert tokenizer.templated_count(at_limit, input_type="passage") == 10239
    assert tokenizer.templated_count(at_limit, input_type="passage") + 1 == 10240
    assert tokenizer.raw_count(over_limit) == 10238
    assert tokenizer.templated_count(over_limit, input_type="passage") + 1 == 10241
    assert len(at_limit) != tokenizer.raw_count(at_limit)


class LeadingSpaceMergeTokenizer(FixtureTokenizer):
    def templated_count(self, text, *, input_type):
        return max(3, self.raw_count(text) + 2)


def test_boundary_anchors_at_one_unit_when_prefix_space_merges():
    tokenizer = LeadingSpaceMergeTokenizer()

    text = build_boundary_text(
        tokenizer,
        target_hosted_tokens=20,
        input_type="passage",
        hosted_delta=1,
    )

    assert tokenizer.raw_count(text) == 17
    assert tokenizer.templated_count(text, input_type="passage") == 19


class BrokenTokenizer(FixtureTokenizer):
    def templated_count(self, text, *, input_type):
        result = super().templated_count(text, input_type=input_type)
        return result + (1 if text == "token token token token" else 0)


def test_boundary_construction_rejects_unrepeatable_or_impossible_counts():
    with pytest.raises(ValueError, match="repeatable token unit"):
        build_boundary_text(
            BrokenTokenizer(),
            target_hosted_tokens=20,
            input_type="passage",
            hosted_delta=1,
        )

    with pytest.raises(ValueError, match="exact boundary"):
        build_boundary_text(
            FixtureTokenizer(),
            target_hosted_tokens=2,
            input_type="passage",
            hosted_delta=1,
        )


REQUIRED_ASSETS = (
    "tokenizer.json",
    "tokenizer_config.json",
    "chat_template.jinja",
    "processor_config.json",
    "config.json",
)


def _write_asset_source(path, revision=PINNED_TOKENIZER_REVISION):
    path.mkdir()
    for name in REQUIRED_ASSETS:
        (path / name).write_bytes(b"{}")
    (path / "source.json").write_text(
        json.dumps({"repo_id": PINNED_TOKENIZER_REPOSITORY, "revision": revision}),
        encoding="utf-8",
    )


class FakeTokenizer:
    def encode(self, text, *, add_special_tokens):
        assert add_special_tokens is False
        return [0] * len(text.split())


class FakeTensor:
    def __init__(self, values):
        self._values = values

    def tolist(self):
        return self._values


class FakeProcessor:
    def __init__(self):
        self.tokenizer = FakeTokenizer()
        self.calls = []

    def apply_chat_template(self, conversation, **kwargs):
        self.calls.append((conversation, kwargs))
        text = conversation[1]["content"][0]["text"]
        return UserDict({"input_ids": FakeTensor([[0] * max(3, len(text.split()) + 2)])})


def test_pinned_loader_is_local_only_and_uses_documented_text_template(tmp_path, monkeypatch):
    assets = tmp_path / "assets"
    _write_asset_source(assets)
    processor = FakeProcessor()
    captured = {}

    class FakeAutoProcessor:
        @staticmethod
        def from_pretrained(path, **kwargs):
            captured["path"] = path
            captured.update(kwargs)
            return processor

    monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace(AutoProcessor=FakeAutoProcessor))
    tokenizer = load_pinned_embed_tokenizer(assets)

    assert isinstance(tokenizer, HuggingFaceEmbedTokenizer)
    assert captured == {
        "path": str(assets),
        "revision": PINNED_TOKENIZER_REVISION,
        "local_files_only": True,
        "trust_remote_code": False,
    }
    assert tokenizer.raw_count("alpha beta") == 2
    assert tokenizer.templated_count("alpha beta", input_type="passage") == 4
    conversation, kwargs = processor.calls[-1]
    assert conversation == [
        {"role": "system", "content": "passage:"},
        {"role": "user", "content": [{"type": "text", "text": "alpha beta"}]},
    ]
    assert kwargs == {
        "tokenize": True,
        "return_dict": True,
        "return_tensors": None,
        "add_special_tokens": False,
    }
    assert tokenizer.repeat_unit() == "document"


def test_pinned_loader_rejects_wrong_revision_before_transformers_import(tmp_path):
    assets = tmp_path / "assets"
    _write_asset_source(assets, revision="unpinned")

    with pytest.raises(ValueError, match="revision"):
        load_pinned_embed_tokenizer(assets)
