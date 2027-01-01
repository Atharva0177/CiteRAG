"use client";

/**
 * P6-T03: live turns of the current conversation. A pending turn keeps the
 * original question visible above the status line; a settled turn renders
 * exactly one of: the AnswerCard (terminal `answer` event only), a refusal
 * notice, or an honest error notice with retry. The list never shows answer
 * content before the terminal event — mid-stream the only thing rendered is
 * stage progress.
 */

import { AnswerCard } from "@/components/answer/answer-card";
import { StatusLine } from "@/components/chat/status-line";
import { TurnNotice, turnNoticeText } from "@/components/chat/turn-notice";
import type { ChatStreamResult, StatusStage } from "@/lib/sse";
import type { CitationResolution } from "@/lib/types";

export interface ChatTurn {
  id: number;
  question: string;
  phase: "pending" | "settled";
  completed: StatusStage[];
  stage: StatusStage | null;
  cancelled: boolean;
  result: ChatStreamResult | null;
}

export interface MessageListProps {
  turns: ChatTurn[];
  onRetry: (question: string) => void;
  /** P6-T05: opens the pdf.js viewer for a cited document region. */
  onOpenCitation?: (citation: CitationResolution, claimIndex: number) => void;
}

export function MessageList({ turns, onRetry, onOpenCitation }: MessageListProps) {
  if (turns.length === 0) return null;
  return (
    <ol data-testid="message-list" aria-label="Current conversation turns">
      {turns.map((turn) => (
        <li key={turn.id} data-testid="turn" data-phase={turn.phase}>
          <p data-testid="turn-question">{turn.question}</p>
          {turn.phase === "pending" ? (
            <StatusLine completed={turn.completed} stage={turn.stage} />
          ) : turn.result?.kind === "answer" ? (
            <AnswerCard data={turn.result.data} onOpenCitation={onOpenCitation} />
          ) : turn.result?.kind === "refusal" ? (
            <TurnNotice variant="notice" text={`Refused: ${turn.result.reason}`} />
          ) : turn.result !== null ? (
            <TurnNotice
              variant={turn.cancelled ? "notice" : "error"}
              text={turnNoticeText(turn.result, turn.cancelled) ?? "The turn did not produce an answer."}
              onRetry={turn.cancelled ? undefined : () => onRetry(turn.question)}
            />
          ) : null}
        </li>
      ))}
    </ol>
  );
}

