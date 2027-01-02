"use client";

/**
 * P6-T04: one claim sentence — text, the visible partial badge (FR-UI-5),
 * numbered inline citation chips, and the multi-citation chooser (FR-UI-4).
 * Rendered by the answer card only for claims that survived verification;
 * a claim whose citations were all removed is hidden by the card itself.
 */

import { useRef, useState } from "react";

import { CitationChooser, type CitationChooserEntry } from "@/components/citations/citation-chooser";
import { CitationChip, citationKey } from "@/components/citations/citation-chip";
import type { AnswerSentence, CitationResolution } from "@/lib/types";

export interface ClaimSentenceProps {
  sentence: AnswerSentence;
  /** Document-order claim index (wire `claim_index`, or the wire-order fallback). */
  claimIndex: number;
  /** Displayed citations for this claim, already numbered (never removed ones). */
  entries: CitationChooserEntry[];
  /** Key of the selected citation across the whole answer, if any. */
  selectedKey: string | null;
  onOpenCitation: (citation: CitationResolution, claimIndex: number) => void;
}

export function ClaimSentence({
  sentence,
  claimIndex,
  entries,
  selectedKey,
  onOpenCitation,
}: ClaimSentenceProps) {
  const [chooserOpen, setChooserOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const hasSiblings = entries.length > 1;
  // Badge from the wire `badge` field; fall back to the citation verdict for
  // persisted answers written before the field existed.
  const partial =
    sentence.badge === "partial" || entries.some((entry) => entry.citation.verdict === "partial");

  function closeChooser() {
    setChooserOpen(false);
    triggerRef.current?.focus();
  }

  function handleActivate(button: HTMLButtonElement, entry: CitationChooserEntry) {
    if (!hasSiblings) {
      onOpenCitation(entry.citation, claimIndex);
      return;
    }
    triggerRef.current = button;
    setChooserOpen((open) => !open);
  }

  return (
    <span data-testid="claim-sentence" data-claim-index={claimIndex}>
      {sentence.text}
      {partial && (
        <>
          {" "}
          <span data-testid="partial-badge" role="note">
            Partially supported
          </span>
        </>
      )}{" "}
      {entries.map((entry) => (
        <CitationChip
          key={entry.citation.chunk_id}
          number={entry.number}
          citation={entry.citation}
          claimIndex={claimIndex}
          selected={selectedKey === citationKey(claimIndex, entry.citation)}
          hasSiblings={hasSiblings}
          chooserOpen={chooserOpen}
          onActivate={(button) => handleActivate(button, entry)}
        />
      ))}
      {chooserOpen && hasSiblings && (
        <CitationChooser
          claimIndex={claimIndex}
          entries={entries}
          selectedKey={selectedKey}
          keyOf={(entry) => citationKey(claimIndex, entry.citation)}
          onChoose={(citation) => {
            closeChooser();
            onOpenCitation(citation, claimIndex);
          }}
          onClose={closeChooser}
        />
      )}{" "}
    </span>
  );
}