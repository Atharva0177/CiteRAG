"""P0-T08 offline tests: frozen config loads, matches measured constants, docs/proof exist."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from apps.api.model_config import ModelConfigError, load_models, load_retrieval
from apps.api.nim_gateway.capabilities import (
    HOSTED_INPUT_CHAR_LIMIT,
    NATIVE_EMBED_DIMENSION,
    PINNED_TOKENIZER_REPOSITORY,
    PINNED_TOKENIZER_REVISION,
)

ROOT = Path(__file__).resolve().parents[1]


def test_models_yaml_loads_and_matches_measured_constants() -> None:
    models = load_models(ROOT / "config/models.yaml")
    assert models.vector_store == "qdrant"
    assert models.vector_dimension == NATIVE_EMBED_DIMENSION == 4096
    assert 0 < models.safe_max_chars < HOSTED_INPUT_CHAR_LIMIT
    raw = models.raw
    assert raw["embed"]["tokenizer"]["revision"] == PINNED_TOKENIZER_REVISION
    assert raw["embed"]["tokenizer"]["repository"] == PINNED_TOKENIZER_REPOSITORY
    assert raw["privacy"]["confidential_hosted_indexing"] == "blocked"
    assert set(raw["roles"]) == {"rewrite", "answer", "verify"}
    assert raw["roles"]["answer"]["fallback"]["model"] == "llama-3.3-nemotron-super-49b-v1.5"
    assert raw["roles"]["verify"]["fallback"]["model"] == "nvidia/nemotron-3.5-lightning-30b-a3b"


def test_retrieval_yaml_loads_and_keeps_30_to_8_semantics() -> None:
    retrieval = load_retrieval(ROOT / "config/retrieval.yaml")
    assert retrieval.candidates_top_k == 30
    assert retrieval.rerank_output_top_k == 8
    assert retrieval.embed_batch_size == 32
    assert 0 < retrieval.safe_max_chars_per_input < HOSTED_INPUT_CHAR_LIMIT


def test_config_rejects_tampering(tmp_path) -> None:
    raw = yaml.safe_load((ROOT / "config/models.yaml").read_text(encoding="utf-8"))

    def mutate(fn) -> Path:
        copy = yaml.safe_load(yaml.safe_dump(raw))
        fn(copy)
        path = tmp_path / "models.yaml"
        path.write_text(yaml.safe_dump(copy), encoding="utf-8")
        return path

    with pytest.raises(ModelConfigError, match="vector_dimension"):
        load_models(mutate(lambda c: c["vector_store"].__setitem__("vector_dimension", 1024)))
    with pytest.raises(ModelConfigError, match="safe_max_chars"):
        load_models(mutate(lambda c: c["embed"]["measured"].__setitem__("safe_max_chars", 999999)))
    with pytest.raises(ModelConfigError, match="confidential_hosted_indexing"):
        load_models(mutate(lambda c: c["privacy"].__setitem__("confidential_hosted_indexing", "allowed")))
    with pytest.raises(ModelConfigError, match="unknown keys"):
        load_models(mutate(lambda c: c.__setitem__("surprise", 1)))


def test_retrieval_rejects_over_capacity_top_k(tmp_path) -> None:
    raw = yaml.safe_load((ROOT / "config/retrieval.yaml").read_text(encoding="utf-8"))
    raw["retrieval"]["candidates_top_k"] = 64
    path = tmp_path / "retrieval.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ModelConfigError, match="capacity"):
        load_retrieval(path)


def test_docs_and_proof_exist() -> None:
    for rel in (
        "docs/configuration.md",
        "proof/P0/smoke_report.md",
        "proof/P0/model_limits.md",
        "proof/P0/provider_terms.md",
        "proof/P0/privacy_checklist.md",
        "proof/P0/t06_burst/burst_report.md",
        "proof/P0/t05_run4/model_limits.md",
    ):
        assert (ROOT / rel).read_text(encoding="utf-8"), rel
