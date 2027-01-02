/**
 * P6-T05: Playwright coverage for the pdf.js viewer — chip click streams the
 * fixture PDF, the cited block overlay lands at bbox_pdf × scale over the
 * rendered page, zoom and page navigation keep the geometry honest, and the
 * rotated fixture page renders in display space. Screenshots of the highlight
 * examples are committed under proof/P6/highlight_examples/. No backend, no
 * quota — the file route serves tests/fixtures/sample-page.pdf from disk.
 */
import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

import { sseFrame, TRACE } from "../fixtures/api-mocks";
import { API, ask, mockChatSurface, openChat, sseRoute } from "./chat-helpers";

const PDF_BYTES = readFileSync(path.join(__dirname, "../fixtures/sample-page.pdf"));
const SHOT_DIR = path.resolve("../../proof/P6/highlight_examples");

const STAGES = ["rewriting", "retrieving", "reranking", "answering", "verifying"];

/** One claim citing a single block on page 1 of document 11. */
const PAYLOAD = {
  trace_id: TRACE,
  message_id: 301,
  summary: "The target region is described on page one.",
  paragraphs: [
    [
      {
        text: "The target region is described on page one.",
        type: "claim" as const,
        chunk_ids: ["C1"],
        quote: "the highlighted region",
        claim_index: 0,
      },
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
      quote: "the highlighted region",
      best_score: 0.97,
      reason: null,
      blocks: [
        {
          block_id: 5,
          page_no: 1,
          order_idx: 0,
          class: "text",
          bbox_pdf: [60, 100, 240, 180],
          bbox_px: null,
          html: null,
        },
        {
          block_id: 7,
          page_no: 1,
          order_idx: 1,
          class: "text",
          bbox_pdf: [60, 220, 240, 300],
          bbox_px: null,
          html: null,
        },
        {
          block_id: 6,
          page_no: 2,
          order_idx: 0,
          class: "text",
          bbox_pdf: [60, 100, 240, 180],
          bbox_px: null,
          html: null,
        },
      ],
    },
  ],
};

function answerStream(): string {
  return (
    STAGES.map((stage) => sseFrame(stage, { trace_id: TRACE, stage })).join("") +
    sseFrame("answer", PAYLOAD)
  );
}

async function openViewer(page: Page, context: BrowserContext) {
  await mockChatSurface(context);
  await context.route(`${API}/documents/11/file`, (route) =>
    route.fulfill({ status: 200, contentType: "application/pdf", body: PDF_BYTES }),
  );
  await context.route(`${API}/chat`, sseRoute(answerStream()));
  await openChat(page);
  await ask(page, "Where is the target region?");
  await page.getByTestId("citation-chip").first().click();
  await expect(page.getByTestId("pdf-viewer")).toBeVisible();
  await expect(page.getByTestId("viewer-loading")).toBeHidden();
}

/** The overlay carrying the given wire block_id on the current page. */
function overlayFor(page: Page, blockId: number) {
  return page.locator(`[data-testid="block-overlay"][data-block-id="${blockId}"]`);
}

test("chip click opens the viewer and every stored block overlay lands at bbox × scale", async ({ page, context }) => {
  await openViewer(page, context);

  const canvas = page.getByTestId("pdf-canvas");
  // Page 1 of the fixture carries two stored blocks — both draw, only the
  // cited one is highlighted.
  await expect(page.getByTestId("block-overlay")).toHaveCount(2);

  const cited = overlayFor(page, 5);
  const sibling = overlayFor(page, 7);
  await expect(cited).toHaveAttribute("data-highlighted", "true");
  await expect(cited).toHaveAttribute("data-page", "1");
  await expect(sibling).toHaveAttribute("data-highlighted", "false");
  await expect(sibling).toHaveAttribute("data-page", "1");
  await expect(page.getByTestId("viewer-quote")).toContainText("the highlighted region");

  // Portrait fixture page renders 300 × 400 CSS px at scale 1.
  const canvasBox = (await canvas.boundingBox())!;
  expect(canvasBox.width).toBeCloseTo(300, 0);
  expect(canvasBox.height).toBeCloseTo(400, 0);

  // Cited overlay: bbox_pdf [60,100,240,180] × scale 1, top-left origin.
  const citedBox = (await cited.boundingBox())!;
  expect(citedBox.x - canvasBox.x).toBeCloseTo(60, 0);
  expect(citedBox.y - canvasBox.y).toBeCloseTo(100, 0);
  expect(citedBox.width).toBeCloseTo(180, 0);
  expect(citedBox.height).toBeCloseTo(80, 0);

  // Sibling overlay: bbox_pdf [60,220,240,300] × scale 1 — same width,
  // lower on the page, not highlighted.
  const siblingBox = (await sibling.boundingBox())!;
  expect(siblingBox.x - canvasBox.x).toBeCloseTo(60, 0);
  expect(siblingBox.y - canvasBox.y).toBeCloseTo(220, 0);
  expect(siblingBox.width).toBeCloseTo(180, 0);
  expect(siblingBox.height).toBeCloseTo(80, 0);

  await page
    .getByTestId("pdf-viewer")
    .screenshot({ path: path.join(SHOT_DIR, "page1-highlight.png") });
});

test("zoom scales the overlay and the page together", async ({ page, context }) => {
  await openViewer(page, context);

  await page.getByTestId("viewer-zoom-in").click();
  const canvas = page.getByTestId("pdf-canvas");
  const overlay = overlayFor(page, 5);
  const canvasBox = (await canvas.boundingBox())!;
  const overlayBox = (await overlay.boundingBox())!;
  expect(canvasBox.width).toBeCloseTo(375, 0); // 300 × 1.25
  expect(overlayBox.width).toBeCloseTo(225, 0); // 180 × 1.25
  expect(overlayBox.x - canvasBox.x).toBeCloseTo(75, 0); // 60 × 1.25

  await page.getByTestId("pdf-viewer").screenshot({ path: path.join(SHOT_DIR, "page1-zoom-125.png") });
});

test("the rotated fixture page renders in display space and keeps overlays honest", async ({
  page,
  context,
}) => {
  await openViewer(page, context);

  await page.getByTestId("viewer-next").click();
  await expect(page.getByTestId("viewer-page")).toHaveText("Page 2 of 2");

  // Page 2 is /Rotate 90 in the fixture: display space is 400 × 300.
  const canvas = page.getByTestId("pdf-canvas");
  const canvasBox = (await canvas.boundingBox())!;
  expect(canvasBox.width).toBeCloseTo(400, 0);
  expect(canvasBox.height).toBeCloseTo(300, 0);

  // The page-2 block carries the same wire rectangle; the overlay follows the
  // display-space viewport, never the raw user-space page. The page-1 blocks
  // are gone — no stale overlays.
  await expect(page.getByTestId("block-overlay")).toHaveCount(1);
  const overlay = overlayFor(page, 6);
  await expect(overlay).toHaveAttribute("data-page", "2");
  await expect(overlay).toHaveAttribute("data-block-id", "6");
  const overlayBox = (await overlay.boundingBox())!;
  expect(overlayBox.width).toBeCloseTo(180, 0);
  expect(overlayBox.height).toBeCloseTo(80, 0);

  await page.getByTestId("pdf-viewer").screenshot({ path: path.join(SHOT_DIR, "page2-rotated.png") });
});

test("viewport resize keeps overlays anchored to the page", async ({ page, context }) => {
  await openViewer(page, context);

  const canvas = page.getByTestId("pdf-canvas");
  const overlay = overlayFor(page, 5);
  const before = {
    canvas: (await canvas.boundingBox())!,
    overlay: (await overlay.boundingBox())!,
  };

  // Resize the browser viewport: the canvas keeps its CSS size (zoom is
  // explicit, not fluid) and the overlay stays anchored at the same offset.
  await page.setViewportSize({ width: 1280, height: 900 });
  const afterCanvas = (await canvas.boundingBox())!;
  const afterOverlay = (await overlay.boundingBox())!;

  expect(afterCanvas.width).toBeCloseTo(before.canvas.width, 0);
  expect(afterCanvas.height).toBeCloseTo(before.canvas.height, 0);
  expect(afterOverlay.x - afterCanvas.x).toBeCloseTo(before.overlay.x - before.canvas.x, 0);
  expect(afterOverlay.y - afterCanvas.y).toBeCloseTo(before.overlay.y - before.canvas.y, 0);
  expect(afterOverlay.width).toBeCloseTo(before.overlay.width, 0);
});

test("close dismisses the viewer", async ({ page, context }) => {
  await openViewer(page, context);
  await page.getByTestId("viewer-close").click();
  await expect(page.getByTestId("pdf-viewer")).toBeHidden();
});