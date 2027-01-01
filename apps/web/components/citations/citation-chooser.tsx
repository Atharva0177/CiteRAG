"use client";

/**
 * P6-T04: accessible chooser for a sentence with multiple citations
 * (FR-UI-4, D-F08). A WAI-ARIA listbox: focus moves to it on open, arrow
 * keys / Home / End move the active option, Enter or Space chooses it,
 * Escape closes without choosing. The chosen citation's key is handed
 * upward and persists (viewer navigation, T05).
 */

import { useEffect, useRef, useState } from "react";

import type { CitationResolution } from "@/lib/types";

export interface CitationChooserEntry {
  /** 1-based number shared with the matching source entry and chip. */
  number: number;
  citation: CitationResolution;
}

export interface CitationChooserProps {
  claimIndex: number;
  entries: CitationChooserEntry[];
  /** Key of the currently selected citation, if any. */
  selectedKey: string | null;
  keyOf: (entry: CitationChooserEntry) => string;
  onChoose: (citation: CitationResolution) => void;
  onClose: () => void;
}

export function CitationChooser({
  claimIndex,
  entries,
  selectedKey,
  keyOf,
  onChoose,
  onClose,
}: CitationChooserProps) {
  const listRef = useRef<HTMLSpanElement>(null);
  const initialActive = entries.findIndex(
    (entry) => selectedKey !== null && keyOf(entry) === selectedKey,
  );
  const [active, setActive] = useState(initialActive >= 0 ? initialActive : 0);

  // Focus the listbox when it opens so keyboard users land on it. The
  // chooser's lifetime is one open/close cycle, so this is mount-only.
  useEffect(() => {
    listRef.current?.focus();
  }, []);

  const optionId = (index: number) => `citation-option-${claimIndex}-${index}`;

  function handleKeyDown(event: React.KeyboardEvent<HTMLSpanElement>) {
    switch (event.key) {
      case "ArrowDown":
        event.preventDefault();
        setActive((current) => Math.min(current + 1, entries.length - 1));
        break;
      case "ArrowUp":
        event.preventDefault();
        setActive((current) => Math.max(current - 1, 0));
        break;
      case "Home":
        event.preventDefault();
        setActive(0);
        break;
      case "End":
        event.preventDefault();
        setActive(entries.length - 1);
        break;
      case "Enter":
      case " ":
        event.preventDefault();
        onChoose(entries[active].citation);
        break;
      case "Escape":
        event.preventDefault();
        onClose();
        break;
      default:
        break;
    }
  }

  return (
    <span
      ref={listRef}
      role="listbox"
      tabIndex={0}
      data-testid="citation-chooser"
      aria-label={`Choose a citation for claim ${claimIndex}`}
      aria-activedescendant={optionId(active)}
      onKeyDown={handleKeyDown}
    >
      {entries.map((entry, index) => (
        <span
          key={entry.citation.chunk_id}
          id={optionId(index)}
          role="option"
          aria-selected={
            selectedKey !== null && keyOf(entry) === selectedKey ? "true" : "false"
          }
        >
          Source {entry.number} — Document {entry.citation.document_id ?? "?"}, page{" "}
          {entry.citation.page_number ?? "?"}, chunk {entry.citation.chunk_id}
        </span>
      ))}
    </span>
  );
}