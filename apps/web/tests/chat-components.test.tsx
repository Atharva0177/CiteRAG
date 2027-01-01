/**
 * @vitest-environment jsdom
 */
/**
 * P6-T03: chat UI contracts. Scripted SSE streams (controlled ReadableStreams
 * through a stubbed fetch) drive the page through every wire state:
 * - answer only ever renders AFTER the terminal `answer` event — never before;
 * - refusal / failure / stream-ended / disconnect / cancel each render an
 *   honest notice with a retry path, never a fabricated answer;
 * - the original question stays visible for the whole turn;
 * - stage events update the accessible status line in order;
 * - persisted conversation history re-renders answers from `answer_json`.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import ChatPage from "@/app/chat/page";
import { AnswerCard } from "@/components/answer/answer-card";
import { QuestionBox } from "@/components/chat/question-box";
import { stageLabel, StatusLine } from "@/components/chat/status-line";
import { parseStoredAnswer } from "@/components/chat/history-list";
import { turnNoticeText } from "@/components/chat/turn-notice";
import type { ChatStreamResult } from "@/lib/sse";
import { ANSWER_PAYLOAD, REFUSAL_PAYLOAD, TRACE, sseFrame } from "./fixtures/api-mocks";
import type { AnswerEventData, Message } from "@/lib/types";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

// --- scripted SSE streams ----------------------------------------------------

interface StreamControl {
  response: Response;
  push: (chunk: string) => void;
  close: () => void;
  fail: () => void;
  /** Abort-error the stream (wired to the request's AbortSignal). */
  abort: () => void;
}

function namedError(name: string, message: string): Error {
  const err = new TypeError(message);
  Object.defineProperty(err, "name", { value: name });
  return err;
}

function controlledStream(): StreamControl {
  const encoder = new TextEncoder();
  let controller!: ReadableStreamDefaultController<Uint8Array>;
  let closed = false;
  const stream = new ReadableStream<Uint8Array>({
    start(c) {
      controller = c;
    },
  });
  const errorStream = (err: Error) => {
    if (closed) return;
    closed = true;
    controller.error(err);
  };
  return {
    response: new Response(stream, {
      status: 200,
      headers: { "Content-Type": "text/event-stream" },
    }),
    push(chunk) {
      controller.enqueue(encoder.encode(chunk));
    },
    close() {
      if (closed) return;
      closed = true;
      controller.close();
    },
    fail() {
      errorStream(namedError("TypeError", "terminated"));
    },
    abort() {
      errorStream(namedError("AbortError", "aborted"));
    },
  };
}

const COLLECTIONS = [
  { id: 1, name: "public-papers", confidential: false },
  { id: 2, name: "internal-notes", confidential: true },
];

const DOCUMENTS = [
  {
    document_id: 11,
    sha256: "ab".repeat(32),
    filename: "recall.pdf",
    status: "indexed",
    page_count: 3,
    pages_done: 3,
    pages_failed: 0,
    created_at: null,
    updated_at: null,
  },
];

interface ChatMockOptions {
  /** Extra persisted messages served by GET /conversations/{id}/messages. */
  messages?: Message[];
  /** Capture every POST /chat request body. */
  chatBodies?: unknown[];
}

/**
 * Route-level fetch stub: collections, documents, conversations, and history
 * are static JSON; POST /chat hands back a controlled stream the test drives.
 */
function installFetchMock(options: ChatMockOptions = {}): { chat: () => StreamControl } {
  let chatStream: StreamControl | null = null;
  const bodies = options.chatBodies ?? [];
  const fetchMock = vi.fn(
    async (input: string | URL | Request, init?: RequestInit): Promise<Response> => {
      const url = String(input);
      const json = (body: unknown, status = 200) =>
        new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
      if (url.endsWith("/chat")) {
        chatStream = controlledStream();
        bodies.push(JSON.parse(String(init?.body ?? "{}")));
        // Real fetch aborts the body on signal; wire the scripted stream too.
        init?.signal?.addEventListener(
          "abort",
          () => chatStream?.abort(),
          { once: true },
        );
        return chatStream.response;
      }
      if (url.endsWith("/collections")) {
        return init?.method === "POST" ? json(COLLECTIONS[0]) : json(COLLECTIONS);
      }
      if (/\/collections\/\d+\/documents$/.test(url)) return json(DOCUMENTS);
      if (url.endsWith("/conversations")) return json({ id: 7, collection_id: 1, created_at: null });
      if (/\/conversations\/\d+\/messages$/.test(url)) return json(options.messages ?? []);
      return json({ detail: `unexpected ${url}` }, 404);
    },
  );
  vi.stubGlobal("fetch", fetchMock);
  return { chat: () => chatStream as StreamControl };
}

async function ask(question: string) {
  fireEvent.change(screen.getByTestId("question-input"), { target: { value: question } });
  fireEvent.click(screen.getByTestId("ask-button"));
}

/** Let pending state-microtask chains (fetch → render) settle. */
async function flush() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

async function renderChat(options: ChatMockOptions = {}) {
  const mock = installFetchMock(options);
  render(<ChatPage />);
  await waitFor(() => expect(screen.getByTestId("collection-select")).toBeTruthy());
  await flush();
  return mock;
}

const STAGE_CHUNKS = ["rewriting", "retrieving", "reranking", "answering", "verifying"] as const;

// --- QuestionBox ---------------------------------------------------------------

describe("QuestionBox", () => {
  it("asks with trimmed text and refuses empty submissions", () => {
    const submitted: string[] = [];
    render(<QuestionBox pending={false} ready={true} onSubmit={(q) => submitted.push(q)} onCancel={() => undefined} />);
    const askButton = screen.getByTestId("ask-button") as HTMLButtonElement;
    expect(askButton.disabled).toBe(true);
    fireEvent.change(screen.getByTestId("question-input"), { target: { value: "  What is Recall@8?  " } });
    expect(askButton.disabled).toBe(false);
    fireEvent.click(askButton);
    expect(submitted).toEqual(["What is Recall@8?"]);
  });

  it("while pending, disables asking and offers cancel", () => {
    let cancelled = 0;
    render(
      <QuestionBox
        pending={true}
        ready={true}
        onSubmit={() => undefined}
        onCancel={() => {
          cancelled += 1;
        }}
      />,
    );
    expect((screen.getByTestId("ask-button") as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByTestId("cancel-button"));
    expect(cancelled).toBe(1);
  });

  it("keeps asking disabled until the conversation is ready, even with typed text", () => {
    // P6-T07 live-recording race: Ask used to fire into handleAsk's
    // conversationId === null guard and silently swallow the question — the
    // input cleared, no turn rendered, nothing POSTed. The button must stay
    // disabled until the page has a conversation to ask into.
    render(
      <QuestionBox
        pending={false}
        ready={false}
        onSubmit={() => undefined}
        onCancel={() => undefined}
      />,
    );
    fireEvent.change(screen.getByTestId("question-input"), { target: { value: "What is Recall@8?" } });
    expect((screen.getByTestId("ask-button") as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("ChatPage — conversation readiness", () => {
  it("clicking Ask before the conversation resolves neither drops the question nor posts", async () => {
    // Reproduces the live UC1 failure: collections load (select visible) but
    // POST /conversations is still in flight when the question is typed and
    // Ask clicked. Before the fix this silently cleared the input and never
    // POSTed /chat — an honest UI must block asking until ready, then work.
    let resolveConversation: ((value: Response) => void) | null = null;
    const bodies: unknown[] = [];
    const fetchMock = vi.fn(
      async (input: string | URL | Request, init?: RequestInit): Promise<Response> => {
        const url = String(input);
        const json = (body: unknown, status = 200) =>
          new Response(JSON.stringify(body), {
            status,
            headers: { "Content-Type": "application/json" },
          });
        if (url.endsWith("/chat")) {
          bodies.push(JSON.parse(String(init?.body ?? "{}")));
          return controlledStream().response; // left undriven: turn stays pending
        }
        if (url.endsWith("/collections")) return json(COLLECTIONS);
        if (/\/collections\/\d+\/documents$/.test(url)) return json(DOCUMENTS);
        if (url.endsWith("/conversations")) {
          return new Promise<Response>((resolve) => {
            resolveConversation = resolve;
          });
        }
        if (/\/conversations\/\d+\/messages$/.test(url)) return json([]);
        return json({ detail: `unexpected ${url}` }, 404);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    render(<ChatPage />);
    await waitFor(() => expect(screen.getByTestId("collection-select")).toBeTruthy());
    await flush();
    await waitFor(() => expect(resolveConversation).not.toBeNull());

    fireEvent.change(screen.getByTestId("question-input"), { target: { value: "What is Recall@8?" } });
    const askButton = screen.getByTestId("ask-button") as HTMLButtonElement;
    expect(askButton.disabled).toBe(true); // conversation still loading
    fireEvent.click(askButton);
    await flush();
    expect(bodies).toEqual([]); // nothing posted, nothing silently lost

    // Conversation resolves → asking becomes possible → the same click works.
    await act(async () => {
      resolveConversation?.(
        new Response(JSON.stringify({ id: 7, collection_id: 1, created_at: null }), {
          status: 201,
          headers: { "Content-Type": "application/json" },
        }),
      );
    });
    await waitFor(() =>
      expect((screen.getByTestId("ask-button") as HTMLButtonElement).disabled).toBe(false),
    );
    fireEvent.click(askButton);
    await flush();
    expect(bodies).toHaveLength(1);
    expect(bodies[0]).toMatchObject({ collection_id: 1, conversation_id: 7, question: "What is Recall@8?" });
  });
});

// --- StatusLine ------------------------------------------------------------------

describe("StatusLine", () => {
  it("labels stages and shows completed then current stage accessibly", () => {
    expect(stageLabel("rewriting")).toMatch(/\S/);
    render(<StatusLine completed={["rewriting", "retrieving"]} stage="reranking" />);
    const line = screen.getByTestId("status-line");
    expect(line.getAttribute("role")).toBe("status");
    expect(line.textContent).toContain("Rewriting");
    expect(line.textContent).toContain("Retrieving");
    expect(line.textContent).toContain("Reranking");
  });

  it("with no stages yet, still announces that the question is being processed", () => {
    render(<StatusLine completed={[]} stage={null} />);
    expect(screen.getByTestId("status-line").textContent).toMatch(/\S/);
  });
});

// --- AnswerCard --------------------------------------------------------------------

describe("AnswerCard", () => {
  it("renders summary, paragraphs, and claim sentences with stable claim indices", () => {
    const data: AnswerEventData = {
      ...ANSWER_PAYLOAD,
      paragraphs: [
        [
          { text: "First claim.", type: "claim", chunk_ids: ["C1"], quote: null },
          { text: " A connective flows.", type: "connective", chunk_ids: [], quote: null },
        ],
        [{ text: "Second claim.", type: "claim", chunk_ids: ["C2"], quote: null }],
      ],
    };
    render(<AnswerCard data={data} />);
    expect(screen.getByTestId("answer-summary").textContent).toContain("Recall@8");
    const claims = screen.getAllByTestId("claim-sentence");
    expect(claims).toHaveLength(2);
    expect(claims[0].getAttribute("data-claim-index")).toBe("0");
    expect(claims[1].getAttribute("data-claim-index")).toBe("1");
    expect(screen.getAllByTestId("answer-paragraph")).toHaveLength(2);
  });

  it("renders numbered sources with document, page, quote, verdict, and claim association", () => {
    render(<AnswerCard data={ANSWER_PAYLOAD as unknown as AnswerEventData} />);
    const source = screen.getByTestId("source-item");
    expect(source.getAttribute("data-verdict")).toBe("supported");
    expect(screen.getByTestId("source-verdict").textContent).toMatch(/supported/i);
    expect(source.textContent).toContain("Document 1");
    expect(source.textContent).toContain("page 2");
    expect(screen.getByTestId("source-quote").textContent).toContain("recall_at_k_chunk");
    expect(source.textContent).toContain("claim 0");
  });

  it("passes unknown verdicts through instead of hiding them", () => {
    const data = {
      ...(ANSWER_PAYLOAD as unknown as AnswerEventData),
      citations: [
        { ...(ANSWER_PAYLOAD as unknown as AnswerEventData).citations[0], verdict: "weird-verdict" },
      ],
    };
    render(<AnswerCard data={data} />);
    expect(screen.getByTestId("source-verdict").textContent).toBe("weird-verdict");
  });
});

// --- history parsing -------------------------------------------------------------------

describe("parseStoredAnswer", () => {
  it("accepts only a well-formed stored answer, never anything else", () => {
    expect(parseStoredAnswer(null, 3)).toBeNull();
    expect(parseStoredAnswer("answer", 3)).toBeNull();
    expect(parseStoredAnswer({ outcome: "refusal" }, 3)).toBeNull();
    expect(parseStoredAnswer({ outcome: "answer", summary: 5, paragraphs: [], citations: [] }, 3)).toBeNull();
    expect(
      parseStoredAnswer({ outcome: "answer", summary: "s", paragraphs: [], citations: [] }, 3),
    ).toEqual({ trace_id: "", message_id: 3, summary: "s", paragraphs: [], citations: [] });
  });
});

// --- turn notices --------------------------------------------------------------------

describe("turnNoticeText", () => {
  const cases: Array<[ChatStreamResult, boolean, RegExp]> = [
    [{ kind: "failure", data: { trace_id: "t", error: "retrieval_error: x", message_id: null }, error: "retrieval_error: x" }, false, /retrieval_error/],
    [{ kind: "stream-ended" }, false, /ended/i],
    [{ kind: "disconnected" }, true, /cancelled/i],
    [{ kind: "disconnected", cause: "boom" }, false, /lost/i],
    [{ kind: "transport-failure", error: "network down" }, false, /network down/],
    [{ kind: "http-error", status: 502, detail: "bad gateway" }, false, /502/],
  ];
  it.each(cases)("maps %s → honest text", (result, cancelled, pattern) => {
    expect(turnNoticeText(result, cancelled)).toMatch(pattern);
  });

  it("returns null for an answer result (answers render as cards, never notices)", () => {
    expect(turnNoticeText({ kind: "answer", data: ANSWER_PAYLOAD as unknown as AnswerEventData }, false)).toBeNull();
    expect(turnNoticeText({ kind: "refusal", data: REFUSAL_PAYLOAD as never, reason: "r" }, false)).toBeNull();
  });
});

// --- ChatPage scripted SSE flows -----------------------------------------------------

describe("ChatPage — scripted SSE", () => {
  it("streams stages in order and shows the answer only after the terminal event", async () => {
    const mock = await renderChat();
    await ask("What is the Recall@8 target?");
    await flush();

    // pending: status line up, question visible, NO answer anywhere yet
    expect(screen.getByTestId("status-line")).toBeTruthy();
    expect(screen.getByTestId("turn-question").textContent).toContain("Recall@8 target");
    expect(screen.queryByTestId("answer-card")).toBeNull();

    const stream = mock.chat();
    for (const stage of STAGE_CHUNKS) {
      await act(async () => {
        stream.push(sseFrame(stage, { trace_id: TRACE, stage }));
      });
      await flush();
      expect(screen.getByTestId("status-line").textContent).toContain(stageLabel(stage));
      expect(screen.queryByTestId("answer-card")).toBeNull(); // never before terminal
    }

    await act(async () => {
      stream.push(sseFrame("answer", ANSWER_PAYLOAD));
      stream.close();
    });
    await waitFor(() => expect(screen.getByTestId("answer-card")).toBeTruthy());
    expect(screen.getByTestId("answer-summary").textContent).toContain("Recall@8 target is 0.90");
    expect(screen.getByTestId("source-item")).toBeTruthy();
    // question stays visible after the answer
    expect(screen.getByTestId("turn-question").textContent).toContain("Recall@8 target");
    // status line retired once the turn settles
    expect(screen.queryByTestId("status-line")).toBeNull();
  });

  it("renders a refusal honestly with its reason and no answer", async () => {
    const mock = await renderChat();
    await ask("Tell me secrets");
    await flush();
    const stream = mock.chat();
    await act(async () => {
      stream.push(sseFrame("refusal", REFUSAL_PAYLOAD));
      stream.close();
    });
    await waitFor(() => expect(screen.getByTestId("turn-notice")).toBeTruthy());
    expect(screen.getByTestId("turn-notice").textContent).toContain(REFUSAL_PAYLOAD.reason);
    expect(screen.queryByTestId("answer-card")).toBeNull();
  });

  it("renders a pipeline failure with the error code and offers retry", async () => {
    const mock = await renderChat();
    await ask("Why did indexing fail?");
    await flush();
    const stream = mock.chat();
    await act(async () => {
      stream.push(
        sseFrame("failure", { trace_id: TRACE, error: "retrieval_error: qdrant unreachable", message_id: null }),
      );
      stream.close();
    });
    await waitFor(() => expect(screen.getByTestId("turn-error")).toBeTruthy());
    expect(screen.getByTestId("turn-error").textContent).toContain("retrieval_error: qdrant unreachable");

    // retry re-asks the same question in a fresh turn
    fireEvent.click(screen.getByTestId("retry-button"));
    await flush();
    expect(screen.getAllByTestId("status-line").length).toBeGreaterThanOrEqual(1);
    const second = mock.chat();
    await act(async () => {
      second.push(sseFrame("answer", ANSWER_PAYLOAD));
      second.close();
    });
    await waitFor(() => expect(screen.getAllByTestId("answer-card").length).toBe(1));
  });

  it("reports a mid-stream disconnect as lost connection, never an answer", async () => {
    const mock = await renderChat();
    await ask("Half-stream question");
    await flush();
    const stream = mock.chat();
    await act(async () => {
      stream.push(sseFrame("retrieving", { trace_id: TRACE, stage: "retrieving" }));
      stream.fail(); // mid-stream transport drop (not an abort)
    });
    await waitFor(() => expect(screen.getByTestId("turn-error")).toBeTruthy());
    expect(screen.getByTestId("turn-error").textContent).toMatch(/lost|connection/i);
    expect(screen.queryByTestId("answer-card")).toBeNull();
  });

  it("cancel stops the turn and says no answer was produced", async () => {
    const mock = await renderChat();
    await ask("Cancel me");
    await flush();
    const stream = mock.chat();
    await act(async () => {
      stream.push(sseFrame("rewriting", { trace_id: TRACE, stage: "rewriting" }));
    });
    await flush();
    fireEvent.click(screen.getByTestId("cancel-button"));
    await waitFor(() => expect(screen.getByTestId("turn-notice")).toBeTruthy());
    expect(screen.getByTestId("turn-notice").textContent).toMatch(/cancel/i);
    expect(screen.queryByTestId("answer-card")).toBeNull();
    // the turn is usable again: cancel gone, question box re-enabled
    await waitFor(() => expect(screen.queryByTestId("cancel-button")).toBeNull());
    expect((screen.getByTestId("question-input") as HTMLTextAreaElement).disabled).toBe(false);
  });

  it("a stream that ends without a terminal event is never an answer", async () => {
    const mock = await renderChat();
    await ask("Ghost stream");
    await flush();
    const stream = mock.chat();
    await act(async () => {
      stream.push(sseFrame("rewriting", { trace_id: TRACE, stage: "rewriting" }));
      stream.close();
    });
    await waitFor(() => expect(screen.getByTestId("turn-error")).toBeTruthy());
    expect(screen.getByTestId("turn-error").textContent).toMatch(/ended/i);
    expect(screen.queryByTestId("answer-card")).toBeNull();
  });

  it("a malformed frame is surfaced but a later valid answer still renders", async () => {
    const mock = await renderChat();
    await ask("Corrupt frame question");
    await flush();
    const stream = mock.chat();
    await act(async () => {
      stream.push("event: corrupt\ndata: {oops not json}\n\n");
      stream.push(sseFrame("answer", ANSWER_PAYLOAD));
      stream.close();
    });
    await waitFor(() => expect(screen.getByTestId("answer-card")).toBeTruthy());
  });

  it("checked documents are sent as doc_ids; none checked means whole collection", async () => {
    const chatBodies: unknown[] = [];
    const mock = await renderChat({ chatBodies });
    await ask("Everything");
    await flush();
    mock.chat().close();
    await flush();

    fireEvent.click(screen.getByTestId("doc-check-11"));
    await ask("Scoped");
    await flush();
    mock.chat().close();
    await flush();

    expect(chatBodies).toHaveLength(2);
    expect(chatBodies[0]).toMatchObject({ collection_id: 1, conversation_id: 7, question: "Everything", doc_ids: null });
    expect(chatBodies[1]).toMatchObject({ collection_id: 1, conversation_id: 7, question: "Scoped", doc_ids: [11] });
  });
});

// --- persisted history ------------------------------------------------------------------

describe("ChatPage — history", () => {
  it("re-renders persisted answers and refusals from stored messages", async () => {
    const messages: Message[] = [
      {
        id: 1,
        role: "user",
        content: "What is the Recall@8 target?",
        rewritten_query: null,
        answer_json: null,
        verifier_json: null,
        trace_json: null,
        created_at: null,
      },
      {
        id: 2,
        role: "assistant",
        content: "The Recall@8 target is 0.90.",
        rewritten_query: null,
        answer_json: {
          outcome: "answer",
          summary: "Recall@8 target is 0.90.",
          paragraphs: ANSWER_PAYLOAD.paragraphs,
          citations: ANSWER_PAYLOAD.citations,
        },
        verifier_json: null,
        trace_json: null,
        created_at: null,
      },
      {
        id: 3,
        role: "user",
        content: "Something unanswerable",
        rewritten_query: null,
        answer_json: null,
        verifier_json: null,
        trace_json: null,
        created_at: null,
      },
      {
        id: 4,
        role: "assistant",
        content: "The verified context does not support a grounded answer.",
        rewritten_query: null,
        answer_json: null,
        verifier_json: null,
        trace_json: null,
        created_at: null,
      },
    ];
    await renderChat({ messages });
    await waitFor(() => expect(screen.getByTestId("history-list")).toBeTruthy());
    const history = screen.getByTestId("history-list");
    expect(history.textContent).toContain("What is the Recall@8 target?");
    expect(history.textContent).toContain("Recall@8 target is 0.90.");
    expect(history.textContent).toContain("does not support a grounded answer");
    expect(screen.getAllByTestId("answer-card").length).toBeGreaterThanOrEqual(1);
  });
});