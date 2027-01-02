/**
 * P6-T07: citation-click gate specs — every click asserts the *page number*,
 * the *selected block id*, and the *highlight geometry* over the rendered
 * page, not merely that the viewer opened (PRD §14 P6, §15; UC4).
 *
 * Data-level correctness (expected-vs-actual page/bbox over the gold set) is
 * audited separately by packages/eval/audit_highlights.py; these specs pin
 * the UI contract that turns a resolved citation into the right highlighted
 * region: text single-block, cross-page multi-block fallback, and table
 * citations with the side panel.
 */
import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

import { sseFrame, TRACE } from "../fixtures/api-mocks";
import { API, ask, mockChatSurface, openChat, sseRoute } from "./chat-helpers";

const PDF_BYTES = readFileSync(path.join(__dirname, "../fixtures/sample-page.pdf"));

const STAGES = ["rewriting", "retrieving", "reranking", "answering", "verifying"];

type WireBlock = {
  block_id: number;
  page_no: number;
  order_idx: number;
  class: string;
  bbox_pdf: [number, number, number, number];
  bbox_px: null;
  html: string | null;
};

const TEXT_BLOCK_P1: WireBlock = {
  block_id: 5,
  page_no: 1,
  order_idx: 0,
  class: "text",
  bbox_pdf: [60, 100, 240, 180],
  bbox_px: null,
  html: null,
};

const GATE_PAYLOAD = {
  trace_id: TRACE,
  message_id: 501,
  summary: "Three citation shapes: text, cross-page fallback, table.",
  paragraphs: [
    [
      { text: "Text claim.", type: "claim" as const, chunk_ids: ["C1"], quote: "text quote", claim_index: 0 },
      { text: "Cross-page claim.", type: "claim" as const, chunk_ids: ["C2"], quote: "cross quote", claim_index: 1 },
      { text: "Table claim.", type: "claim" as const, chunk_ids: ["C3"], quote: "table quote", claim_index: 2 },
    ],
  ],
  citations: [
    {
      claim_index: 0,
      verdict: "supported",
      chunk_id: "C1",
      document_id: 11,
      match: "single_block",
      page_number: 1,
      page_start: 1,
      page_end: 1,
      continues_from: null,
      quote: "text quote",
      best_score: 0.97,
      reason: null,
      blocks: [TEXT_BLOCK_P1],
    },
    {
      // FR-VER-5 all-chunk-blocks fallback spanning pages 1–2; the cited
      // region lives on page 2.
      claim_index: 1,
      verdict: "supported",
      chunk_id: "C2",
      document_id: 11,
      match: "all_chunk_blocks",
      page_number: 2,
      page_start: 1,
      page_end: 2,
      continues_from: null,
      quote: "cross quote",
      best_score: 0.95,
      reason: null,
      blocks: [
        TEXT_BLOCK_P1,
        { block_id: 6, page_no: 2, order_idx: 0, class: "text", bbox_pdf: [60, 100, 240, 180], bbox_px: null, html: null },
      ],
    },
    {
      claim_index: 2,
      verdict: "supported",
      chunk_id: "C3",
      document_id: 11,
      match: "single_block",
      page_number: 1,
      page_start: 1,
      page_end: 1,
      continues_from: null,
      quote: "table quote",
      best_score: 0.96,
      reason: null,
      blocks: [
        {
          block_id: 8,
          page_no: 1,
          order_idx: 0,
          class: "table",
          bbox_pdf: [60, 220, 240, 300],
          bbox_px: null,
          html: "<table><thead><tr><th>A</th></tr></thead><tbody><tr><td>1</td></tr></tbody></table>",
        },
      ],
    },
  ],
};

function answerStream(): string {
  return (
    STAGES.map((stage) => sseFrame(stage, { trace_id: TRACE, stage })).join("") +
    sseFrame("answer", GATE_PAYLOAD)
  );
}

async function openGateChat(page: Page, context: BrowserContext) {
  await mockChatSurface(context);
  await context.route(`${API}/documents/11/file`, (route) =>
    route.fulfill({ status: 200, contentType: "application/pdf", body: PDF_BYTES }),
  );
  await context.route(`${API}/chat`, sseRoute(answerStream()));
  await openChat(page);
  await ask(page, "Show all three citation shapes.");
}

test("text citation: click asserts page number, block id, and highlight geometry", async ({ page, context }) => {
  await openGateChat(page, context);
  await page.getByTestId("citation-chip").nth(0).click();

  // The page indicator, not just "the viewer opened".
  await expect(page.getByTestId("viewer-page")).toHaveText("Page 1 of 2");

  // The selected block is the cited one — and only it is highlighted.
  const highlighted = page.locator('[data-testid="block-overlay"][data-highlighted="true"]');
  await expect(highlighted).toHaveCount(1);
  await expect(highlighted).toHaveAttribute("data-block-id", "5");
  await expect(highlighted).toHaveAttribute("data-page", "1");

  // Geometry over the rendered page: bbox_pdf [60,100,240,180] × scale 1.
  const canvasBox = (await page.getByTestId("pdf-canvas").boundingBox())!;
  const overlayBox = (await highlighted.boundingBox())!;
  expect(overlayBox.x - canvasBox.x).toBeCloseTo(60, 0);
  expect(overlayBox.y - canvasBox.y).toBeCloseTo(100, 0);
  expect(overlayBox.width).toBeCloseTo(180, 0);
  expect(overlayBox.height).toBeCloseTo(80, 0);

  // Zoom keeps the geometry honest.
  await page.getByTestId("viewer-zoom-in").click();
  const zoomedBox = (await highlighted.boundingBox())!;
  expect(zoomedBox.x - canvasBox.x).toBeCloseTo(75, 0); // 60 × 1.25
  expect(zoomedBox.width).toBeCloseTo(225, 0); // 180 × 1.25
});

test("cross-page fallback citation lands on the cited page with the cited block", async ({ page, context }) => {
  await openGateChat(page, context);
  await page.getByTestId("citation-chip").nth(1).click();

  await expect(page.getByTestId("viewer-page")).toHaveText("Page 2 of 2");
  const highlighted = page.locator('[data-testid="block-overlay"][data-highlighted="true"]');
  await expect(highlighted).toHaveCount(1);
  await expect(highlighted).toHaveAttribute("data-block-id", "6");
  await expect(highlighted).toHaveAttribute("data-page", "2");

  // No stale page-1 overlay survives the cross-page navigation.
  await expect(page.locator('[data-testid="block-overlay"][data-page="1"]')).toHaveCount(0);
});

test("table citation: the panel opens beside the page carrying the cited table block", async ({ page, context }) => {
  await openGateChat(page, context);
  await page.getByTestId("citation-chip").nth(2).click();

  await expect(page.getByTestId("viewer-page")).toHaveText("Page 1 of 2");
  const tableBlock = page.getByTestId("table-block");
  await expect(tableBlock).toHaveCount(1);
  await expect(tableBlock).toHaveAttribute("data-block-id", "8");
  await expect(tableBlock).toHaveAttribute("data-page", "1");

  const highlighted = page.locator('[data-testid="block-overlay"][data-highlighted="true"]');
  await expect(highlighted).toHaveAttribute("data-block-id", "8");
});