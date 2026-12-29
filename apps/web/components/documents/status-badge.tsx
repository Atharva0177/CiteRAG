"use client";

/**
 * P6-T02: the seven ingestion states (FR-ING-7 / D-F09 DocumentState) with
 * human labels and terminality. Pure functions are unit-tested without DOM.
 */

import { DOCUMENT_STATES, type DocumentState } from "@/lib/types";

export const STATUS_LABELS: Record<DocumentState, string> = {
  queued: "Queued",
  rendering: "Rendering",
  parsing: "Parsing",
  chunking: "Chunking",
  embedding: "Embedding",
  indexed: "Indexed",
  failed: "Failed",
};

export function statusLabel(state: string): string {
  return (STATUS_LABELS as Record<string, string>)[state] ?? state;
}

/** Terminal states stop polling: `indexed` is done, `failed` needs a human. */
export function isTerminalState(state: string): boolean {
  return state === "indexed" || state === "failed";
}

export function isKnownState(state: string): state is DocumentState {
  return (DOCUMENT_STATES as readonly string[]).includes(state);
}

export function StatusBadge({ state }: { state: string }) {
  return (
    <span className="status-badge" data-testid="status-badge" data-state={state}>
      {statusLabel(state)}
    </span>
  );
}