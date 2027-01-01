"use client";

/**
 * P6-T04: one numbered inline citation chip (FR-UI-4). The number matches
 * the numbered source entry in the answer card's Sources list exactly.
 * A lone citation activates directly; a sentence with multiple citations
 * opens the chooser instead (aria-haspopup/expanded).
 */

import type { CitationResolution } from "@/lib/types";

/** Stable identity of a resolved citation across an answer. */
export function citationKey(claimIndex: number, citation: CitationResolution): string {
  return `${claimIndex}:${citation.chunk_id}`;
}

export interface CitationChipProps {
  /** 1-based number shared with the matching source entry. */
  number: number;
  citation: CitationResolution;
  claimIndex: number;
  selected: boolean;
  /** True when the sentence carries more than one citation. */
  hasSiblings: boolean;
  chooserOpen: boolean;
  /** Fires with the clicked button so the caller can return focus to it. */
  onActivate: (button: HTMLButtonElement) => void;
}

export function CitationChip({
  number,
  citation,
  selected,
  hasSiblings,
  chooserOpen,
  onActivate,
}: CitationChipProps) {
  const label =
    `Citation ${number}, document ${citation.document_id ?? "?"}, ` +
    `page ${citation.page_number ?? "?"}` +
    (hasSiblings ? ", choose among multiple sources" : "");
  return (
    <button
      type="button"
      data-testid="citation-chip"
      data-citation-number={number}
      data-chunk-id={citation.chunk_id}
      data-selected={selected ? "true" : undefined}
      aria-label={label}
      aria-haspopup={hasSiblings ? "listbox" : undefined}
      aria-expanded={hasSiblings ? chooserOpen ? "true" : "false" : undefined}
      aria-current={selected ? "true" : undefined}
      onClick={(event) => onActivate(event.currentTarget)}
    >
      [{number}]
    </button>
  );
}