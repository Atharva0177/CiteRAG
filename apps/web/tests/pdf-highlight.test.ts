/**
 * P6-T05: pure PDF block geometry (D-F04 coordinate provenance).
 *
 * Coordinate facts under test (verified against apps/parse_service/render.py
 * and postprocess.py): bbox_pdf is [left, top, right, bottom] in PDF points,
 * top-left origin, in *display space* — PyMuPDF renders with /Rotate applied
 * and the D-F04 downscale factor is already folded into the px→pt conversion.
 * pdf.js getViewport({scale}) reports the same display space, so the overlay
 * rect is bbox_pdf × scale — no rotation, landscape, or dpi math here.
 */
import { describe, expect, it } from "vitest";

import { blockViewportRect, blocksByPage, parseBboxPdf } from "@/lib/pdf_geometry";
import type { ResolvedBlock } from "@/lib/types";

function block(blockId: number, pageNo: number, bboxPdf: unknown): ResolvedBlock {
  return {
    block_id: blockId,
    page_no: pageNo,
    order_idx: 0,
    class: "text",
    bbox_pdf: bboxPdf,
    bbox_px: null,
    html: null,
    text: null,
  };
}

describe("parseBboxPdf", () => {
  it("accepts a well-formed wire bbox", () => {
    expect(parseBboxPdf([60, 100, 240, 180])).toEqual([60, 100, 240, 180]);
  });

  it("normalizes swapped axes instead of drawing a wrong box", () => {
    expect(parseBboxPdf([240, 100, 60, 180])).toEqual([60, 100, 240, 180]);
    expect(parseBboxPdf([60, 180, 240, 100])).toEqual([60, 100, 240, 180]);
  });

  it("rejects degenerate boxes (zero or negative extent)", () => {
    expect(parseBboxPdf([60, 100, 60, 180])).toBeNull();
    expect(parseBboxPdf([60, 100, 240, 100])).toBeNull();
  });

  it("rejects malformed wire data honestly", () => {
    expect(parseBboxPdf(null)).toBeNull();
    expect(parseBboxPdf("60,100,240,180")).toBeNull();
    expect(parseBboxPdf([60, 100, 240])).toBeNull();
    expect(parseBboxPdf([60, 100, 240, "180"])).toBeNull();
    expect(parseBboxPdf([60, 100, Number.NaN, 180])).toBeNull();
    expect(parseBboxPdf([60, 100, Number.POSITIVE_INFINITY, 180])).toBeNull();
  });
});

describe("blockViewportRect", () => {
  const bbox = [60, 100, 240, 180]; // 180 × 80 pt

  it("scale 1 is the identity in CSS pixels", () => {
    expect(blockViewportRect(bbox, 1)).toEqual({ left: 60, top: 100, width: 180, height: 80 });
  });

  it("zoom scales every edge — portrait and landscape alike", () => {
    expect(blockViewportRect(bbox, 2)).toEqual({ left: 120, top: 200, width: 360, height: 160 });
    expect(blockViewportRect(bbox, 0.5)).toEqual({ left: 30, top: 50, width: 90, height: 40 });
    // A landscape block (wider than tall) scales the same way.
    expect(blockViewportRect([10, 20, 310, 120], 1.25)).toEqual({
      left: 12.5,
      top: 25,
      width: 375,
      height: 125,
    });
  });

  it("is dpi-independent — downscaling happened upstream (D-F04)", () => {
    // The same physical region rendered at 150 dpi or 300 dpi yields the
    // same bbox_pdf (points); the rect therefore never depends on dpi.
    const from150dpi = [60, 100, 240, 180];
    const from300dpi = [60, 100, 240, 180]; // px→pt already folded by the backend
    expect(blockViewportRect(from150dpi, 1.5)).toEqual(blockViewportRect(from300dpi, 1.5));
  });

  it("rejects bad scale or bad geometry — no box rather than a wrong box", () => {
    expect(blockViewportRect(bbox, 0)).toBeNull();
    expect(blockViewportRect(bbox, -1)).toBeNull();
    expect(blockViewportRect(bbox, Number.NaN)).toBeNull();
    expect(blockViewportRect([60, 100, 60, 180], 1)).toBeNull();
    expect(blockViewportRect(null, 1)).toBeNull();
  });
});

describe("blocksByPage", () => {
  it("groups blocks per page for multi-block and cross-page citations", () => {
    const grouped = blocksByPage([
      block(1, 2, [0, 0, 10, 10]),
      block(2, 2, [0, 0, 20, 20]),
      block(3, 3, [0, 0, 30, 30]),
    ]);
    expect(grouped.get(2)?.map((b) => b.block_id)).toEqual([1, 2]);
    expect(grouped.get(3)?.map((b) => b.block_id)).toEqual([3]);
    expect(grouped.size).toBe(2);
  });

  it("empty input is an empty map", () => {
    expect(blocksByPage([]).size).toBe(0);
  });
});