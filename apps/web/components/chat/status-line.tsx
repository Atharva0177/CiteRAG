"use client";

/**
 * P6-T01 → P6-T03: chat status line (FR-UI-2/5) — the accessible live region
 * driven from SSE stage events. T01 shipped the pure state→text mapping
 * (`statusLineText`/`ChatUiState`) over the deterministic fixtures in
 * tests/fixtures/api-mocks.ts; T03 drives the component from real stage
 * progress: completed stages then the stage currently in flight.
 */

import { STATUS_STAGES, type StatusStage } from "../../lib/sse";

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

const STAGE_LABELS: Record<StatusStage, string> = {
  rewriting: "Rewriting",
  retrieving: "Retrieving",
  reranking: "Reranking",
  answering: "Answering",
  verifying: "Verifying",
};

/** Known stages get a short label; unknown ones pass through instead of hiding. */
export function stageLabel(stage: string): string {
  return (STAGE_LABELS as Record<string, string>)[stage] ?? stage;
}

export interface StatusLineProps {
  /** Stages already completed this turn, in wire order. */
  completed: StatusStage[];
  /** The stage currently in flight, or null before the first stage arrives. */
  stage: StatusStage | null;
}

export function StatusLine({ completed, stage }: StatusLineProps) {
  const parts = completed.map((s) => `${stageLabel(s)} ✓`);
  if (stage !== null && !completed.includes(stage)) {
    parts.push(`${stageLabel(stage)}…`);
  }
  const text = parts.length > 0 ? parts.join(" → ") : "Working on your question…";
  return (
    <p role="status" aria-live="polite" data-testid="status-line">
      {text}
    </p>
  );
}

export { STATUS_STAGES };