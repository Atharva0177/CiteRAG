# P0-T05 Tokenizer Implementation Plan Fragment

> **For agentic workers:** This fragment becomes Tasks 6–7 of the final plan. Execute the approved final plan inline with `superpowers:executing-plans`; do not execute this fragment before final-plan approval. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Calibrate local templated token counts against hosted usage and construct exact 10,240/10,241-token inputs using a pinned, local-only Nemotron tokenizer.

**Architecture:** Keep tokenizer dependencies lazy and routine tests dependent only on local doubles. Use the documented system-prefix/user-text chat template with special tokens disabled, derive a constant per-input hosted delta, and require exact raw/templated assertions before boundary requests. Download only public tokenizer/processor JSON/Jinja assets into new ignored storage; never download model weights or execute repository code.

**Tech Stack:** Conda `cv`, Python standard library, pytest, pinned `transformers 5.22.1`, `tokenizers 0.23.3`, `huggingface_hub 2.3.0`, Hugging Face `AutoProcessor` with remote code disabled.

## Global Constraints

- Execute only after Tasks 1–5 and final-plan approval; work inline in Conda `cv`.
- Pinned repository: `nvidia/Nemotron-3.5-Embed-8B-BF16`; revision: `bb53a521a740a113625b1d24794af5aefd2dfea7`.
- Exact conversation: system content `query:` or `passage:`; user content `[{"type": "text", "text": text}]`.
- Tokenize with `add_special_tokens=False`; no character-length proxy, undocumented tokenizer substitution, or silent remote-code execution.
- Calibration must satisfy `hosted_total = sum(local_templated) + delta * input_count` for every successful embed response.
- Derive delta only from first one-input passage response; later calls require known delta. Missing, nonintegral, or inconsistent counts stop dependent work.
- Boundary construction must verify a repeatable token unit, raw count, locally templated count, and final hosted prediction before transport.
- Downloaded assets are untrusted data: new empty ignored directory, exact file allowlist, local-only reload, no scripts/weights, no execution from asset directory.
- Public asset download is not an NVIDIA hosted model call. It still waits for final-plan approval and uses `token=False` with NVIDIA credentials removed.
- No dependency-lock changes, hosted NIM calls, commits, pushes, PRs, or later-task integration.
- Coverage: SC-20, SC-21, SC-22, and tokenizer stop behavior in SC-38; credential boundaries support SC-39.

---

### Task 6: Add tokenizer protocol, hosted-delta calibration, and exact boundary construction

**Files:**
- Modify: `apps/api/nim_gateway/capabilities.py`
- Create: `tests/test_p0_t05_tokenizer.py`

**Interfaces:**
- Consumes: `HOSTED_INPUT_LIMIT` and existing capability module dependencies.
- Produces:

```python
class EmbedTokenizer(Protocol):
    def raw_count(self, text: str) -> int: ...
    def templated_count(self, text: str, *, input_type: str) -> int: ...
    def repeat_unit(self) -> str: ...
    def metadata(self) -> dict[str, Any]: ...


def calibrate_hosted_delta(
    tokenizer: EmbedTokenizer,
    texts: Sequence[str],
    *,
    input_type: Literal["query", "passage"],
    usage: Mapping[str, Any],
    known_delta: int | None = None,
) -> int: ...


def build_boundary_text(
    tokenizer: EmbedTokenizer,
    *,
    target_hosted_tokens: int,
    input_type: Literal["query", "passage"],
    hosted_delta: int,
) -> str: ...
```

- [ ] **Step 1: Write failing calibration and exact-boundary tests**

Create `tests/test_p0_t05_tokenizer.py` with:

```python
import pytest

from apps.api.nim_gateway.capabilities import (
    HOSTED_INPUT_LIMIT,
    build_boundary_text,
    calibrate_hosted_delta,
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
```

- [ ] **Step 2: Run tokenizer tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_tokenizer.py
```

Expected: collection fails because `build_boundary_text` and `calibrate_hosted_delta` do not exist. No Transformers import or network access occurs.

- [ ] **Step 3: Add protocol and strict count helpers**

Add `Protocol` to the `typing` import, then append:

```python
class EmbedTokenizer(Protocol):
    def raw_count(self, text: str) -> int: ...

    def templated_count(self, text: str, *, input_type: str) -> int: ...

    def repeat_unit(self) -> str: ...

    def metadata(self) -> dict[str, Any]: ...


def _input_type(value: str) -> Literal["query", "passage"]:
    if value not in {"query", "passage"}:
        raise ValueError("input_type must be query or passage")
    return value


def _integer(value: Any, label: str) -> int:
    if type(value) is not int:
        raise ValueError(f"{label} must be an integer")
    return value


def _hosted_total(usage: Mapping[str, Any]) -> int:
    if not isinstance(usage, Mapping):
        raise ResponseValidationError("usage.total_tokens must be a nonnegative integer")
    value = usage.get("total_tokens")
    if type(value) is not int or value < 0:
        raise ResponseValidationError("usage.total_tokens must be a nonnegative integer")
    return value
```

Add `ResponseValidationError` to the existing roles import if it is not already present from Task 5.

- [ ] **Step 4: Implement hosted calibration and boundary verification**

Append:

```python
def calibrate_hosted_delta(
    tokenizer: EmbedTokenizer,
    texts: Sequence[str],
    *,
    input_type: Literal["query", "passage"],
    usage: Mapping[str, Any],
    known_delta: int | None = None,
) -> int:
    input_type = _input_type(input_type)
    texts = _texts(texts, "texts")
    hosted_total = _hosted_total(usage)
    if known_delta is None and len(texts) != 1:
        raise ValueError("Initial hosted-delta calibration requires exactly one input")
    if known_delta is not None:
        _integer(known_delta, "known_delta")

    local_total = sum(tokenizer.templated_count(text, input_type=input_type) for text in texts)
    if known_delta is None:
        delta = hosted_total - local_total
    else:
        delta = known_delta
    expected_total = local_total + delta * len(texts)
    if hosted_total != expected_total:
        raise ResponseValidationError(
            "hosted token usage does not match sum(local_templated) + delta * input_count: "
            f"hosted={hosted_total}, expected={expected_total}, delta={delta}, inputs={len(texts)}"
        )
    return delta


def _joined(unit: str, count: int) -> str:
    return " ".join([unit] * count)


def build_boundary_text(
    tokenizer: EmbedTokenizer,
    *,
    target_hosted_tokens: int,
    input_type: Literal["query", "passage"],
    hosted_delta: int,
) -> str:
    input_type = _input_type(input_type)
    _integer(target_hosted_tokens, "target_hosted_tokens")
    _integer(hosted_delta, "hosted_delta")
    target_local = target_hosted_tokens - hosted_delta
    unit = tokenizer.repeat_unit()
    if not isinstance(unit, str) or not unit or unit != unit.strip():
        raise ValueError("repeat_unit must be one nonempty whitespace-trimmed token unit")

    unit_raw = tokenizer.raw_count(unit)
    empty_templated = tokenizer.templated_count("", input_type=input_type)
    unit_templated = tokenizer.templated_count(unit, input_type=input_type) - empty_templated
    if unit_raw <= 0 or unit_templated <= 0:
        raise ValueError("repeat_unit must have positive raw and templated token counts")

    for count in (1, 2, 4):
        text = _joined(unit, count)
        if tokenizer.raw_count(text) != count * unit_raw:
            raise ValueError("Tokenizer does not provide a repeatable token unit for raw counts")
        expected = empty_templated + count * unit_templated
        if tokenizer.templated_count(text, input_type=input_type) != expected:
            raise ValueError("Tokenizer does not provide a repeatable token unit for templated counts")

    repetitions, remainder = divmod(target_local - empty_templated, unit_templated)
    if repetitions < 1 or remainder:
        raise ValueError("Cannot construct exact boundary from the verified token unit")
    text = _joined(unit, repetitions)
    if tokenizer.raw_count(text) != repetitions * unit_raw:
        raise ValueError("Final raw token count differs from exact boundary prediction")
    if tokenizer.templated_count(text, input_type=input_type) != target_local:
        raise ValueError("Final templated token count differs from exact boundary prediction")
    if target_local + hosted_delta != target_hosted_tokens:
        raise ValueError("Final hosted token prediction differs from exact boundary target")
    return text
```

The error text `repeatable token unit` appears in both repeatability failures, so the broken-double test matches either raw or templated non-additivity. No sender is called by these functions.

- [ ] **Step 5: Run tokenizer tests and contract regressions to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_tokenizer.py tests/test_p0_t05_capabilities.py
conda run -n cv python -m ruff check apps/api/nim_gateway/capabilities.py tests/test_p0_t05_tokenizer.py
```

Expected: all tests pass with zero failures; Ruff reports no errors. Routine test collection does not import Transformers or Hugging Face Hub.

- [ ] **Step 6: Check lazy-import and line-scope boundaries**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_nim_roles.py tests/test_nim_transport.py tests/test_nim_fixtures.py
git diff --check
git diff -- apps/api/nim_gateway/capabilities.py tests/test_p0_t05_tokenizer.py
```

Expected: existing tests pass; diff contains only tokenizer protocol/calibration/boundary code and doubles. No imports of `transformers`, `tokenizers`, or `huggingface_hub` appear at module top level.

---

### Task 7: Add pinned local-only Hugging Face adapter and run real tokenizer preflight

**Files:**
- Modify: `apps/api/nim_gateway/capabilities.py`
- Modify: `tests/test_p0_t05_tokenizer.py`
- Create at execution, ignored: `storage/p0-t05-tokenizer/`
- Create at execution, ignored: `storage/p0-t05-tokenizer-preflight.json`
- Consume later: `proof/P0/tokenizer_preflight.json` written by Step 9 evidence writer

**Interfaces:**
- Consumes: `EmbedTokenizer`, pinned revision, exact public model-card conversation.
- Produces:

```python
class HuggingFaceEmbedTokenizer:
    def raw_count(self, text: str) -> int: ...
    def templated_count(self, text: str, *, input_type: str) -> int: ...
    def repeat_unit(self) -> str: ...
    def metadata(self) -> dict[str, Any]: ...


def load_pinned_embed_tokenizer(asset_dir: Path) -> EmbedTokenizer: ...
```

`metadata()` returns repository/revision, local-only/remote-code flags, exact asset SHA-256 values, dependency versions, selected repeat unit, and passage/query template-overhead observations.

- [ ] **Step 1: Add failing lazy-loader and exact-template tests with a fake processor**

Add these imports at the top of `tests/test_p0_t05_tokenizer.py`, preserving Ruff/isort order:

```python
import json
import sys
from collections import UserDict
from types import SimpleNamespace

from apps.api.nim_gateway.capabilities import (
    PINNED_TOKENIZER_REPOSITORY,
    PINNED_TOKENIZER_REVISION,
    HuggingFaceEmbedTokenizer,
    load_pinned_embed_tokenizer,
)
```

Append:

```python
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


class FakeProcessor:
    def __init__(self):
        self.tokenizer = FakeTokenizer()
        self.calls = []

    def apply_chat_template(self, conversation, **kwargs):
        self.calls.append((conversation, kwargs))
        text = conversation[1]["content"][0]["text"]
        return UserDict({"input_ids": [0] * (len(text.split()) + 2)})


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


def test_pinned_loader_rejects_wrong_revision_before_transformers_import(tmp_path):
    assets = tmp_path / "assets"
    _write_asset_source(assets, revision="unpinned")

    with pytest.raises(ValueError, match="revision"):
        load_pinned_embed_tokenizer(assets)
```

- [ ] **Step 2: Run loader tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_tokenizer.py
```

Expected: collection fails because `PINNED_TOKENIZER_REPOSITORY`, `HuggingFaceEmbedTokenizer`, and `load_pinned_embed_tokenizer` do not exist. Existing calibration tests remain unchanged.

- [ ] **Step 3: Implement local asset validation, adapter, metadata, and repeat-unit selection**

Add these imports to `capabilities.py`, preserving isort order:

```python
import hashlib
import json
from importlib.metadata import version
from pathlib import Path
```

Append constants and implementation:

```python
PINNED_TOKENIZER_REPOSITORY = "nvidia/Nemotron-3.5-Embed-8B-BF16"
TOKENIZER_ASSET_NAMES = (
    "tokenizer.json",
    "tokenizer_config.json",
    "chat_template.jinja",
    "processor_config.json",
    "config.json",
    "source.json",
)


def _asset_hashes(asset_dir: Path) -> dict[str, str]:
    if not asset_dir.is_dir() or asset_dir.is_symlink():
        raise ValueError("Tokenizer asset directory must be a real local directory")
    source_path = asset_dir / "source.json"
    if not source_path.is_file() or source_path.is_symlink():
        raise ValueError("Tokenizer source.json must be a local regular file")
    source = json.loads(source_path.read_text(encoding="utf-8"))
    if source != {"repo_id": PINNED_TOKENIZER_REPOSITORY, "revision": PINNED_TOKENIZER_REVISION}:
        raise ValueError("Tokenizer source repository or revision differs from the pinned contract")

    hashes = {}
    for name in TOKENIZER_ASSET_NAMES:
        path = asset_dir / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Missing or non-regular tokenizer asset: {name}")
        hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def _id_count(ids: Any, label: str) -> int:
    if not isinstance(ids, list) or not all(type(item) is int for item in ids):
        raise ValueError(f"{label} must return one flat input_ids list")
    return len(ids)


class HuggingFaceEmbedTokenizer:
    def __init__(self, processor: Any, asset_hashes: dict[str, str]) -> None:
        self._processor = processor
        self._asset_hashes = dict(asset_hashes)
        self._repeat_unit: str | None = None

    def raw_count(self, text: str) -> int:
        if not isinstance(text, str):
            raise ValueError("Tokenizer input must be a string")
        ids = self._processor.tokenizer.encode(text, add_special_tokens=False)
        return _id_count(ids, "Raw tokenizer")

    def templated_count(self, text: str, *, input_type: str) -> int:
        input_type = _input_type(input_type)
        if not isinstance(text, str):
            raise ValueError("Tokenizer input must be a string")
        conversation = [
            {"role": "system", "content": f"{input_type}:"},
            {"role": "user", "content": [{"type": "text", "text": text}]},
        ]
        encoded = self._processor.apply_chat_template(
            conversation,
            tokenize=True,
            return_dict=True,
            return_tensors=None,
            add_special_tokens=False,
        )
        if not isinstance(encoded, Mapping):
            raise ValueError("Templated tokenizer must return a mapping")
        return _id_count(encoded.get("input_ids"), "Templated tokenizer")

    def repeat_unit(self) -> str:
        if self._repeat_unit is not None:
            return self._repeat_unit
        for unit in ("document", "token", "passage", "a"):
            try:
                unit_raw = self.raw_count(unit)
                if unit_raw <= 0:
                    continue
                for input_type in ("query", "passage"):
                    empty = self.templated_count("", input_type=input_type)
                    unit_templated = self.templated_count(unit, input_type=input_type) - empty
                    if unit_templated <= 0:
                        raise ValueError("Non-positive templated unit")
                    for count in (1, 2, 4):
                        text = _joined(unit, count)
                        if self.raw_count(text) != count * unit_raw:
                            raise ValueError("Non-additive raw unit")
                        expected = empty + count * unit_templated
                        if self.templated_count(text, input_type=input_type) != expected:
                            raise ValueError("Non-additive templated unit")
                self._repeat_unit = unit
                return unit
            except ValueError:
                continue
        raise ValueError("No verified repeatable token unit is available")

    def metadata(self) -> dict[str, Any]:
        unit = self.repeat_unit()
        return {
            "repo_id": PINNED_TOKENIZER_REPOSITORY,
            "revision": PINNED_TOKENIZER_REVISION,
            "local_files_only": True,
            "trust_remote_code": False,
            "add_special_tokens": False,
            "conversation": {
                "system_content": "query: or passage:",
                "user_content": [{"type": "text", "text": "input text"}],
            },
            "asset_sha256": dict(self._asset_hashes),
            "dependencies": {
                name: version(name) for name in ("transformers", "tokenizers", "huggingface_hub")
            },
            "repeat_unit": unit,
            "repeat_unit_raw_count": self.raw_count(unit),
            "template_counts": {
                input_type: {
                    "empty": self.templated_count("", input_type=input_type),
                    "one_unit": self.templated_count(unit, input_type=input_type),
                }
                for input_type in ("query", "passage")
            },
        }


def load_pinned_embed_tokenizer(asset_dir: Path) -> EmbedTokenizer:
    asset_dir = Path(asset_dir)
    hashes = _asset_hashes(asset_dir)
    from transformers import AutoProcessor

    processor = AutoProcessor.from_pretrained(
        str(asset_dir),
        revision=PINNED_TOKENIZER_REVISION,
        local_files_only=True,
        trust_remote_code=False,
    )
    return HuggingFaceEmbedTokenizer(processor, hashes)
```

The lazy import is intentional. Do not add Transformers or Hub to routine dev dependencies; tests inject `sys.modules` before loader use.

- [ ] **Step 4: Run all offline tokenizer and regression tests to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_tokenizer.py tests/test_p0_t05_capabilities.py
conda run -n cv python -m ruff check apps/api/nim_gateway/capabilities.py tests/test_p0_t05_tokenizer.py
conda run -n cv python -m pytest -q tests/test_nim_roles.py tests/test_nim_transport.py tests/test_nim_gateway.py
```

Expected: all tests pass with zero failures; Ruff reports no errors; fake processor captures exact local-only flags and conversation. Its `UserDict` response is mapping-like but not a concrete `dict`, covering the real `BatchEncoding` adapter boundary. No real tokenizer download has occurred yet.

- [ ] **Step 5: Download only pinned public assets into new ignored storage**

Confirm target does not exist, then run from repository root in Bash:

```bash
test ! -e storage/p0-t05-tokenizer
env -u NVIDIA_API_KEY -u CITERAG_LIVE_CALL_REASON \
  CITERAG_ALLOW_LIVE_NIM=false HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 \
  conda run -n cv python -I -c 'from pathlib import Path; import json; from huggingface_hub import snapshot_download; root=Path("storage/p0-t05-tokenizer"); root.mkdir(parents=True, exist_ok=False); snapshot_download(repo_id="nvidia/Nemotron-3.5-Embed-8B-BF16", revision="bb53a521a740a113625b1d24794af5aefd2dfea7", allow_patterns=["tokenizer.json","tokenizer_config.json","chat_template.jinja","processor_config.json","config.json"], local_dir=root, token=False); (root/"source.json").write_text(json.dumps({"repo_id":"nvidia/Nemotron-3.5-Embed-8B-BF16","revision":"bb53a521a740a113625b1d24794af5aefd2dfea7"}),encoding="utf-8")'
```

Expected: command exits 0 after downloading only the five allowlisted public assets and writing `source.json`. If directory exists or download is partial, stop for inspection; do not delete/retry automatically or broaden patterns. No `NVIDIA_API_KEY`, Hugging Face token, model weights, `.py`, or remote repository code is used.

- [ ] **Step 6: Run isolated local-only real-tokenizer preflight**

Run from `E:\RAG` in Bash:

```bash
env -u NVIDIA_API_KEY -u CITERAG_LIVE_CALL_REASON \
  CITERAG_ALLOW_LIVE_NIM=false HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
  conda run -n cv python -I -c 'import sys; sys.path.insert(0,"E:/RAG"); from pathlib import Path; import hashlib,json; from apps.api.nim_gateway.capabilities import HOSTED_INPUT_LIMIT,build_boundary_text,load_pinned_embed_tokenizer; tokenizer=load_pinned_embed_tokenizer(Path("storage/p0-t05-tokenizer")); metadata=tokenizer.metadata(); boundaries=[]; texts=[build_boundary_text(tokenizer,target_hosted_tokens=target,input_type="passage",hosted_delta=0) for target in (HOSTED_INPUT_LIMIT,HOSTED_INPUT_LIMIT+1)]; boundaries=[{"target_local":target,"raw_count":tokenizer.raw_count(text),"templated_count":tokenizer.templated_count(text,input_type="passage"),"sha256":hashlib.sha256(text.encode("utf-8")).hexdigest()} for target,text in zip((HOSTED_INPUT_LIMIT,HOSTED_INPUT_LIMIT+1),texts)]; metadata["boundary_preflight_hosted_delta_zero"]=boundaries; Path("storage/p0-t05-tokenizer-preflight.json").write_text(json.dumps(metadata,ensure_ascii=False,allow_nan=False,indent=2,sort_keys=True)+"\n",encoding="utf-8"); print(json.dumps({"revision":metadata["revision"],"dependencies":metadata["dependencies"],"repeat_unit":metadata["repeat_unit"],"boundaries":boundaries},indent=2))'
```

Expected: revision matches the pinned hash; dependency versions are `transformers 5.22.1`, `tokenizers 0.23.3`, `huggingface_hub 2.3.0`; one verified repeat unit is reported; boundary records show raw/templated integer counts, templated counts exactly 10,240 and 10,241, and distinct SHA-256 values. This preflight uses `hosted_delta=0` only to validate local construction. Live boundary calls rebuild after measured first-response delta and must not reuse these hashes as live request proof.

If template loading, local-only asset resolution, version identity, repeat-unit verification, or exact counts fail, stop without selecting another tokenizer or character proxy.

- [ ] **Step 7: Verify preflight bytes, ignored scope, and offline regressions**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_tokenizer.py tests/test_p0_t05_capabilities.py
git check-ignore -v storage/p0-t05-tokenizer storage/p0-t05-tokenizer-preflight.json
git status --short
git diff --check
```

Expected: tests pass; both preflight paths are ignored; no `storage/` file appears in Git status. Step 9 must sanitize and copy the reviewed metadata to `proof/P0/tokenizer_preflight.json` with exact-byte hashing. No live NIM call, commit, or push is authorized by completion of this preflight.

## Fragment verification checklist

- Exact pinned assets, isolated untrusted-data handling, local-only loading, remote-code prohibition, hashes, and runtime versions satisfy SC-20.
- Raw/local-templated/hosted observations and constant per-input delta enforce the SC-21 equation before dependent calls.
- Verified repeat units and final raw/templated assertions satisfy SC-22 without character-length guesses.
- Count, revision, template, and repeatability failures stop instead of selecting undocumented substitutes, supporting SC-38.
- Public download removes NVIDIA credentials and uses no HF token; no model hosted call or credential persistence occurs.
- No multilingual metrics, fixture replay, executor, CLI, evidence report, production chunking, commit, push, or downstream task is introduced here.
