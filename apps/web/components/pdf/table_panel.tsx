"use client";

/**
 * P6-T06: sanitized table side panel beside the highlighted PDF page
 * (FR-UI-6, D-F05).
 *
 * - one section per stored table block on the current page — row-split
 *   chunks repeat their header, so each self-contained part keeps its own
 *   alignment instead of being merged;
 * - every fragment passes the strict allowlist sanitizer first; when no
 *   table structure survives, the panel falls back to flattened text
 *   (honest, never a wrong or unsafe render);
 * - P6-T07/UC2: table blocks parsed without structured HTML (html is NULL —
 *   the case corpus-wide for the frozen gold documents) fall back to the
 *   stored block text, so the panel stays honest instead of silently empty;
 *   narrative blocks in the same chunk never use this fallback;
 * - wide tables scroll horizontally; the verbatim quote and page/block
 *   context stay visible beside the table.
 */

import { sanitizeTableHtml, tablePlainText } from "@/lib/sanitize_html";
import type { ResolvedBlock } from "@/lib/types";

export interface TablePanelProps {
  /** Resolved blocks of the cited chunk (may span pages). */
  blocks: ResolvedBlock[];
  /** Page currently shown in the viewer — the panel follows it. */
  currentPage: number;
  /** Verbatim quote of the cited claim, shown beside the table. */
  quote: string | null;
  onClose?: () => void;
}

export function TablePanel({ blocks, currentPage, quote, onClose }: TablePanelProps) {
  const sections = blocks
    .filter((block) => block.page_no === currentPage)
    .map((block) => {
      if (block.html === null) {
        // No stored HTML (the frozen gold corpus was parsed before table
        // HTML extraction): fall back to the block's own text, and only for
        // table blocks — narrative text is not a table render.
        const isTable = block.class.toLowerCase() === "table";
        return {
          block,
          safeHtml: null,
          fallbackText: isTable ? (block.text ?? "").trim() : "",
        };
      }
      return {
        block,
        safeHtml: sanitizeTableHtml(block.html),
        fallbackText: tablePlainText(block.html),
      };
    })
    .filter((section) => section.safeHtml !== null || section.fallbackText !== "");

  if (sections.length === 0) return null;

  return (
    <aside data-testid="table-panel" aria-label="Cited table">
      <div data-testid="table-toolbar">
        {quote !== null && quote !== "" && (
          <p data-testid="table-quote">{quote}</p>
        )}
        {onClose !== undefined && (
          <button type="button" data-testid="table-close" onClick={onClose}>
            Close table
          </button>
        )}
      </div>
      {sections.map(({ block, safeHtml, fallbackText }) => (
        <section
          key={block.block_id}
          {...(safeHtml !== null
            ? {
                "data-testid": "table-block",
                "data-block-id": block.block_id,
                "data-page": block.page_no,
              }
            : {})}
          aria-label={`Table, page ${block.page_no}, block ${block.block_id}`}
        >
          <h3>
            Table · page {block.page_no} · block {block.block_id}
          </h3>
          {safeHtml !== null ? (
            <div
              data-testid="table-scroll"
              style={{ overflowX: "auto", maxWidth: "100%" }}
              // Already allowlist-sanitized: only table structure and
              // validated layout attributes can reach this sink.
              dangerouslySetInnerHTML={{ __html: safeHtml }}
            />
          ) : (
            <p data-testid="table-fallback">{fallbackText}</p>
          )}
        </section>
      ))}
    </aside>
  );
}