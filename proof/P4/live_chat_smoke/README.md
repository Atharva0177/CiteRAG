# Live chat smoke — 2026-12-21

**Purpose:** Verify `scripts/serve_chat.py` launcher works end-to-end with local embed/rerank servers and live NIM (hosted answer/verify/rewrite).

## Stack

- PostgreSQL 55440 (pgdata55440)
- Qdrant 6333 (qdrant-live-1.20.4)
- vLLM embed 8001 (nemotron-3.5-embed-8b-local, NVFP4)
- vLLM rerank 8002 (nemotron-3.5-rerank-8b-local, NVFP4)
- uvicorn chat API 8377 (`scripts/serve_chat.py --allow-live`)

## Runs

### Run 1 — corpus item 001 (conversation 149)

**Question:** "Compare the annual leave allowance and carry-forward policy for Northstar Analytics and Northwind Technologies employees."

**Outcome:** `refusal` — message_id 369

**Reason:** "Context does not specify which policy applies to Northstar Analytics employees; C1 only states the handbook applies to Northstar employees without leave details, while C3/C4/C5 contain conflicting leave tables without clear company attribution."

**SSE frames:** rewriting → retrieving → reranking → answering → verifying → refusal

**Trace (message 369):**
- `rerank_model`: `nvidia/nemotron-3.5-rerank-8b` (contract name)
- `rerank_served_model`: `nemotron-3.5-rerank-8b-local` (identity pin — Fix B live-verified)
- `embed_model`: `nemotron-3.5-embed-8b-local`
- `answer`: `nvidia/nemotron-3.5-super-vl-120b-a12b`
- `verify`: `qwen/qwen4-35b-a3b`
- `rewrite`: `nvidia/nemotron-3.5-lightning-30b-a3b`
- `gateway_calls`: 5 role calls (embed, rerank, answer, verify, rewrite) plus a `total` aggregate key
- `outcome`: refusal

### Run 2 — corpus item 003 (conversation 160)

**Question:** "How many days per week may employees work remotely, and what is required for employees handling restricted customer data?"

**Outcome:** `answer` — message_id 371

**Citations:** 2 (both `verdict: supported`, `match: single_block`, document 1, chunk C1, page 1)

**Answer summary:** "Employees may work remotely up to three days per week with manager approval, and employees handling restricted customer data must use a company-managed device and the approved secure connection even when working remotely."

**SSE frames:** rewriting → retrieving → reranking → answering → verifying → answer

## Verification

- **Fix B (rerank identity pin):** confirmed live — trace records `rerank_served_model: nemotron-3.5-rerank-8b-local` alongside contract name `rerank_model: nvidia/nemotron-3.5-rerank-8b`
- **Pipeline honesty:** run 1 honest refusal (content-driven, not retrieval failure); run 2 answer with 2 supported citations, no unsupported claims
- **SSE ordering:** all runs show `answering` before `verifying` before terminal event (no answer-before-verification)
- **Local servers:** embed + rerank both live (GPU 10849/11943 MiB used during runs, both servers co-resident)
- **Hosted calls:** ~6 total (rewrite ×2, answer ×2, verify ×2) — within smoke budget

## Reproducibility

```bash
# Start stack
pg_ctl start -D storage/pgdata55440 -o "-p 55440 -c listen_addresses=127.0.0.1" &
cd storage/qdrant-live-1.20.4 && ./qdrant.exe &
python scripts/local_model_ctl.py ensure embed && python scripts/local_model_ctl.py ensure rerank

# Start chat API
DATABASE_URL="postgresql://postgres@127.0.0.1:55440/citerag_gold" \
PYTHONIOENCODING=utf-8 \
python scripts/serve_chat.py --port 8377 --allow-live &

# Fire question
curl -N -s -X POST http://127.0.0.1:8377/chat \
  -H "Content-Type: application/json" \
  -d '{"collection_id":1,"conversation_id":160,"question":"..."}' \
  > sse_frames.txt
```

## Files

- `sse_frames.txt` — run 1 (refusal)
- `sse_frames_003.txt` — run 2 (answer)