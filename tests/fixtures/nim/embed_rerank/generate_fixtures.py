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
