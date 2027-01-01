/**
 * P6-T01: TypeScript mirror of the backend wire contracts.
 *
 * Source of truth: the FastAPI OpenAPI schema generated from `apps/api`
 * (8 paths / 14 schemas — see proof/P6/web_bootstrap.md) plus the SSE event
 * contract in `apps/api/schemas/events.py` and the answer JSON in PRD §10.
 * Backend changes must be mirrored here; the schema-parity test
 * (tests/contract.test.ts) fails when a route or field is missing.
 */

// --- Collections (GET/POST /collections) -----------------------------------

export interface Collection {
  id: number;
  name: string;
  confidential: boolean;
}

export interface CollectionCreate {
  name: string;
  confidential: boolean;
}

// --- Conversations (POST /conversations, GET /conversations/{id}/messages) --

export interface Conversation {
  id: number;
  collection_id: number;
  created_at: string | null;
}

export interface ConversationCreate {
  collection_id: number;
}

export interface Message {
  id: number;
  role: string;
  content: string;
  rewritten_query: string | null;
  answer_json: unknown | null;
  verifier_json: unknown | null;
  trace_json: unknown | null;
  created_at: string | null;
}

// --- Documents (upload / status / blocks / file) ----------------------------

/** D-F09 document states; also the ingestion progress states (FR-ING-7). */
export const DOCUMENT_STATES = [
  "queued",
  "rendering",
  "parsing",
  "chunking",
  "embedding",
  "indexed",
  "failed",
] as const;
export type DocumentState = (typeof DOCUMENT_STATES)[number];

export interface UploadResult {
  document_id: number;
  filename: string;
  sha256: string;
  status: string;
  duplicate: boolean;
  trace_id: string;
}

/** Library row from GET /collections/{collection_id}/documents (P6-T02). */
export interface DocumentSummary {
  document_id: number;
  sha256: string;
  filename: string;
  status: string;
  page_count: number;
  pages_done: number;
  pages_failed: number;
  created_at: string | null;
  updated_at: string | null;
}

export interface PageStatus {
  page_no: number;
  parse_status: string;
  retry_count: number;
  parse_ms: number | null;
  render_dpi: number | null;
  render_w: number | null;
  render_h: number | null;
  error: string | null;
}

export interface DocumentStatus {
  document_id: number;
  filename: string;
  sha256: string;
  status: string;
  page_count: number;
  pages_done: number;
  pages_failed: number;
  job_id: string | null;
  trace_id: string | null;
  error: string | null;
  created_at: string | null;
  updated_at: string | null;
  pages: PageStatus[];
}

export interface CitationBlock {
  block_id: number;
  page_no: number;
  order_idx: number;
  /** JSON key is `class` (reserved word in TS). */
  class: string;
  text: string | null;
  html: string | null;
  bbox_norm: unknown;
  bbox_px: unknown;
  bbox_pdf: unknown;
}

export interface PageBlocks {
  document_id: number;
  page_no: number;
  blocks: CitationBlock[];
}

// --- Citations (answer event chip payloads, FR-UI-4/6) ----------------------

export interface ResolvedBlock {
  block_id: number;
  page_no: number;
  order_idx: number;
  class: string;
  bbox_pdf: unknown;
  bbox_px: unknown;
  html: string | null;
  /** Stored block text — honest fallback for table blocks parsed without HTML. */
  text: string | null;
}

export interface CitationResolution {
  claim_index: number;
  verdict: string;
  chunk_id: string;
  document_id: number | null;
  match: string;
  page_number: number | null;
  page_start: number | null;
  page_end: number | null;
  continues_from: string | null;
  quote: string;
  best_score: number | null;
  reason: string | null;
  blocks: ResolvedBlock[];
}

// --- Answer JSON (PRD §10 / D-F07) ------------------------------------------

export type SentenceType = "claim" | "connective";

export interface AnswerSentence {
  text: string;
  type: SentenceType;
  /**
   * `"partial"` for retained partial claims (FR-UI-5); null otherwise. The
   * wire always sends it; optional because persisted `answer_json` rows from
   * before T04 may lack it — the UI falls back to the citation verdict.
   */
  badge?: string | null;
  chunk_ids: string[];
  quote: string | null;
  /**
   * Position among claim sentences in document order (P4-T07
   * `enumerate_claims`), matching `CitationResolution.claim_index`; null for
   * connectives. Optional for the same persistence reason — the UI falls
   * back to counting claims in wire order.
   */
  claim_index?: number | null;
}

// --- Chat (POST /chat SSE) ---------------------------------------------------

export interface ChatRequest {
  collection_id: number;
  conversation_id: number;
  question: string;
  doc_ids?: number[] | null;
}

export interface StageEventData {
  trace_id: string;
  stage: string;
  /** Present on pipeline stage frames (answering/verifying attempts). */
  attempt?: number;
}

export interface AnswerEventData {
  trace_id: string;
  message_id: number;
  summary: string;
  paragraphs: AnswerSentence[][];
  citations: CitationResolution[];
}

export interface RefusalEventData {
  trace_id: string;
  reason: string;
  message_id: number | null;
}

export interface FailureEventData {
  trace_id: string;
  error: string;
  message_id: number | null;
}