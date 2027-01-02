"use client";

/**
 * P6-T03: persisted conversation history (PRD §8 audit columns). Messages
 * come from GET /conversations/{id}/messages: user rows keep the ORIGINAL
 * question (plus the standalone rewrite when it differs), and assistant rows
 * re-render through the same AnswerCard when `answer_json.outcome ===
 * "answer"` — refusals/failures persisted as plain content render as honest
 * notices. No answer content is ever reconstructed from anything else.
 */

import { AnswerCard } from "@/components/answer/answer-card";
import type { AnswerEventData, AnswerSentence, CitationResolution, Message } from "@/lib/types";

/** Strict parse: only a well-formed stored answer becomes a card. */
export function parseStoredAnswer(
  answerJson: unknown,
  messageId: number,
): AnswerEventData | null {
  if (typeof answerJson !== "object" || answerJson === null) return null;
  const value = answerJson as {
    outcome?: unknown;
    summary?: unknown;
    paragraphs?: unknown;
    citations?: unknown;
  };
  if (value.outcome !== "answer") return null;
  if (typeof value.summary !== "string") return null;
  if (!Array.isArray(value.paragraphs) || !Array.isArray(value.citations)) return null;
  return {
    trace_id: "",
    message_id: messageId,
    summary: value.summary,
    paragraphs: value.paragraphs as AnswerSentence[][],
    citations: value.citations as CitationResolution[],
  };
}

export interface HistoryListProps {
  messages: Message[];
}

export function HistoryList({ messages }: HistoryListProps) {
  return (
    <section aria-label="Conversation history" data-testid="history-list">
      <h2>History</h2>
      {messages.length === 0 ? (
        <p>No earlier questions in this conversation.</p>
      ) : (
        <ol>
          {messages.map((message) =>
            message.role === "user" ? (
              <li key={message.id} data-testid="history-question">
                <p data-testid="turn-question">{message.content}</p>
                {message.rewritten_query !== null &&
                  message.rewritten_query !== message.content && (
                    <p title="Rewritten standalone query" data-testid="history-rewrite">
                      ↳ {message.rewritten_query}
                    </p>
                  )}
              </li>
            ) : (
              <li key={message.id} data-testid="history-answer">
                {(() => {
                  const stored = parseStoredAnswer(message.answer_json, message.id);
                  return stored !== null ? (
                    <AnswerCard data={stored} />
                  ) : (
                    <p role="status" data-testid="history-notice">
                      {message.content}
                    </p>
                  );
                })()}
              </li>
            ),
          )}
        </ol>
      )}
    </section>
  );
}