"use client";

/**
 * P6-T03: honest non-answer notices (FR-UI-2/5, D-F07/D-F08). Every way a
 * turn can fail to produce a verified answer gets truthful text — pipeline
 * failure, an honest stream end, a lost connection, an explicit cancel, a
 * transport failure, or an HTTP rejection — plus a retry path. Refusals and
 * cancellations are notices; everything else that can be retried is an alert
 * with a Retry button. None of these ever render answer content.
 */

import type { ChatStreamResult } from "@/lib/sse";

/**
 * Text for a settled non-answer result, or null for results that render as
 * cards instead (answer, refusal). `cancelled` distinguishes a user cancel
 * from a network drop.
 */
export function turnNoticeText(result: ChatStreamResult, cancelled: boolean): string | null {
  switch (result.kind) {
    case "answer":
    case "refusal":
      return null;
    case "failure":
      return `The pipeline failed honestly: ${result.error}. No answer was produced.`;
    case "stream-ended":
      return "The stream ended before a verified answer arrived. Nothing was answered — you can retry.";
    case "disconnected":
      return cancelled
        ? "Cancelled — no answer was produced."
        : "Connection lost mid-stream. The question was not answered.";
    case "transport-failure":
      return `Could not reach the server: ${result.error}`;
    case "http-error":
      return `The server rejected the request (HTTP ${result.status}): ${result.detail}`;
  }
}

export interface TurnNoticeProps {
  variant: "notice" | "error";
  text: string;
  /** Present only for the error variant — retry re-asks the same question. */
  onRetry?: () => void;
}

export function TurnNotice({ variant, text, onRetry }: TurnNoticeProps) {
  return (
    <p
      data-testid={variant === "error" ? "turn-error" : "turn-notice"}
      role={variant === "error" ? "alert" : "status"}
    >
      {text}{" "}
      {onRetry !== undefined && (
        <button type="button" data-testid="retry-button" onClick={onRetry}>
          Retry
        </button>
      )}
    </p>
  );
}