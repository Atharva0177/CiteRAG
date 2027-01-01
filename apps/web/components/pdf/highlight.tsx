"use client";

/**
 * P6-T05: one absolutely-positioned overlay rect over the rendered page.
 *
 * The rect is `bbox_pdf × viewport.scale` (D-F04 display space). When the
 * geometry is missing or malformed the component renders nothing — the viewer
 * never draws a wrong box.
 */

import type { ViewportRect } from "@/lib/pdf_geometry";
import type { ResolvedBlock } from "@/lib/types";

export interface BlockOverlayProps {
  block: ResolvedBlock;
  /** Viewport rect in CSS px, or null when the bbox is unusable. */
  rect: ViewportRect | null;
  /** True for the block the opened citation points at. */
  highlighted: boolean;
}

export function BlockOverlay({ block, rect, highlighted }: BlockOverlayProps) {
  if (rect === null) return null;
  const label = highlighted
    ? `Cited region, block ${block.block_id}, page ${block.page_no}`
    : `Block ${block.block_id}, page ${block.page_no}`;
  return (
    <div
      role="img"
      aria-label={label}
      data-testid="block-overlay"
      data-block-id={block.block_id}
      data-page={block.page_no}
      data-highlighted={highlighted ? "true" : "false"}
      style={{
        position: "absolute",
        left: `${rect.left}px`,
        top: `${rect.top}px`,
        width: `${rect.width}px`,
        height: `${rect.height}px`,
        pointerEvents: "none",
        boxSizing: "border-box",
      }}
    />
  );
}