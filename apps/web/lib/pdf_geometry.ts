/**
 * P6-T05: pure geometry for PDF block overlays (D-F04 coordinate provenance).
 *
 * Coordinate facts (verified against apps/parse_service/render.py and
 * postprocess.py):
 *
 * - `bbox_pdf` is `[left, top, right, bottom]` in PDF points (72 dpi),
 *   top-left origin.
 * - PyMuPDF's `get_pixmap()` renders pages with `/Rotate` already applied, so
 *   the bbox is in *display space* — rotation and landscape orientation are
 *   folded into the numbers.
 * - The D-F04 render→pdf downscale (`scale_to_pdf = (72 / render_dpi) /
 *   downscale`, per axis) is already folded into `bbox_pdf`, so the rect is
 *   dpi-independent.
 * - pdf.js `page.getViewport({ scale })` reports the same display space
 *   (CSS px = display points × scale, top-left origin, dimensions reflect
 *   `/Rotate` + crop box).
 *
 * ⇒ overlay rect = `bbox_pdf × viewport.scale`. No rotation, landscape, or
 *   dpi math belongs in this module or the UI.
 */

import type { ResolvedBlock } from "@/lib/types";

/** Axis-aligned rectangle in CSS pixels, top-left origin. */
export interface ViewportRect {
  left: number;
  top: number;
  width: number;
  height: number;
}

/** A parsed, normalized bbox in PDF points: [left, top, right, bottom]. */
export type PdfBbox = [number, number, number, number];

/**
 * Validate and normalize a wire `bbox_pdf` value.
 *
 * Returns null for anything that is not four finite numbers, and for
 * degenerate boxes (zero or negative extent on either axis). Swapped axes are
 * normalized rather than trusted, so a wrong box is never drawn.
 */
export function parseBboxPdf(value: unknown): PdfBbox | null {
  if (!Array.isArray(value) || value.length !== 4) return null;
  if (!value.every((n): n is number => typeof n === "number" && Number.isFinite(n))) {
    return null;
  }
  const [a, b, c, d] = value;
  const left = Math.min(a, c);
  const right = Math.max(a, c);
  const top = Math.min(b, d);
  const bottom = Math.max(b, d);
  if (right <= left || bottom <= top) return null;
  return [left, top, right, bottom];
}

/**
 * Map a wire bbox to a viewport rect at the given zoom scale.
 *
 * Returns null when the scale is not a positive finite number or the bbox is
 * malformed/degenerate — the viewer draws no box rather than a wrong box.
 */
export function blockViewportRect(bboxPdf: unknown, scale: number): ViewportRect | null {
  if (!Number.isFinite(scale) || scale <= 0) return null;
  const bbox = parseBboxPdf(bboxPdf);
  if (!bbox) return null;
  const [left, top, right, bottom] = bbox;
  return {
    left: left * scale,
    top: top * scale,
    width: (right - left) * scale,
    height: (bottom - top) * scale,
  };
}

/** Group resolved blocks by page number, preserving wire order within a page. */
export function blocksByPage(blocks: ResolvedBlock[]): Map<number, ResolvedBlock[]> {
  const grouped = new Map<number, ResolvedBlock[]>();
  for (const block of blocks) {
    const list = grouped.get(block.page_no);
    if (list) list.push(block);
    else grouped.set(block.page_no, [block]);
  }
  return grouped;
}