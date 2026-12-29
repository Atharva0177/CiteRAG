"use client";

import type { StatusStage } from "../../lib/sse";

/**
 * P6-T01: chat status line (FR-UI-2/5) — the accessible live region T03
 * drives from SSE events. Pure state→text mapping so every chat state is
 * unit-testable offline with the deterministic fixtures in
 * tests/fixtures/api-mocks.ts.
 */
export type ChatUiState =
  | { kind: "idle" }
  | { kind: "stage"; stage: StatusStage }
  | { kind: "answer"; summary: string }
  | { kind: "refusal"; reason: string }
  | { kind: "failure"; error: string }
  | { kind: "stream-ended" }
  | { kind: "disconnected" }
  | { kind: "http-error"; status: number }
  | { kind: "transport-failure"; error: string };

const STAGE_TEXT: Record<StatusStage, string> = {
  rewriting: "Rewriting the question…",
  retrieving: "Retrieving passages…",
  reranking: "Reranking candidates…",
  answering: "Drafting a grounded answer…",
  verifying: "Verifying claims against sources…",
};

export function statusLineText(state: ChatUiState): string {
  switch (state.kind) {
    case "idle":
      return "Ask a question about your collection.";
    case "stage":
      return STAGE_TEXT[state.stage];
    case "answer":
      return "Verified answer ready.";
    case "refusal":
      return `Refused: ${state.reason}`;
    case "failure":
      return `The pipeline failed honestly: ${state.error}`;
    case "stream-ended":
      return "The stream ended before a verified answer arrived. Nothing was answered.";
    case "disconnected":
      return "Connection lost. The question was not answered.";
    case "http-error":
      return `The server rejected the request (HTTP ${state.status}).`;
    case "transport-failure":
      return `Could not reach the server: ${state.error}`;
  }
}

export function StatusLine({ state }: { state: ChatUiState }) {
  return (
    <p role="status" aria-live="polite" data-testid="status-line">
      {statusLineText(state)}
    </p>
  );
}