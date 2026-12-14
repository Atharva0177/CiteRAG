# P0-T05 Deterministic Fixture and Replay Implementation Plan Fragment

> **For agentic workers:** This fragment becomes Tasks 10–11 of the final plan. Execute the approved final plan inline with `superpowers:executing-plans`; do not execute this fragment before final-plan approval. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate and independently verify 31 deterministic synthetic request/response fixtures, then replay them through an exact-match sender with hash and request-drift rejection.

**Architecture:** Use the production request builders, frozen multilingual JSONL, fixture tokenizer, and pure dense ranking to generate fixtures. Keep generator execution explicit; routine tests only read committed bytes. Independently reconstruct every expected request, derive quality rerank candidates from fixture embeddings without gold labels, and use a manifest-verifying sender keyed by canonical model/method/route/body.

**Tech Stack:** Python standard library, existing strict NIM contracts/builders/validators, `packages/eval/p0_multilingual.py`, pytest, Conda `cv`.

## Global Constraints

- Execute only after Tasks 1–9 and final-plan approval; work inline in Conda `cv`.
- Exactly 31 ordered fixtures with stable budget slots 1–31; tiny two-dimensional vectors are synthetic only. Every live call later requires 4096 dimensions.
- Slots 1–7 and 9–31 have successful responses. Slot 8 is one synthetic HTTP 413 anticipated token-limit rejection; this still permits complete offline procedure replay.
- Embed response arrays deliberately reverse original indices. Consumers must restore input order by `index`, never response position.
- Quality rerank requests are computed from all 18 mixed-corpus embeddings and top-six selection before reading gold labels. No gold injection or result-driven request editing.
- Fixture generator never runs during routine tests, imports no live settings, sends no requests, and uses no random values, timestamps, credentials, or host-specific paths.
- JSON/JSONL bytes are UTF-8 LF with final LF. Manifest contains exact response, corpus, and query SHA-256 values. Any drift fails before replay.
- Offline replay uses no sleep, retries, fallback, network, tokenizer download, or live proof path. Fixture outcomes never become hosted quality evidence.
- No live NIM calls, commits, pushes, PRs, report generation, production retrieval changes, or later-task integration.
- Coverage: SC-16, SC-17, SC-18, SC-23, SC-24 through SC-29 synthetic contracts, SC-32 replay ordering, SC-38 error-fixture basis, and SC-40 offline evidence boundaries.

---

### Task 10: Generate 31 stable fixtures and independently verify their requests and responses

**Files:**
- Modify: `apps/api/nim_gateway/capabilities.py`
- Create: `tests/fixtures/nim/embed_rerank/generate_fixtures.py`
- Create: `tests/fixtures/nim/embed_rerank/manifest.json`
- Create: `tests/fixtures/nim/embed_rerank/responses/*.json` (exactly 31)
- Create: `tests/test_p0_t05_fixtures.py`
- Modify: `.gitattributes`

**Interfaces:**
- Produces `PROBE_IDS: tuple[str, ...]` in `capabilities.py` for generator/executor use; independent verifier later defines its own copy.
- Produces offline tokenizer:

```python
class FixtureEmbedTokenizer:
    def raw_count(self, text: str) -> int: ...
    def templated_count(self, text: str, *, input_type: str) -> int: ...
    def repeat_unit(self) -> str: ...
    def metadata(self) -> dict[str, Any]: ...
```

- Fixture schema is exactly `schema_version`, `synthetic`, `probe_id`, `budget_slot`, `request`, `response`.
- Request is exactly `model`, `method`, `url`, `body`; response is exactly `status_code`, `headers`, `body`.

Stable IDs, in budget order:

```text
embed-batch-01, embed-batch-02, embed-batch-04, embed-batch-08, embed-batch-16, embed-batch-32,
embed-token-10240-none, embed-token-10241-none, embed-token-10241-end,
rerank-capacity-30, rerank-capacity-31,
quality-passages-01, quality-passages-02, quality-passages-03, quality-passages-04, quality-passages-05,
quality-queries-01, quality-queries-02, quality-queries-03,
quality-rerank-en-q01, quality-rerank-en-q02, quality-rerank-en-q03, quality-rerank-en-q04,
quality-rerank-hi-q01, quality-rerank-hi-q02, quality-rerank-hi-q03, quality-rerank-hi-q04,
quality-rerank-mr-q01, quality-rerank-mr-q02, quality-rerank-mr-q03, quality-rerank-mr-q04
```

- [ ] **Step 1: Write failing independent manifest, request, and response tests**

Create `tests/test_p0_t05_fixtures.py` with the following independent replay contract. It never imports or executes the generator.

```python
import hashlib
import json
from pathlib import Path

from apps.api.nim_gateway.capabilities import (
    PROBE_IDS,
    FixtureEmbedTokenizer,
    build_boundary_text,
    build_embed_batch_request,
    build_rerank_candidates_request,
    calibrate_hosted_delta,
    measure_embed_response,
)
from apps.api.nim_gateway.contracts import EXPECTED_MODELS, load_contracts
from apps.api.nim_gateway.roles import RequestSpec, validate_rerank_response
from packages.eval.p0_multilingual import (
    load_corpus,
    load_queries,
    rank_passages,
    select_dense_candidates,
)

FIXTURES = Path(__file__).parent / "fixtures" / "nim" / "embed_rerank"
EXPECTED_IDS = (
    "embed-batch-01", "embed-batch-02", "embed-batch-04", "embed-batch-08", "embed-batch-16", "embed-batch-32",
    "embed-token-10240-none", "embed-token-10241-none", "embed-token-10241-end",
    "rerank-capacity-30", "rerank-capacity-31",
    "quality-passages-01", "quality-passages-02", "quality-passages-03", "quality-passages-04",
    "quality-passages-05", "quality-queries-01", "quality-queries-02", "quality-queries-03",
    "quality-rerank-en-q01", "quality-rerank-en-q02", "quality-rerank-en-q03", "quality-rerank-en-q04",
    "quality-rerank-hi-q01", "quality-rerank-hi-q02", "quality-rerank-hi-q03", "quality-rerank-hi-q04",
    "quality-rerank-mr-q01", "quality-rerank-mr-q02", "quality-rerank-mr-q03", "quality-rerank-mr-q04",
)


def _load_fixtures():
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    fixtures = {
        probe_id: json.loads((FIXTURES / entry["file"]).read_text(encoding="utf-8"))
        for probe_id, entry in manifest["fixtures"].items()
    }
    return manifest, fixtures


def _request(raw):
    body = raw["request"]["body"]
    role = "embed" if raw["request"]["model"] == EXPECTED_MODELS["embed"] else "rerank"
    return RequestSpec(role, raw["request"]["model"], raw["request"]["method"], raw["request"]["url"], body)


def _expected_requests(fixtures):
    contracts = load_contracts()
    tokenizer = FixtureEmbedTokenizer()
    expected = {}
    texts = [f"contract passage {index:02d} unique" for index in range(63)]
    offset = 0
    for size in (1, 2, 4, 8, 16, 32):
        batch = texts[offset : offset + size]
        offset += size
        expected[f"embed-batch-{size:02d}"] = build_embed_batch_request(
            contracts.for_role("embed"), batch, input_type="passage", truncate="NONE"
        )
    for target, suffix in ((10240, "10240-none"), (10241, "10241-none"), (10241, "10241-end")):
        text = build_boundary_text(
            tokenizer, target_hosted_tokens=target, input_type="passage", hosted_delta=1
        )
        expected[f"embed-token-{suffix}"] = build_embed_batch_request(
            contracts.for_role("embed"),
            [text],
            input_type="passage",
            truncate="END" if suffix.endswith("end") else "NONE",
        )
    for count in (30, 31):
        expected[f"rerank-capacity-{count}"] = build_rerank_candidates_request(
            contracts.for_role("rerank"),
            "contract capacity query",
            [f"capacity candidate {index:02d} unique text" for index in range(count)],
            truncate="NONE",
        )

    corpus = load_corpus(FIXTURES / "corpus.jsonl")
    queries = load_queries(FIXTURES / "queries.jsonl")
    passage_vectors = {}
    offset = 0
    for number, size in enumerate((4, 4, 4, 4, 2), 1):
        batch = corpus[offset : offset + size]
        offset += size
        probe_id = f"quality-passages-{number:02d}"
        expected[probe_id] = build_embed_batch_request(
            contracts.for_role("embed"),
            [item.text for item in batch],
            input_type="passage",
            truncate="NONE",
        )
        for entry in fixtures[probe_id]["response"]["body"]["data"]:
            passage_vectors[batch[entry["index"]].passage_id] = entry["embedding"]

    query_vectors = {}
    for number in range(1, 4):
        batch = queries[(number - 1) * 4 : number * 4]
        probe_id = f"quality-queries-{number:02d}"
        expected[probe_id] = build_embed_batch_request(
            contracts.for_role("embed"),
            [item.text for item in batch],
            input_type="query",
            truncate="NONE",
        )
        for entry in fixtures[probe_id]["response"]["body"]["data"]:
            query_vectors[batch[entry["index"]].query_id] = entry["embedding"]

    for query in queries:
        ranking = rank_passages(query_vectors[query.query_id], corpus, passage_vectors)
        candidates = select_dense_candidates(ranking)
        passages = {item.passage_id: item for item in corpus}
        expected[f"quality-rerank-{query.query_id}"] = build_rerank_candidates_request(
            contracts.for_role("rerank"),
            query.text,
            [passages[item.passage_id].text for item in candidates],
            truncate="NONE",
        )
    assert tuple(expected) == EXPECTED_IDS
    return expected


def test_manifest_hashes_counts_and_schemas_are_exact():
    manifest, fixtures = _load_fixtures()
    assert PROBE_IDS == EXPECTED_IDS
    assert manifest["schema_version"] == 1
    assert manifest["synthetic"] is True
    assert manifest["counts"] == {"calls": 31, "passages": 18, "queries": 12}
    assert tuple(manifest["probe_ids"]) == EXPECTED_IDS
    assert tuple(manifest["fixtures"]) == EXPECTED_IDS
    assert manifest["corpus_sha256"] == hashlib.sha256((FIXTURES / "corpus.jsonl").read_bytes()).hexdigest()
    assert manifest["queries_sha256"] == hashlib.sha256((FIXTURES / "queries.jsonl").read_bytes()).hexdigest()
    assert manifest["tokenizer"] == {
        "kind": "fixture_whitespace", "template_overhead": 2, "hosted_delta": 1, "repeat_unit": "token"
    }
    assert {path.name for path in (FIXTURES / "responses").glob("*.json")} == {
        f"{probe_id}.json" for probe_id in EXPECTED_IDS
    }

    for slot, probe_id in enumerate(EXPECTED_IDS, 1):
        entry = manifest["fixtures"][probe_id]
        assert entry["file"] == f"responses/{probe_id}.json"
        raw = (FIXTURES / entry["file"]).read_bytes()
        assert entry["sha256"] == hashlib.sha256(raw).hexdigest()
        assert b"\r" not in raw and raw.endswith(b"\n")
        fixture = fixtures[probe_id]
        assert set(fixture) == {"schema_version", "synthetic", "probe_id", "budget_slot", "request", "response"}
        assert fixture["schema_version"] == 1 and fixture["synthetic"] is True
        assert fixture["probe_id"] == probe_id and fixture["budget_slot"] == slot
        assert set(fixture["request"]) == {"model", "method", "url", "body"}
        assert set(fixture["response"]) == {"status_code", "headers", "body"}


def test_every_fixture_request_matches_independently_rebuilt_gold_free_contract():
    _, fixtures = _load_fixtures()
    expected = _expected_requests(fixtures)

    for probe_id in EXPECTED_IDS:
        actual = _request(fixtures[probe_id])
        assert actual == expected[probe_id], probe_id


def test_embed_usage_indices_dimensions_and_token_rejection_are_deterministic():
    _, fixtures = _load_fixtures()
    tokenizer = FixtureEmbedTokenizer()
    for probe_id in EXPECTED_IDS:
        if not probe_id.startswith("embed-"):
            continue
        fixture = fixtures[probe_id]
        request = _request(fixture)
        response = fixture["response"]
        if probe_id == "embed-token-10241-none":
            assert response["status_code"] == 413
            assert response["body"] == {
                "error": {"message": "Synthetic anticipated token-limit rejection", "type": "invalid_request_error"}
            }
            continue
        assert response["status_code"] == 200
        count = len(request.body["input"])
        measurement = measure_embed_response(response["body"], expected_count=count, expected_dimension=None)
        assert measurement.dimensions == 2
        assert measurement.in_input_order is (count == 1)
        input_type = request.body["input_type"]
        if probe_id == "embed-token-10241-end":
            assert tokenizer.templated_count(request.body["input"][0], input_type=input_type) + 1 == 10241
            assert response["body"]["usage"]["total_tokens"] == 10240
        else:
            calibrate_hosted_delta(
                tokenizer,
                request.body["input"],
                input_type=input_type,
                usage=response["body"]["usage"],
                known_delta=None if probe_id == "embed-batch-01" else 1,
            )


def test_rerank_capacity_and_quality_rankings_are_complete_and_ordered():
    _, fixtures = _load_fixtures()
    for probe_id in EXPECTED_IDS:
        if not probe_id.startswith(("rerank-", "quality-rerank-")):
            continue
        request = _request(fixtures[probe_id])
        count = len(request.body["passages"])
        response = fixtures[probe_id]["response"]
        assert response["status_code"] == 200
        validated = validate_rerank_response(response["body"], expected_count=count)
        assert len(validated.data["rankings"]) == count
        assert {entry["index"] for entry in validated.data["rankings"]} == set(range(count))
```

- [ ] **Step 2: Run fixture tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_fixtures.py
```

Expected: collection fails because `PROBE_IDS` and `FixtureEmbedTokenizer` do not exist. No fixture generation or network occurs during test collection.

- [ ] **Step 3: Add stable IDs and the offline tokenizer implementation**

Append to `apps/api/nim_gateway/capabilities.py`:

```python
PROBE_IDS = (
    "embed-batch-01", "embed-batch-02", "embed-batch-04", "embed-batch-08", "embed-batch-16", "embed-batch-32",
    "embed-token-10240-none", "embed-token-10241-none", "embed-token-10241-end",
    "rerank-capacity-30", "rerank-capacity-31",
    "quality-passages-01", "quality-passages-02", "quality-passages-03", "quality-passages-04",
    "quality-passages-05", "quality-queries-01", "quality-queries-02", "quality-queries-03",
    "quality-rerank-en-q01", "quality-rerank-en-q02", "quality-rerank-en-q03", "quality-rerank-en-q04",
    "quality-rerank-hi-q01", "quality-rerank-hi-q02", "quality-rerank-hi-q03", "quality-rerank-hi-q04",
    "quality-rerank-mr-q01", "quality-rerank-mr-q02", "quality-rerank-mr-q03", "quality-rerank-mr-q04",
)


class FixtureEmbedTokenizer:
    def raw_count(self, text: str) -> int:
        if not isinstance(text, str):
            raise ValueError("Tokenizer input must be a string")
        return len(text.split())

    def templated_count(self, text: str, *, input_type: str) -> int:
        _input_type(input_type)
        return self.raw_count(text) + 2

    def repeat_unit(self) -> str:
        return "token"

    def metadata(self) -> dict[str, Any]:
        return {"kind": "fixture_whitespace", "template_overhead": 2, "repeat_unit": "token"}
```

Run the RED command again. Expected: manifest/file assertions now fail because `manifest.json` and response files are absent, proving the generator is still required.

- [ ] **Step 4: Implement deterministic generator**

Create `tests/fixtures/nim/embed_rerank/generate_fixtures.py`:

```python
import hashlib
import json
from pathlib import Path

from apps.api.nim_gateway.capabilities import (
    PROBE_IDS,
    FixtureEmbedTokenizer,
    build_boundary_text,
    build_embed_batch_request,
    build_rerank_candidates_request,
)
from apps.api.nim_gateway.contracts import load_contracts
from apps.api.nim_gateway.roles import RequestSpec
from packages.eval.p0_multilingual import (
    load_corpus,
    load_queries,
    rank_passages,
    select_dense_candidates,
    validate_dataset,
)

ROOT = Path(__file__).resolve().parents[4]
FIXTURES = ROOT / "tests" / "fixtures" / "nim" / "embed_rerank"
UNIT_VECTORS = (
    (1.0, 0.0), (0.94, 0.342), (0.766, 0.643), (0.5, 0.866), (0.174, 0.985), (-0.174, 0.985),
    (-0.5, 0.866), (-0.766, 0.643), (-0.94, 0.342), (-1.0, 0.0), (-0.94, -0.342), (-0.766, -0.643),
    (-0.5, -0.866), (-0.174, -0.985), (0.174, -0.985), (0.5, -0.866), (0.766, -0.643), (0.94, -0.342),
)


def _write_json(path, value):
    payload = json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload.encode("utf-8"))


def _request_dict(request: RequestSpec):
    return {"model": request.model, "method": request.method, "url": request.url, "body": request.body}


def _usage(tokenizer, texts, input_type, total=None):
    if total is None:
        total = sum(tokenizer.templated_count(text, input_type=input_type) + 1 for text in texts)
    return {"prompt_tokens": total, "total_tokens": total}


def _embed_body(model, vectors, usage):
    return {
        "model": model,
        "data": [
            {"object": "embedding", "index": index, "embedding": list(vectors[index])}
            for index in reversed(range(len(vectors)))
        ],
        "usage": usage,
    }


def _rerank_body(model, count, order=None):
    order = list(reversed(range(count))) if order is None else list(order)
    logits = (4.5, 3.5, 2.5, 1.5, 0.5, -0.5) if len(order) == 6 else None
    rankings = []
    for position, index in enumerate(order):
        logit = logits[position] if logits is not None else float(count - position)
        rankings.append({"index": index, "logit": logit})
    return {"model": model, "rankings": rankings}


def main():
    assert len(PROBE_IDS) == 31 and len(set(PROBE_IDS)) == 31
    contracts = load_contracts()
    embed_contract = contracts.for_role("embed")
    rerank_contract = contracts.for_role("rerank")
    tokenizer = FixtureEmbedTokenizer()
    corpus = load_corpus(FIXTURES / "corpus.jsonl")
    queries = load_queries(FIXTURES / "queries.jsonl")
    validate_dataset(corpus, queries)
    fixtures = {}

    def add(probe_id, request, body, status=200):
        assert probe_id not in fixtures
        fixtures[probe_id] = {
            "schema_version": 1,
            "synthetic": True,
            "probe_id": probe_id,
            "budget_slot": len(fixtures) + 1,
            "request": _request_dict(request),
            "response": {
                "status_code": status,
                "headers": {"content-type": "application/json", "x-request-id": f"fixture-{probe_id}"},
                "body": body,
            },
        }

    texts = [f"contract passage {index:02d} unique" for index in range(63)]
    offset = 0
    for size in (1, 2, 4, 8, 16, 32):
        batch = texts[offset : offset + size]
        offset += size
        probe_id = f"embed-batch-{size:02d}"
        request = build_embed_batch_request(embed_contract, batch, input_type="passage", truncate="NONE")
        vectors = [(float(offset - size + index + 1), 1.0) for index in range(size)]
        add(probe_id, request, _embed_body(request.model, vectors, _usage(tokenizer, batch, "passage")))

    boundary_requests = {}
    for target, suffix in ((10240, "10240-none"), (10241, "10241-none"), (10241, "10241-end")):
        text = build_boundary_text(tokenizer, target_hosted_tokens=target, input_type="passage", hosted_delta=1)
        probe_id = f"embed-token-{suffix}"
        request = build_embed_batch_request(
            embed_contract, [text], input_type="passage", truncate="END" if suffix.endswith("end") else "NONE"
        )
        boundary_requests[probe_id] = (request, text)
    request, text = boundary_requests["embed-token-10240-none"]
    add(
        "embed-token-10240-none",
        request,
        _embed_body(request.model, [(0.25, 0.75)], _usage(tokenizer, [text], "passage")),
    )
    request, text = boundary_requests["embed-token-10241-none"]
    error = {"error": {"message": "Synthetic anticipated token-limit rejection", "type": "invalid_request_error"}}
    add("embed-token-10241-none", request, error, status=413)
    request, text = boundary_requests["embed-token-10241-end"]
    add(
        "embed-token-10241-end",
        request,
        _embed_body(request.model, [(0.5, 0.5)], _usage(tokenizer, [text], "passage", total=10240)),
    )

    for count in (30, 31):
        request = build_rerank_candidates_request(
            rerank_contract,
            "contract capacity query",
            [f"capacity candidate {index:02d} unique text" for index in range(count)],
            truncate="NONE",
        )
        add(f"rerank-capacity-{count}", request, _rerank_body(request.model, count))

    passage_vectors = {}
    offset = 0
    for number, size in enumerate((4, 4, 4, 4, 2), 1):
        batch = corpus[offset : offset + size]
        vectors = UNIT_VECTORS[offset : offset + size]
        offset += size
        texts = [item.text for item in batch]
        request = build_embed_batch_request(embed_contract, texts, input_type="passage", truncate="NONE")
        for item, vector in zip(batch, vectors):
            passage_vectors[item.passage_id] = vector
        add(
            f"quality-passages-{number:02d}",
            request,
            _embed_body(request.model, vectors, _usage(tokenizer, texts, "passage")),
        )

    query_vectors = {}
    offsets = {1: 0, 2: 2, 3: 7, 4: 9}
    passages_by_id = {item.passage_id: item for item in corpus}
    passage_positions = {item.passage_id: index for index, item in enumerate(corpus)}
    for number in range(1, 4):
        batch = queries[(number - 1) * 4 : number * 4]
        texts = [item.text for item in batch]
        request = build_embed_batch_request(embed_contract, texts, input_type="query", truncate="NONE")
        vectors = []
        for query in batch:
            local_number = int(query.query_id[-2:])
            position = passage_positions[query.gold_passage_id]
            vector = UNIT_VECTORS[(position + offsets[local_number]) % len(UNIT_VECTORS)]
            query_vectors[query.query_id] = vector
            vectors.append(vector)
        add(
            f"quality-queries-{number:02d}",
            request,
            _embed_body(request.model, vectors, _usage(tokenizer, texts, "query")),
        )

    for query in queries:
        ranking = rank_passages(query_vectors[query.query_id], corpus, passage_vectors)
        candidates = select_dense_candidates(ranking)
        passages = [passages_by_id[item.passage_id].text for item in candidates]
        request = build_rerank_candidates_request(rerank_contract, query.text, passages, truncate="NONE")
        body = _rerank_body(request.model, 6, order=(2, 0, 4, 1, 5, 3))
        add(f"quality-rerank-{query.query_id}", request, body)

    assert tuple(fixtures) == PROBE_IDS
    manifest = {
        "schema_version": 1,
        "synthetic": True,
        "counts": {"calls": 31, "passages": 18, "queries": 12},
        "probe_ids": list(PROBE_IDS),
        "fixtures": {},
        "corpus_sha256": hashlib.sha256((FIXTURES / "corpus.jsonl").read_bytes()).hexdigest(),
        "queries_sha256": hashlib.sha256((FIXTURES / "queries.jsonl").read_bytes()).hexdigest(),
        "tokenizer": {**tokenizer.metadata(), "hosted_delta": 1},
    }
    for probe_id, fixture in fixtures.items():
        path = FIXTURES / "responses" / f"{probe_id}.json"
        _write_json(path, fixture)
        manifest["fixtures"][probe_id] = {
            "file": f"responses/{probe_id}.json",
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    _write_json(FIXTURES / "manifest.json", manifest)
    actual_files = {path.name for path in (FIXTURES / "responses").glob("*.json")}
    assert actual_files == {f"{probe_id}.json" for probe_id in PROBE_IDS}
    print("Generated 31 deterministic synthetic embed/rerank fixtures; zero hosted calls.")


if __name__ == "__main__":
    main()
```

The first boundary response uses the exact 10,240-token usage from `_usage`; the END response alone overrides usage to 10,240 to represent truncation of the calibrated 10,241-token input. Generator insertion order is deterministic and preserves manifest budget order; `_request_key` separately sorts keys only for canonical request comparison.

- [ ] **Step 5: Preserve JSON bytes and run the generator explicitly**

Append to `.gitattributes` before staging generated files:

```gitattributes
tests/fixtures/nim/embed_rerank/*.json -text whitespace=cr-at-eol,-blank-at-eof
tests/fixtures/nim/embed_rerank/responses/*.json -text whitespace=cr-at-eol,-blank-at-eof
```

Run once from repository root:

```bash
conda run -n cv python -m tests.fixtures.nim.embed_rerank.generate_fixtures
```

Expected: `Generated 31 deterministic synthetic embed/rerank fixtures; zero hosted calls.` Exactly 31 response JSON files and one manifest are created. Routine pytest did not run the generator.

- [ ] **Step 6: Run independent fixture tests and lint to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_fixtures.py tests/test_p0_t05_multilingual.py
conda run -n cv python -m ruff check apps/api/nim_gateway/capabilities.py tests/fixtures/nim/embed_rerank/generate_fixtures.py tests/test_p0_t05_fixtures.py
```

Expected: all tests pass with zero failures; Ruff reports no errors. Independent request reconstruction uses no query gold labels when selecting rerank candidates.

- [ ] **Step 7: Prove deterministic regeneration and immutable input hashes**

Run:

```bash
C:/Users/manda/miniconda3/envs/cv/python.exe -c 'from pathlib import Path; import hashlib; root=Path("tests/fixtures/nim/embed_rerank"); names=["manifest.json","corpus.jsonl","queries.jsonl"]; print({name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in names})'
conda run -n cv python -m tests.fixtures.nim.embed_rerank.generate_fixtures
C:/Users/manda/miniconda3/envs/cv/python.exe -c 'from pathlib import Path; import hashlib; root=Path("tests/fixtures/nim/embed_rerank"); names=["manifest.json","corpus.jsonl","queries.jsonl"]; print({name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in names})'
conda run -n cv python -m pytest -q tests/test_p0_t05_fixtures.py
git diff --check
```

Expected: corresponding hashes are identical before/after regeneration; corpus/query hashes remain equal to Step 8 values; tests still pass. Any drift stops execution for review rather than being accepted as updated evidence.

---

### Task 11: Add hash-verifying exact-match fixture sender and drift tests

**Files:**
- Create: `apps/api/probe_model_capabilities.py`
- Modify: `tests/test_p0_t05_fixtures.py`

**Interfaces:**
- Produces:

```python
class FixtureMismatch(ValueError): ...


class ProbeFixtureSender:
    def __init__(self, fixture_dir: Path) -> None: ...
    def send(self, request: RequestSpec) -> TransportResponse: ...
```

Initialization validates manifest shape/order, all SHA-256 values, frozen input hashes, fixture schemas, model/method/routes, response headers, and unique canonical requests. `send` requires exact request equality and returns a deep copy; no fuzzy matching or fallback response exists.

- [ ] **Step 1: Add failing full-replay and drift-rejection tests**

Add `import pytest`, `from dataclasses import replace`, and `from apps.api.probe_model_capabilities import FixtureMismatch, ProbeFixtureSender` to the test imports, preserving isort order. Append:

```python
def test_fixture_sender_replays_all_31_exact_requests():
    _, fixtures = _load_fixtures()
    expected = _expected_requests(fixtures)
    sender = ProbeFixtureSender(FIXTURES)
    responses = []

    for probe_id in EXPECTED_IDS:
        response = sender.send(expected[probe_id])
        raw = fixtures[probe_id]["response"]
        assert response.status_code == raw["status_code"]
        assert response.headers == raw["headers"]
        assert response.body == raw["body"]
        responses.append(response)

    assert len(responses) == 31


def test_fixture_sender_rejects_body_route_model_and_role_drift():
    _, fixtures = _load_fixtures()
    request = _expected_requests(fixtures)["embed-batch-01"]

    changed_body = dict(request.body)
    changed_body["input"] = ["drifted input"]
    with pytest.raises(FixtureMismatch, match="exactly matches"):
        ProbeFixtureSender(FIXTURES).send(replace(request, body=changed_body))
    with pytest.raises(FixtureMismatch, match="contract"):
        ProbeFixtureSender(FIXTURES).send(replace(request, url="https://example.invalid/embeddings"))
    with pytest.raises(FixtureMismatch, match="contract"):
        ProbeFixtureSender(FIXTURES).send(replace(request, role="rerank"))
    with pytest.raises(FixtureMismatch, match="contract"):
        ProbeFixtureSender(FIXTURES).send(replace(request, model=EXPECTED_MODELS["rerank"]))


def test_fixture_sender_rejects_response_hash_drift_before_send(tmp_path):
    import shutil

    copied = tmp_path / "fixtures"
    shutil.copytree(FIXTURES, copied)
    path = copied / "responses" / "embed-batch-01.json"
    fixture = json.loads(path.read_text(encoding="utf-8"))
    fixture["response"]["body"]["data"][0]["embedding"][0] = 999.0
    path.write_bytes((json.dumps(fixture, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"))

    with pytest.raises(ValueError, match="sha256"):
        ProbeFixtureSender(copied)
```

The `shutil` import is local to keep it adjacent to the only filesystem-copy test. No source fixture is modified.

- [ ] **Step 2: Run sender tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_fixtures.py
```

Expected: collection fails because `apps.api.probe_model_capabilities` and its fixture sender do not exist. Existing 31 fixture files remain untouched.

- [ ] **Step 3: Implement strict JSON, manifest validation, canonical request index, and exact sender**

Create `apps/api/probe_model_capabilities.py`:

```python
import copy
import hashlib
import json
import re
from pathlib import Path

from apps.api.nim_gateway.capabilities import PROBE_IDS
from apps.api.nim_gateway.contracts import EXPECTED_MODELS, EXPECTED_ROUTES
from apps.api.nim_gateway.roles import RequestSpec
from apps.api.nim_gateway.transport import ALLOWED_RESPONSE_HEADERS, TransportResponse

MANIFEST_KEYS = {
    "schema_version", "synthetic", "counts", "probe_ids", "fixtures",
    "corpus_sha256", "queries_sha256", "tokenizer",
}
FIXTURE_TOKENIZER = {"kind": "fixture_whitespace", "template_overhead": 2, "hosted_delta": 1, "repeat_unit": "token"}


class FixtureMismatch(ValueError):
    pass


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f"Non-finite JSON constant: {value}")


def _read_json(path):
    raw = Path(path).read_bytes()
    if b"\r" in raw or not raw.endswith(b"\n"):
        raise ValueError(f"Fixture must use UTF-8 LF bytes with final LF: {path.name}")
    return json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_reject_constant), raw


def _request_key(model, method, url, body):
    value = {"model": model, "method": method, "url": url, "body": body}
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def _check_request(request):
    if (
        request.role not in {"embed", "rerank"}
        or request.model != EXPECTED_MODELS[request.role]
        or request.method != "POST"
        or request.url != EXPECTED_ROUTES[request.role]
        or not isinstance(request.body, dict)
        or request.body.get("model") != request.model
    ):
        raise FixtureMismatch("Request differs from the synthetic role/model/route contract")
    return _request_key(request.model, request.method, request.url, request.body)


class ProbeFixtureSender:
    def __init__(self, fixture_dir: Path) -> None:
        self._root = Path(fixture_dir)
        manifest, _ = _read_json(self._root / "manifest.json")
        if set(manifest) != MANIFEST_KEYS or manifest["schema_version"] != 1 or manifest["synthetic"] is not True:
            raise ValueError("Fixture manifest schema differs from P0-T05 contract")
        if manifest["counts"] != {"calls": 31, "passages": 18, "queries": 12}:
            raise ValueError("Fixture manifest counts differ from 31/18/12")
        if tuple(manifest["probe_ids"]) != PROBE_IDS or tuple(manifest["fixtures"]) != PROBE_IDS:
            raise ValueError("Fixture manifest probe IDs or order differ from stable budget")
        if manifest["tokenizer"] != FIXTURE_TOKENIZER:
            raise ValueError("Fixture tokenizer metadata differs from whitespace/delta contract")
        for name, key in (("corpus.jsonl", "corpus_sha256"), ("queries.jsonl", "queries_sha256")):
            digest = hashlib.sha256((self._root / name).read_bytes()).hexdigest()
            if manifest[key] != digest:
                raise ValueError(f"Frozen input sha256 mismatch: {name}")

        self._fixtures = {}
        for slot, probe_id in enumerate(PROBE_IDS, 1):
            entry = manifest["fixtures"][probe_id]
            if set(entry) != {"file", "sha256"} or entry["file"] != f"responses/{probe_id}.json":
                raise ValueError(f"Fixture manifest path mismatch: {probe_id}")
            if not isinstance(entry["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]):
                raise ValueError(f"Fixture sha256 must be lowercase hex: {probe_id}")
            fixture, raw = _read_json(self._root / entry["file"])
            if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
                raise ValueError(f"Fixture response sha256 mismatch: {probe_id}")
            expected_keys = {"schema_version", "synthetic", "probe_id", "budget_slot", "request", "response"}
            if set(fixture) != expected_keys or fixture["schema_version"] != 1 or fixture["synthetic"] is not True:
                raise ValueError(f"Fixture schema mismatch: {probe_id}")
            if fixture["probe_id"] != probe_id or fixture["budget_slot"] != slot:
                raise ValueError(f"Fixture identity/budget mismatch: {probe_id}")
            raw_request = fixture["request"]
            if set(raw_request) != {"model", "method", "url", "body"}:
                raise ValueError(f"Fixture request schema mismatch: {probe_id}")
            role = "embed" if raw_request["model"] == EXPECTED_MODELS["embed"] else "rerank"
            request = RequestSpec(role=role, **raw_request)
            try:
                key = _check_request(request)
            except FixtureMismatch as exc:
                raise ValueError(f"Fixture request contract mismatch: {probe_id}") from exc
            if key in self._fixtures:
                raise ValueError(f"Duplicate canonical fixture request: {probe_id}")
            response = fixture["response"]
            if set(response) != {"status_code", "headers", "body"}:
                raise ValueError(f"Fixture response schema mismatch: {probe_id}")
            status = response["status_code"]
            headers = response["headers"]
            if type(status) is not int or not 100 <= status <= 599:
                raise ValueError(f"Fixture response status mismatch: {probe_id}")
            if not isinstance(headers, dict) or any(
                not isinstance(key, str) or key.lower() not in ALLOWED_RESPONSE_HEADERS or not isinstance(value, str)
                for key, value in headers.items()
            ):
                raise ValueError(f"Fixture response headers are not allowlisted strings: {probe_id}")
            self._fixtures[key] = TransportResponse(status, dict(headers), response["body"])

    def send(self, request: RequestSpec) -> TransportResponse:
        key = _check_request(request)
        if key not in self._fixtures:
            raise FixtureMismatch("No synthetic fixture exactly matches request model/method/route/body")
        response = self._fixtures[key]
        return TransportResponse(response.status_code, dict(response.headers), copy.deepcopy(response.body))
```

No sender method imports settings, reads environment variables, sleeps, or opens sockets. Response bodies are strict parsed JSON and detached from callers.

- [ ] **Step 4: Run replay, drift, and regression tests to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_fixtures.py tests/test_p0_t05_multilingual.py
conda run -n cv python -m ruff check apps/api/probe_model_capabilities.py tests/test_p0_t05_fixtures.py
conda run -n cv python -m pytest -q tests/test_nim_transport.py tests/test_nim_fixtures.py tests/test_nim_roles.py
```

Expected: all tests pass with zero failures; Ruff reports no errors; all 31 responses replay exactly; changed body/route/model/role and response hashes are rejected before use.

- [ ] **Step 5: Verify offline safety, byte scope, and no generator side effects**

Run:

```bash
C:/Users/manda/miniconda3/envs/cv/python.exe -c 'from pathlib import Path; import hashlib; root=Path("tests/fixtures/nim/embed_rerank"); before=hashlib.sha256((root/"manifest.json").read_bytes()).hexdigest(); import tests.test_p0_t05_fixtures; after=hashlib.sha256((root/"manifest.json").read_bytes()).hexdigest(); assert before==after; print("PASS: test import does not execute generator")'
git check-attr text whitespace -- tests/fixtures/nim/embed_rerank/manifest.json tests/fixtures/nim/embed_rerank/responses/embed-batch-01.json
git diff --check
git status --short
```

Expected: manifest hash unchanged by test import; JSON files show `-text`; only scoped files change. No socket unblocking, sleep, environment credential, live output, or proof report exists in fixture sender/generator.

## Fragment verification checklist

- Thirty-one stable IDs and exact fixture/live-slot mapping support SC-16, SC-17, SC-18, and SC-24 through SC-29 without counting fixture calls as hosted observations.
- Reversed indices, two-dimensional strict responses, 413 token rejection, END usage, rerank 30/31, and complete six-candidate responses exercise validators rather than HTTP status alone.
- Quality request reconstruction uses dense vectors and label-free selection; fixture generator never consults gold when choosing dense candidates, satisfying SC-32 replay semantics.
- Manifest and corpus/query hashes, exact request matching, duplicate-request rejection, and tamper tests provide deterministic replay and drift failure for SC-23 and SC-38.
- Offline sender performs no pacing sleep or hosted call and writes no live evidence, supporting SC-40.
- JSON/JSONL `-text` rules and byte writes prevent Windows/Linux fixture-hash drift.
- No serial executor, CLI, report writer, independent live verifier, live call, commit, push, or downstream task is introduced here.
