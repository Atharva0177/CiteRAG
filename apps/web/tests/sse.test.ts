/**
 * P6-T01: typed SSE client contract (apps/api/schemas/events.py is the wire
 * source of truth). Covers: frame parsing, malformed events, disconnect,
 * retry, refusal, failure — the exact handling the T01 steps require.
 * SSE never fabricates a final answer: stream end without a terminal event
 * is an error, never an answer.
 */
import { describe, expect, it, vi } from "vitest";

import {
  TERMINAL_EVENTS,
  STATUS_STAGES,
  parseSseFrames,
  streamChat,
  type SseFrame,
} from "../lib/sse";

function sseFrame(event: string, data: unknown): string {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
}

function mockResponse(chunks: string[], init: ResponseInit = { status: 200 }): Response {
  const encoder = new TextEncoder();
  let i = 0;
  const body = new ReadableStream<Uint8Array>({
    pull(controller) {
      if (i < chunks.length) {
        controller.enqueue(encoder.encode(chunks[i]));
        i += 1;
      } else {
        controller.close();
      }
    },
  });
  return new Response(body, init);
}

describe("parseSseFrames", () => {
  it("splits complete frames and keeps the remainder", () => {
    const { frames, remainder } = parseSseFrames(
      sseFrame("rewriting", { trace_id: "t1", stage: "rewriting" }) +
        sseFrame("retrieving", { trace_id: "t1", stage: "retrieving" }).slice(0, 20),
    );
    expect(frames).toHaveLength(1);
    expect(frames[0].event).toBe("rewriting");
    expect(remainder.length).toBeGreaterThan(0);
  });

  it("handles CRLF wire separators", () => {
    const { frames } = parseSseFrames(
      "event: answer\r\ndata: {\"trace_id\":\"t1\"}\r\n\r\n",
    );
    expect(frames).toHaveLength(1);
    expect(frames[0].event).toBe("answer");
  });

  it("flags malformed frames instead of throwing", () => {
    const { frames } = parseSseFrames(
      // missing event line
      "data: {\"trace_id\":\"t1\"}\n\n" +
        // missing data line
        "event: orphan\n\n" +
        // invalid JSON payload
        sseFrame("corrupt", { bad: 1 }).replace("{", "{oops") +
        // valid frame still recovered
        sseFrame("verifying", { trace_id: "t1", stage: "verifying" }),
    );
    expect(frames).toHaveLength(4);
    expect(frames.filter((f) => f.malformed).map((f) => f.malformed)).toEqual([
      "missing-event",
      "missing-data",
      "invalid-json",
    ]);
    expect(frames[3].malformed).toBeNull();
    expect(frames[3].event).toBe("verifying");
  });

  it("ignores SSE comments and unknown fields without breaking", () => {
    const { frames } = parseSseFrames(
      ": keep-alive\nevent: retrieving\ndata: {\"stage\":\"retrieving\"}\n\nretry: 5000\n\n",
    );
    expect(frames).toHaveLength(1);
    expect(frames[0].event).toBe("retrieving");
  });
});

describe("streamChat", () => {
  const request = {
    collection_id: 1,
    conversation_id: 2,
    question: "What is the recall target?",
  };

  it("dispatches stages then the answer terminal event", async () => {
    const fetchMock = vi.fn<(input: string, init: RequestInit) => Promise<Response>>(async () =>
      mockResponse([
        sseFrame("rewriting", { trace_id: "t1", stage: "rewriting" }),
        sseFrame("retrieving", { trace_id: "t1", stage: "retrieving" }),
        sseFrame("reranking", { trace_id: "t1", stage: "reranking" }),
        sseFrame("answering", { trace_id: "t1", stage: "answering", attempt: 1 }),
        sseFrame("verifying", { trace_id: "t1", stage: "verifying", attempt: 1 }),
        sseFrame("answer", {
          trace_id: "t1",
          message_id: 7,
          summary: "Recall@8 target is 0.90.",
          paragraphs: [],
          citations: [],
        }),
      ]),
    );
    const events: string[] = [];
    const result = await streamChat({
      baseUrl: "http://api.test",
      body: request,
      fetch: fetchMock as unknown as typeof fetch,
      onEvent: (e) => events.push(e.kind === "stage" ? e.stage : e.kind),
    });
    expect(result.kind).toBe("answer");
    expect(events).toEqual([...STATUS_STAGES, "answer"]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://api.test/chat");
    expect(init.method).toBe("POST");
    expect(init.headers).toMatchObject({
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    });
  });

  it("surfaces a refusal terminal event with its reason", async () => {
    const fetchMock = vi.fn(async () =>
      mockResponse([
        sseFrame("rewriting", { trace_id: "t1", stage: "rewriting" }),
        sseFrame("refusal", {
          trace_id: "t1",
          reason: "Confidential collection.",
          message_id: null,
        }),
      ]),
    );
    const result = await streamChat({
      baseUrl: "http://api.test",
      body: request,
      fetch: fetchMock as unknown as typeof fetch,
    });
    expect(result.kind).toBe("refusal");
    if (result.kind === "refusal") {
      expect(result.reason).toBe("Confidential collection.");
    }
  });

  it("surfaces a failure terminal event", async () => {
    const fetchMock = vi.fn(async () =>
      mockResponse([sseFrame("failure", { trace_id: "t1", error: "retrieval_error: x", message_id: null })]),
    );
    const result = await streamChat({
      baseUrl: "http://api.test",
      body: request,
      fetch: fetchMock as unknown as typeof fetch,
    });
    expect(result.kind).toBe("failure");
    if (result.kind === "failure") expect(result.error).toContain("retrieval_error");
  });

  it("never fabricates an answer when the stream ends without a terminal event", async () => {
    const fetchMock = vi.fn(async () =>
      mockResponse([sseFrame("rewriting", { trace_id: "t1", stage: "rewriting" })]),
    );
    const result = await streamChat({
      baseUrl: "http://api.test",
      body: request,
      fetch: fetchMock as unknown as typeof fetch,
    });
    expect(result.kind).toBe("stream-ended");
  });

  it("retries transport failures before the response starts, bounded", async () => {
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new TypeError("network down"))
      .mockRejectedValueOnce(new TypeError("network down"))
      .mockResolvedValueOnce(
        mockResponse([sseFrame("answer", { trace_id: "t1", message_id: 1, summary: "s", paragraphs: [], citations: [] })]),
      );
    const result = await streamChat({
      baseUrl: "http://api.test",
      body: request,
      fetch: fetchMock as unknown as typeof fetch,
      retry: { attempts: 2, baseDelayMs: 1 },
    });
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(result.kind).toBe("answer");
  });

  it("gives up with an honest failure after retries are exhausted", async () => {
    const fetchMock = vi.fn().mockRejectedValue(new TypeError("network down"));
    const result = await streamChat({
      baseUrl: "http://api.test",
      body: request,
      fetch: fetchMock as unknown as typeof fetch,
      retry: { attempts: 1, baseDelayMs: 1 },
    });
    expect(result.kind).toBe("transport-failure");
  });

  it("reports a mid-stream disconnect without retrying (server already persisted the turn)", async () => {
    const encoder = new TextEncoder();
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode(sseFrame("rewriting", { trace_id: "t1", stage: "rewriting" })));
      },
      pull() {
        return new Promise((_, reject) => {
          const err = new TypeError("terminated");
          Object.defineProperty(err, "name", { value: "AbortError" });
          reject(err);
        });
      },
    });
    const abort = new AbortController();
    const fetchMock = vi.fn(async () => {
      // fire abort shortly after the first chunk is consumed
      setTimeout(() => abort.abort(), 5);
      return new Response(body, { status: 200 });
    });
    const events: string[] = [];
    const result = await streamChat({
      baseUrl: "http://api.test",
      body: request,
      fetch: fetchMock as unknown as typeof fetch,
      signal: abort.signal,
      onEvent: (e) => events.push(e.kind),
    });
    expect(result.kind).toBe("disconnected");
    expect(events).toEqual(["stage"]); // first frame consumed before the drop
    expect(fetchMock).toHaveBeenCalledTimes(1); // no retry after stream start
  });

  it("maps a non-2xx HTTP status to an http-error result", async () => {
    const fetchMock = vi.fn(async () =>
      mockResponse([], { status: 404 }),
    );
    const result = await streamChat({
      baseUrl: "http://api.test",
      body: request,
      fetch: fetchMock as unknown as typeof fetch,
    });
    expect(result.kind).toBe("http-error");
    if (result.kind === "http-error") expect(result.status).toBe(404);
  });

  it("exposes the wire constants the backend defines", () => {
    expect(STATUS_STAGES).toEqual(["rewriting", "retrieving", "reranking", "answering", "verifying"]);
    expect(TERMINAL_EVENTS).toEqual(["answer", "refusal", "failure"]);
  });
});

describe("SseFrame type", () => {
  it("carries event, data, and malformed reason", () => {
    const frame: SseFrame = { event: "answer", data: { trace_id: "t" }, malformed: null };
    expect(frame.event).toBe("answer");
  });
});