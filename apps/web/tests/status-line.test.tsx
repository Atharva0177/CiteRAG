// @vitest-environment jsdom
/**
 * P6-T01: component tests for the chat status line — every chat state from
 * the deterministic fixtures renders truthful accessible text. SSE never
 * fabricates an answer: stream-ended/disconnected states say so.
 */
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { StatusLine, statusLineText, type ChatUiState } from "../components/chat/status-line";
import {
  ANSWER_PAYLOAD,
  FAILURE_PAYLOAD,
  REFUSAL_PAYLOAD,
  TRACE,
} from "./fixtures/api-mocks";
import { STATUS_STAGES } from "../lib/sse";

afterEach(cleanup);

describe("statusLineText — every chat state", () => {
  it("renders idle", () => {
    expect(statusLineText({ kind: "idle" })).toMatch(/ask a question/i);
  });

  it.each(STATUS_STAGES)("renders stage %s", (stage) => {
    const text = statusLineText({ kind: "stage", stage });
    expect(text.length).toBeGreaterThan(0);
    expect(text).not.toMatch(/answer ready/i);
  });

  it("renders the answer state only as 'ready', never the tokens", () => {
    const text = statusLineText({ kind: "answer", summary: ANSWER_PAYLOAD.summary });
    expect(text).toMatch(/verified answer ready/i);
    expect(text).not.toContain(ANSWER_PAYLOAD.summary);
  });

  it("renders refusal with its reason", () => {
    const text = statusLineText({ kind: "refusal", reason: REFUSAL_PAYLOAD.reason });
    expect(text).toContain(REFUSAL_PAYLOAD.reason);
  });

  it("renders failure with its error", () => {
    const text = statusLineText({ kind: "failure", error: FAILURE_PAYLOAD.error });
    expect(text).toContain(FAILURE_PAYLOAD.error);
  });

  it("renders stream-ended as an honest non-answer", () => {
    const text = statusLineText({ kind: "stream-ended" });
    expect(text).toMatch(/ended before/i);
    expect(text).toMatch(/nothing was answered/i);
  });

  it("renders disconnected honestly", () => {
    expect(statusLineText({ kind: "disconnected" })).toMatch(/not answered/i);
  });

  it("renders http-error and transport-failure", () => {
    expect(statusLineText({ kind: "http-error", status: 404 })).toMatch(/404/);
    expect(statusLineText({ kind: "transport-failure", error: "network down" })).toContain("network down");
  });

  it("exposes the line as an assertive-free polite live region", () => {
    // P6-T03: the component takes stage progress; every mapped state still
    // renders through the same polite live region.
    const props = [
      { completed: [], stage: null },
      { completed: [], stage: "verifying" as const },
      { completed: [...STATUS_STAGES], stage: null },
    ];
    for (const p of props) {
      const { unmount } = render(<StatusLine completed={p.completed} stage={p.stage} />);
      const line = screen.getByTestId("status-line");
      expect(line.getAttribute("aria-live")).toBe("polite");
      expect(line.getAttribute("role")).toBe("status");
      unmount();
    }
    // every ChatUiState still maps to truthful text
    const states: ChatUiState[] = [
      { kind: "idle" },
      { kind: "stage", stage: "verifying" },
      { kind: "answer", summary: "s" },
      { kind: "refusal", reason: "r" },
      { kind: "failure", error: "e" },
      { kind: "stream-ended" },
      { kind: "disconnected" },
    ];
    for (const state of states) {
      expect(statusLineText(state).length).toBeGreaterThan(0);
    }
  });

  it("carries the trace id through fixtures (parity with the wire)", () => {
    expect(TRACE).toBeTruthy();
    expect(ANSWER_PAYLOAD.message_id).toBeTypeOf("number");
  });
});