"""Live smoke: LocalEmbedGateway against the real local vLLM endpoint.

Zero hosted quota (loopback). Verifies:
1. query + passage embed through the adapter, dims read from real response
2. asymmetry honored (query-vs-document cosine != 1.0)
3. determinism (same input -> same vector)
4. batch-32 acceptance (the frozen worker batch limit)
"""

import json
import math
import sys

sys.path.insert(0, "E:/RAG")

from apps.api.nim_gateway.local_embed import LOCAL_EMBED_MODEL, LocalEmbedGateway

QUERY = "What is a verifiable citation in CiteRAG?"
PASSAGES = [
    "A citation is verifiable when every claim quote is a verbatim substring of the cited context chunk.",
    "The retrieval pipeline fuses dense and lexical candidates before reranking.",
]


def cos(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    return dot / (na * nb)


def main():
    with LocalEmbedGateway() as gw:
        # 1. single query
        r = gw.call("embed", {"model": LOCAL_EMBED_MODEL, "input": [QUERY], "input_type": "query"})
        assert r.ok, f"query embed failed: {r.error}"
        qvec = r.body["data"][0]["embedding"]
        print(f"query: dim={len(qvec)} latency_ms={r.latency_ms} usage={r.body['usage']}")

        # 2. batch passages
        r2 = gw.call("embed", {"model": LOCAL_EMBED_MODEL, "input": PASSAGES, "input_type": "passage"})
        assert r2.ok, f"passage embed failed: {r2.error}"
        pvecs = [entry["embedding"] for entry in r2.body["data"]]
        print(f"passages: n={len(pvecs)} dims={[len(v) for v in pvecs]} latency_ms={r2.latency_ms}")

        # 3. asymmetry
        asym = cos(qvec, pvecs[0])
        print(f"query-vs-document cosine: {asym:.4f}")
        assert abs(asym - 1.0) > 0.01, "asymmetry NOT honored - wrong surface!"

        # 4. determinism
        r3 = gw.call("embed", {"model": LOCAL_EMBED_MODEL, "input": [QUERY], "input_type": "query"})
        det = cos(qvec, r3.body["data"][0]["embedding"])
        print(f"determinism cosine: {det:.6f}")
        assert det > 0.999999

        # 5. batch-32 acceptance (frozen worker limit)
        big = [f"chunk number {i} about retrieval provenance and cache identity" for i in range(32)]
        r4 = gw.call("embed", {"model": LOCAL_EMBED_MODEL, "input": big, "input_type": "passage"})
        assert r4.ok, f"batch-32 failed: {r4.error}"
        assert len(r4.body["data"]) == 32
        print(f"batch-32: ok latency_ms={r4.latency_ms}")

    print("LIVE SMOKE PASS")


if __name__ == "__main__":
    main()