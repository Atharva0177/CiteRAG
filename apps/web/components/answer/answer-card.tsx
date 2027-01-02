"use client";

/**
 * P6-T03/P6-T04: the verified answer layout (FR-UI-2/3/4/5, D-F07/D-F08) —
 * short summary, detailed explanation paragraphs, numbered sources, and
 * numbered inline citation chips. Claim sentences carry a stable claim
 * index (wire `claim_index`, or wire-order counting as a fallback for
 * answers persisted before the field existed) so chips and sources keep a
 * stable claim↔citation association.
 *
 * Removed/unsupported claims are hidden from the normal answer presentation
 * (D-F08). The wire never sends them in an `answer` event — the backend
 * removal policy strips them first — so this is a defensive second layer:
 * a stale persisted `answer_json` can never surface a removed claim, its
 * chips, or its source entry, and remaining numbers stay contiguous (no
 * orphan chips). Refusals and failures never reach this card at all.
 *
 * This card ONLY renders from a terminal `answer` event (or a persisted
 * `answer_json`) — never mid-stream.
 */

import { useState } from "react";

import { ClaimSentence } from "@/components/answer/claim";
import type { CitationChooserEntry } from "@/components/citations/citation-chooser";
import { citationKey } from "@/components/citations/citation-chip";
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

/** Verdicts the removal policy strips from display (D-F08, fail-closed). */
const REMOVED_VERDICTS = new Set(["removed", "unsupported"]);

export interface AnswerCardProps {
  data: AnswerEventData;
  /**
   * Fires when a citation is opened (lone chip click, or chooser selection).
   * P6-T05 wires this to the pdf.js viewer; until then the selection
   * persists in this card so viewer navigation keeps it stable.
   */
  onOpenCitation?: (citation: CitationResolution, claimIndex: number) => void;
}

export function AnswerCard({ data, onOpenCitation }: AnswerCardProps) {
  const [selectedKey, setSelectedKey] = useState<string | null>(null);

  // Displayed citations only — removed/unsupported verdicts are hidden.
  const displayCitations = data.citations.filter((citation) => !REMOVED_VERDICTS.has(citation.verdict));
  const numberByKey = new Map<CitationResolution, number>();
  displayCitations.forEach((citation, index) => numberByKey.set(citation, index + 1));

  // Claim indices that carried citations on the wire, before filtering: a
  // claim whose group existed but emptied out was fully removed → hide it.
  const wireClaimIndices = new Set(data.citations.map((citation) => citation.claim_index));

  const entriesByClaim = new Map<number, CitationChooserEntry[]>();
  for (const citation of displayCitations) {
    const list = entriesByClaim.get(citation.claim_index) ?? [];
    list.push({ number: numberByKey.get(citation) ?? 0, citation });
    entriesByClaim.set(citation.claim_index, list);
  }

  // Stable claim indexing fallback (answers persisted before `claim_index`).
  let fallbackClaimIndex = -1;
  const paragraphs = data.paragraphs.map((paragraph: AnswerSentence[]) =>
    paragraph.map((sentence, si) => {
      if (sentence.type !== "claim") {
        return <span key={si}>{sentence.text} </span>;
      }
      const claimIndex =
        typeof sentence.claim_index === "number" ? sentence.claim_index : ++fallbackClaimIndex;
      const entries = entriesByClaim.get(claimIndex) ?? [];
      if (entries.length === 0 && wireClaimIndices.has(claimIndex)) {
        // Every citation for this claim was removed — hide the claim.
        return null;
      }
      return (
        <ClaimSentence
          key={si}
          sentence={sentence}
          claimIndex={claimIndex}
          entries={entries}
          selectedKey={selectedKey}
          onOpenCitation={(citation, ci) => {
            setSelectedKey(citationKey(ci, citation));
            onOpenCitation?.(citation, ci);
          }}
        />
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
      {displayCitations.length > 0 && (
        <section aria-label="Sources" data-testid="answer-sources">
          <h3>Sources</h3>
          <ol>
            {displayCitations.map((citation: CitationResolution, i) => (
              <li
                key={citationKey(citation.claim_index, citation)}
                data-testid="source-item"
                data-source-number={i + 1}
                data-verdict={citation.verdict}
              >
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