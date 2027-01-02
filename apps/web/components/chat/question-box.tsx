"use client";

/**
 * P6-T03: the question box (FR-UI-2). Asking is explicit — trimmed text only,
 * one turn at a time. While a stream is pending, asking is disabled and the
 * user can cancel; cancellation aborts the request and is reported honestly
 * by the turn itself (never as an answer).
 */

import { useState } from "react";

export interface QuestionBoxProps {
  pending: boolean;
  /**
   * P6-T07: false until the page has a conversation to ask into. Asking
   * before that used to fall into handleAsk's guard and silently swallow the
   * question (input cleared, no turn, no request); the button now stays
   * disabled so the question can never be lost without a visible reason.
   */
  ready: boolean;
  onSubmit: (question: string) => void;
  onCancel: () => void;
}

export function QuestionBox({ pending, ready, onSubmit, onCancel }: QuestionBoxProps) {
  const [value, setValue] = useState("");
  const trimmed = value.trim();

  return (
    <form
      data-testid="question-box"
      onSubmit={(e) => {
        e.preventDefault();
        if (pending || !ready || trimmed.length === 0) return;
        onSubmit(trimmed);
        setValue("");
      }}
    >
      <label htmlFor="question-input">Question</label>
      <textarea
        id="question-input"
        data-testid="question-input"
        value={value}
        disabled={pending}
        placeholder="Ask about your documents…"
        onChange={(e) => setValue(e.target.value)}
      />
      <button type="submit" data-testid="ask-button" disabled={pending || !ready || trimmed.length === 0}>
        Ask
      </button>
      {pending && (
        <button type="button" data-testid="cancel-button" onClick={onCancel}>
          Cancel
        </button>
      )}
    </form>
  );
}