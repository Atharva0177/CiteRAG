/**
 * P6-T01: typed SSE client for `POST /chat` (apps/api/schemas/events.py is
 * the wire source of truth).
 *
 * Contract highlights (PRD §7.7 FR-UI-2, D-F09):
 * - status stages `rewriting, retrieving, reranking, answering, verifying`
 *   stream first; exactly one terminal event (`answer`, `refusal`, `failure`)
 *   ends the stream; answer tokens NEVER stream — `answer` carries the full
 *   verified payload.
 * - SSE never fabricates a final answer: a stream that ends without a
 *   terminal event is reported as `stream-ended`, not as an answer.
 * - malformed frames are surfaced (typed `malformed` reason), never thrown;
 *   a malformed "answer" is not a terminal event.
 * - transport failures are retried only BEFORE the response starts (the POST
 *   is not idempotent once the server has begun persisting the turn);
 *   a mid-stream disconnect is reported honestly, never retried.
 */

import type {
  AnswerEventData,
  ChatRequest,
  FailureEventData,
  RefusalEventData,
  StageEventData,
} from "./types";

// --- wire constants (mirror of schemas/events.py) ---------------------------

export const STATUS_STAGES = [
  "rewriting",
  "retrieving",
  "reranking",
  "answering",
  "verifying",
] as const;
export type StatusStage = (typeof STATUS_STAGES)[number];

export const TERMINAL_EVENTS = ["answer", "refusal", "failure"] as const;
export type TerminalEvent = (typeof TERMINAL_EVENTS)[number];

export const SSE_MEDIA_TYPE = "text/event-stream";

// --- frame parsing -----------------------------------------------------------

export type MalformedReason = "missing-event" | "missing-data" | "invalid-json";

export interface SseFrame {
  /** null when the frame had no `event:` line (malformed). */
  event: string | null;
  /** Parsed JSON payload, or null when absent/unparseable. */
  data: unknown;
  malformed: MalformedReason | null;
}

export interface ParseResult {
  frames: SseFrame[];
  /** Unterminated trailing bytes; feed back with the next chunk. */
  remainder: string;
}

/**
 * Split an SSE buffer into frames per the WHATWG stream rules: blocks are
 * separated by a blank line; `event:`/`data:` lines carry the frame; comment
 * lines (`:` prefix) and unknown fields (`retry:` etc.) are ignored. Blocks
 * with neither event nor data produce no frame. Incomplete frames stay in
 * `remainder`.
 */
export function parseSseFrames(buffer: string): ParseResult {
  const normalized = buffer.replace(/\r\n/g, "\n");
  const blocks = normalized.split("\n\n");
  // Last element is the unterminated remainder (empty when buffer ends
  // exactly on a blank line).
  const remainder = blocks.pop() ?? "";
  const frames: SseFrame[] = [];
  for (const block of blocks) {
    if (block.length === 0) continue;
    let event: string | null = null;
    const dataLines: string[] = [];
    let sawField = false;
    for (const line of block.split("\n")) {
      if (line.length === 0 || line.startsWith(":")) continue;
      const colon = line.indexOf(":");
      const field = colon === -1 ? line : line.slice(0, colon);
      let value = colon === -1 ? "" : line.slice(colon + 1);
      if (value.startsWith(" ")) value = value.slice(1);
      switch (field) {
        case "event":
          event = value;
          sawField = true;
          break;
        case "data":
          dataLines.push(value);
          sawField = true;
          break;
        default:
          // `retry`, `id`, unknown fields: ignored by this client.
          break;
      }
    }
    if (!sawField) continue; // comment/retry-only block
    if (event === null) {
      frames.push({ event: null, data: null, malformed: "missing-event" });
      continue;
    }
    if (dataLines.length === 0) {
      frames.push({ event, data: null, malformed: "missing-data" });
      continue;
    }
    let data: unknown = null;
    let malformed: MalformedReason | null = null;
    try {
      data = JSON.parse(dataLines.join("\n"));
    } catch {
      malformed = "invalid-json";
    }
    frames.push({ event, data, malformed });
  }
  return { frames, remainder };
}

// --- stream consumption ------------------------------------------------------

export type SseEvent =
  | { kind: "stage"; stage: StatusStage; data: StageEventData }
  | { kind: "answer"; data: AnswerEventData }
  | { kind: "refusal"; data: RefusalEventData }
  | { kind: "failure"; data: FailureEventData }
  | { kind: "unknown"; event: string; data: unknown }
  | { kind: "malformed"; reason: MalformedReason; event: string | null };

export type ChatStreamResult =
  | { kind: "answer"; data: AnswerEventData }
  | { kind: "refusal"; data: RefusalEventData; reason: string }
  | { kind: "failure"; data: FailureEventData; error: string }
  | { kind: "stream-ended" }
  | { kind: "transport-failure"; error: string }
  | { kind: "disconnected"; cause?: string }
  | { kind: "http-error"; status: number; detail: string };

export interface RetryPolicy {
  /** Extra attempts after the first. 0 = no retry. */
  attempts: number;
  baseDelayMs?: number;
}

export interface StreamChatOptions {
  baseUrl: string;
  body: ChatRequest;
  /** Injectable for tests; defaults to global fetch. */
  fetch?: typeof fetch;
  signal?: AbortSignal;
  retry?: RetryPolicy;
  onEvent?: (event: SseEvent) => void;
}

function isAbortError(err: unknown): boolean {
  return (
    (err instanceof DOMException && err.name === "AbortError") ||
    (err instanceof Error && err.name === "AbortError") ||
    (typeof err === "object" && err !== null && (err as { name?: string }).name === "AbortError")
  );
}

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function httpDetail(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: unknown };
    const detail = body?.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail
        .map((item) => {
          if (typeof item === "object" && item !== null && "msg" in item) {
            return String((item as { msg: unknown }).msg);
          }
          return JSON.stringify(item);
        })
        .join("; ");
    }
    if (typeof detail === "object" && detail !== null && "message" in detail) {
      return String((detail as { message: unknown }).message);
    }
  } catch {
    // fall through to statusText
  }
  return res.statusText || `HTTP ${res.status}`;
}

function toSseEvent(frame: SseFrame): SseEvent {
  if (frame.malformed === "invalid-json") {
    return { kind: "malformed", reason: "invalid-json", event: frame.event };
  }
  if (frame.malformed !== null) {
    return { kind: "malformed", reason: frame.malformed, event: frame.event };
  }
  const event = frame.event as string;
  if (event === "answer") return { kind: "answer", data: frame.data as AnswerEventData };
  if (event === "refusal") return { kind: "refusal", data: frame.data as RefusalEventData };
  if (event === "failure") return { kind: "failure", data: frame.data as FailureEventData };
  if ((STATUS_STAGES as readonly string[]).includes(event)) {
    return { kind: "stage", stage: event as StatusStage, data: frame.data as StageEventData };
  }
  return { kind: "unknown", event, data: frame.data };
}

function terminalResult(frame: SseFrame): ChatStreamResult {
  if (frame.event === "answer") {
    return { kind: "answer", data: frame.data as AnswerEventData };
  }
  if (frame.event === "refusal") {
    const data = frame.data as RefusalEventData;
    return { kind: "refusal", data, reason: data?.reason ?? "Refused without reason." };
  }
  const data = frame.data as FailureEventData;
  return { kind: "failure", data, error: data?.error ?? "pipeline_failure" };
}

async function consumeStream(
  res: Response,
  options: StreamChatOptions,
): Promise<ChatStreamResult> {
  if (res.body === null) {
    return { kind: "stream-ended" };
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const { frames, remainder } = parseSseFrames(buffer);
      buffer = remainder;
      for (const frame of frames) {
        options.onEvent?.(toSseEvent(frame));
        if (
          frame.malformed === null &&
          frame.event !== null &&
          (TERMINAL_EVENTS as readonly string[]).includes(frame.event)
        ) {
          await reader.cancel().catch(() => undefined);
          return terminalResult(frame);
        }
      }
    }
    // Stream ended cleanly (or mid-frame): no terminal event was ever
    // received. Report honestly — never fabricate an answer.
    return { kind: "stream-ended" };
  } catch (err) {
    if (options.signal?.aborted || isAbortError(err)) {
      return { kind: "disconnected" };
    }
    return { kind: "disconnected", cause: err instanceof Error ? err.message : String(err) };
  }
}

/**
 * POST /chat and consume the SSE stream. Retries transport failures only
 * before the response starts; everything after that is reported as-is.
 */
export async function streamChat(options: StreamChatOptions): Promise<ChatStreamResult> {
  const doFetch = options.fetch ?? globalThis.fetch;
  const url = `${options.baseUrl.replace(/\/+$/, "")}/chat`;
  const retry = options.retry ?? { attempts: 0 };
  const baseDelayMs = retry.baseDelayMs ?? 250;
  let lastError: unknown;
  for (let attempt = 0; attempt <= retry.attempts; attempt += 1) {
    if (options.signal?.aborted) {
      return { kind: "disconnected" };
    }
    try {
      const res = await doFetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: SSE_MEDIA_TYPE },
        body: JSON.stringify(options.body),
        signal: options.signal,
      });
      if (!res.ok) {
        return { kind: "http-error", status: res.status, detail: await httpDetail(res) };
      }
      return await consumeStream(res, options);
    } catch (err) {
      if (options.signal?.aborted || isAbortError(err)) {
        return { kind: "disconnected" };
      }
      lastError = err;
      if (attempt < retry.attempts) {
        await delay(baseDelayMs * 2 ** attempt);
      }
    }
  }
  return {
    kind: "transport-failure",
    error: lastError instanceof Error ? lastError.message : String(lastError),
  };
}