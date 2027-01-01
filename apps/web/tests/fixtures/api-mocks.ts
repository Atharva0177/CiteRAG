/**
 * P6-T01: deterministic API/SSE fixtures for every chat and ingestion state
 * (T01 step 4). The same fixtures drive component tests, Playwright route
 * interception, and the proof artifacts — no network, no quota, no flakes.
 */
import { DOCUMENT_STATES, type DocumentStatus, type DocumentState } from "../../lib/types";

export type { DocumentState };

/** One SSE frame exactly as `sse_format` on the wire emits it. */
export function sseFrame(event: string, data: unknown): string {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
}

export const TRACE = "fixture-trace-0001";

const STAGES = ["rewriting", "retrieving", "reranking", "answering", "verifying"] as const;

export const ANSWER_PAYLOAD = {
  trace_id: TRACE,
  message_id: 101,
  summary: "Recall@8 target is 0.90 and the baseline met it.",
  paragraphs: [
    [
      {
        text: "The Recall@8 target is 0.90.",
        type: "claim" as const,
        chunk_ids: ["C1"],
        quote: "recall_at_k_chunk >= 0.90",
      },
    ],
  ],
  citations: [
    {
      claim_index: 0,
      verdict: "supported",
      chunk_id: "C1",
      document_id: 1,
      match: "exact",
      page_number: 2,
      page_start: 2,
      page_end: 2,
      continues_from: null,
      quote: "recall_at_k_chunk >= 0.90",
      best_score: 0.98,
      reason: null,
      blocks: [
        {
          block_id: 11,
          page_no: 2,
          order_idx: 0,
          class: "text",
          bbox_pdf: [0.1, 0.2, 0.5, 0.3],
          bbox_px: [10, 20, 50, 30],
          html: null,
          text: null,
        },
      ],
    },
  ],
};

export const REFUSAL_PAYLOAD = {
  trace_id: TRACE,
  reason: "The verified context does not support a grounded answer.",
  message_id: 102,
};

export const FAILURE_PAYLOAD = {
  trace_id: TRACE,
  error: "retrieval_error: qdrant unreachable",
  message_id: null,
};

/** Full happy-path stream: all five stages then the answer terminal event. */
export function sseAnswerStream(): string {
  return (
    STAGES.map((stage) =>
      sseFrame(stage, { trace_id: TRACE, stage, ...(stage === "answering" || stage === "verifying" ? { attempt: 1 } : {}) }),
    ).join("") + sseFrame("answer", ANSWER_PAYLOAD)
  );
}

export function sseRefusalStream(): string {
  return sseFrame("rewriting", { trace_id: TRACE, stage: "rewriting" }) + sseFrame("refusal", REFUSAL_PAYLOAD);
}

export function sseFailureStream(): string {
  return sseFrame("rewriting", { trace_id: TRACE, stage: "rewriting" }) + sseFrame("failure", FAILURE_PAYLOAD);
}

/** Stream that ends after stages — no terminal event (honesty case). */
export function sseStreamEndedNoTerminal(): string {
  return sseFrame("rewriting", { trace_id: TRACE, stage: "rewriting" });
}

/** Stream carrying a malformed frame before the terminal event. */
export function sseMalformedThenAnswer(): string {
  return (
    "event: corrupt\ndata: {oops not json}\n\n" +
    sseFrame("answer", ANSWER_PAYLOAD)
  );
}

/** Every chat SSE state as a named map, for exhaustive component tests. */
export const CHAT_SSE_STATES: Record<string, string> = {
  answer: sseAnswerStream(),
  refusal: sseRefusalStream(),
  failure: sseFailureStream(),
  "stream-ended": sseStreamEndedNoTerminal(),
  malformed: sseMalformedThenAnswer(),
};

/** Deterministic document status for each of the seven D-F09 states. */
export function documentStatus(state: DocumentState, overrides: Partial<DocumentStatus> = {}): DocumentStatus {
  const base: DocumentStatus = {
    document_id: 9,
    filename: "fixture.pdf",
    sha256: "0".repeat(64),
    status: state,
    page_count: 3,
    pages_done: state === "indexed" ? 3 : state === "failed" ? 1 : 0,
    pages_failed: state === "failed" ? 1 : 0,
    job_id: "job-fixture",
    trace_id: TRACE,
    error: state === "failed" ? "parse error on page 2" : null,
    created_at: "2026-12-29T00:00:00",
    updated_at: "2026-12-29T00:01:00",
    pages: [1, 2, 3].map((pageNo) => ({
      page_no: pageNo,
      parse_status:
        state === "failed" && pageNo === 2 ? "failed" : state === "indexed" ? "done" : "queued",
      retry_count: state === "failed" && pageNo === 2 ? 2 : 0,
      parse_ms: state === "indexed" ? 1200 : null,
      render_dpi: 150,
      render_w: 1240,
      render_h: 1754,
      error: state === "failed" && pageNo === 2 ? "parse error" : null,
    })),
  };
  return { ...base, ...overrides };
}

export const ALL_DOCUMENT_STATES = DOCUMENT_STATES;