"use client";

/**
 * P6-T03: the verified answer layout (FR-UI-2/3, D-F07) — short summary,
 * detailed explanation paragraphs, and numbered sources. Claim sentences
 * carry a stable claim index (position among claim sentences in the whole
 * answer, in wire order) so citation chips (T04) and sources keep a stable
 * claim↔citation association. Each source lists document, page, the verbatim
 * quote, and the verifier's verdict state. This card ONLY renders from a
 * terminal `answer` event (or a persisted `answer_json`) — never mid-stream.
 */

import type { AnswerEventData, AnswerSentence, CitationResolution } from "@/lib/types";

const VERDICT_LABELS: Record<string, string> = {
  supported: "Supported",
  unsupported: "Unsupported",
  partial: "Partially supported",
  removed: "Removed",
};

/** Known verdicts get a label; unknown ones pass through instead of hiding. */
export function verdictLabel(verdict: string): string {
  return VERDICT_LABELS[verdict] ?? verdict;
}

export interface AnswerCardProps {
  data: AnswerEventData;
}

export function AnswerCard({ data }: AnswerCardProps) {
  // Stable claim indexing across the whole answer, in wire order.
  let claimIndex = -1;
  const paragraphs = data.paragraphs.map((paragraph: AnswerSentence[]) =>
    paragraph.map((sentence, si) => {
      if (sentence.type !== "claim") {
        return <span key={si}>{sentence.text} </span>;
      }
      claimIndex += 1;
      return (
        <span key={si} data-testid="claim-sentence" data-claim-index={claimIndex}>
          {sentence.text}{" "}
        </span>
      );
    }),
  );

  return (
    <article data-testid="answer-card" data-message-id={data.message_id}>
      <p data-testid="answer-summary">{data.summary}</p>
      {paragraphs.map((sentenceNodes, pi) => (
        <p key={pi} data-testid="answer-paragraph">
          {sentenceNodes}
        </p>
      ))}
      {data.citations.length > 0 && (
        <section aria-label="Sources" data-testid="answer-sources">
          <h3>Sources</h3>
          <ol>
            {data.citations.map((citation: CitationResolution, i) => (
              <li key={i} data-testid="source-item" data-verdict={citation.verdict}>
                <span data-testid="source-verdict">{verdictLabel(citation.verdict)}</span>{" — "}
                Document {citation.document_id ?? "?"}, page {citation.page_number ?? "?"}
                {citation.quote !== null && citation.quote.length > 0 && (
                  <blockquote data-testid="source-quote">“{citation.quote}”</blockquote>
                )}
                <span> supports claim {citation.claim_index}</span>
              </li>
            ))}
          </ol>
        </section>
      )}
    </article>
  );
}