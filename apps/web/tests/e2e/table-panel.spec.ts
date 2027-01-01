/**
 * P6-T06: Playwright coverage for the sanitized table side panel — a table
 * citation renders the stored (malicious-fixture) HTML beside the correct
 * page with scripts, handlers, and active URLs neutralized; row-split chunks
 * with repeated headers stay aligned; wide/multilingual tables scroll;
 * citation switching swaps the panel; text-only citations open no panel.
 * No backend, no quota — the chat surface is the deterministic SSE mock and
 * the file route serves the T05 fixture PDF from disk.
 */
import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

import { sseFrame, TRACE } from "../fixtures/api-mocks";
import { API, ask, mockChatSurface, openChat, sseRoute } from "./chat-helpers";

const PDF_BYTES = readFileSync(path.join(__dirname, "../fixtures/sample-page.pdf"));

const STAGES = ["rewriting", "retrieving", "reranking", "answering", "verifying"];

/** Malicious-but-parseable table HTML: script, handler, active URL, foreign object. */
const MALICIOUS_PART0 =
  '<table><thead><tr><th>Region</th><th>Value</th></tr></thead>' +
  "<tbody><tr><td onclick=\"steal()\">north</td><td>42</td></tr></tbody></table>" +
  "<script>window.__xss = (window.__xss || 0) + 1;</script>" +
  '<a href="javascript:bad()">evil link</a>' +
  '<iframe src="https://evil.example"></iframe>';

/** Row-split continuation: the header repeats (D-F05 chunking contract). */
const MALICIOUS_PART1 =
  "<table><thead><tr><th>Region</th><th>Value</th></tr></thead>" +
  "<tbody><tr><td>south</td><td>7</td></tr></tbody></table>";

const WIDE_MULTILINGUAL =
  "<table><thead><tr>" +
  "<th>सेवा</th><th>मदद</th><th>C1</th><th>C2</th><th>C3</th><th>C4</th><th>C5</th><th>C6</th><th>C7</th><th>C8</th>" +
  "</tr></thead><tbody><tr>" +
  "<td>ডেটা</td><td>Help</td><td>1</td><td>2</td><td>3</td><td>4</td><td>5</td><td>6</td><td>7</td><td>8</td>" +
  "</tr></tbody></table>";

type WireBlock = {
  block_id: number;
  page_no: number;
  order_idx: number;
  class: string;
  bbox_pdf: [number, number, number, number];
  bbox_px: null;
  html: string | null;
};

function citation(claimIndex: number, chunkId: string, blocks: WireBlock[], quote: string) {
  return {
    claim_index: claimIndex,
    verdict: "supported",
    chunk_id: chunkId,
    document_id: 11,
    match: "single_block",
    page_number: blocks[0].page_no,
    page_start: blocks[0].page_no,
    page_end: blocks[blocks.length - 1].page_no,
    continues_from: null,
    quote,
    best_score: 0.97,
    reason: null,
    blocks,
  };
}

function tablePayload() {
  return {
    trace_id: TRACE,
    message_id: 401,
    summary: "The table cites two stored parts plus a wide multilingual table.",
    paragraphs: [
      [
        { text: "First claim about the table.", type: "claim" as const, chunk_ids: ["C1"], quote: "north 42", claim_index: 0 },
        { text: "Second claim, text only.", type: "claim" as const, chunk_ids: ["C2"], quote: "plain text", claim_index: 1 },
        { text: "Third claim, wide table.", type: "claim" as const, chunk_ids: ["C3"], quote: "सेवा", claim_index: 2 },
      ],
    ],
    citations: [
      citation(0, "C1", [
        { block_id: 5, page_no: 1, order_idx: 0, class: "table", bbox_pdf: [60, 100, 240, 180], bbox_px: null, html: MALICIOUS_PART0 },
        { block_id: 7, page_no: 1, order_idx: 1, class: "table", bbox_pdf: [60, 220, 240, 300], bbox_px: null, html: MALICIOUS_PART1 },
        { block_id: 6, page_no: 2, order_idx: 0, class: "text", bbox_pdf: [60, 100, 240, 180], bbox_px: null, html: null },
      ], "north 42"),
      citation(1, "C2", [
        { block_id: 9, page_no: 1, order_idx: 0, class: "text", bbox_pdf: [60, 100, 240, 180], bbox_px: null, html: null },
      ], "plain text"),
      citation(2, "C3", [
        { block_id: 12, page_no: 1, order_idx: 0, class: "table", bbox_pdf: [60, 100, 240, 180], bbox_px: null, html: WIDE_MULTILINGUAL },
      ], "सेवा"),
    ],
  };
}

function answerStream(): string {
  return (
    STAGES.map((stage) => sseFrame(stage, { trace_id: TRACE, stage })).join("") +
    sseFrame("answer", tablePayload())
  );
}

async function openChatWithTable(page: Page, context: BrowserContext) {
  await mockChatSurface(context);
  await context.route(`${API}/documents/11/file`, (route) =>
    route.fulfill({ status: 200, contentType: "application/pdf", body: PDF_BYTES }),
  );
  await context.route(`${API}/chat`, sseRoute(answerStream()));
  await openChat(page);
  await ask(page, "Show me the cited table.");
}

test("a table citation renders sanitized parts beside the page — unsafe markup never executes", async ({ page, context }) => {
  const dialogs: string[] = [];
  page.on("dialog", (dialog) => {
    dialogs.push(dialog.message());
    void dialog.dismiss();
  });

  await openChatWithTable(page, context);
  await page.getByTestId("citation-chip").nth(0).click();
  await expect(page.getByTestId("pdf-viewer")).toBeVisible();
  await expect(page.getByTestId("table-panel")).toBeVisible();

  // Both row-split parts render, each with its repeated header aligned.
  const blocks = page.getByTestId("table-block");
  await expect(blocks).toHaveCount(2);
  await expect(blocks.nth(0)).toHaveAttribute("data-block-id", "5");
  await expect(blocks.nth(1)).toHaveAttribute("data-block-id", "7");
  await expect(blocks.nth(0).locator("th")).toHaveCount(2);
  await expect(blocks.nth(1).locator("th")).toHaveCount(2);
  await expect(blocks.nth(0)).toContainText("north");
  await expect(blocks.nth(1)).toContainText("south");

  // The malicious fixture left no executable trace in the live DOM.
  await expect(page.locator('[data-testid="pdf-viewer"] script')).toHaveCount(0);
  await expect(page.locator('[data-testid="table-block"] [onclick]')).toHaveCount(0);
  await expect(page.locator('[data-testid="table-panel"] iframe')).toHaveCount(0);
  expect((await page.evaluate(() => (window as unknown as { __xss?: number }).__xss)) ?? 0).toBe(0);
  expect(dialogs).toEqual([]);

  // Page/region context and the verbatim quote stay beside the table.
  await expect(page.getByTestId("table-block").nth(0)).toContainText("page 1");
  await expect(page.getByTestId("table-quote")).toContainText("north 42");

  await page.getByTestId("pdf-viewer").screenshot({ path: path.resolve("../../proof/P6/table_panel_example.png") });
});

test("a wide multilingual table scrolls horizontally with its text intact", async ({ page, context }) => {
  await openChatWithTable(page, context);
  await page.getByTestId("citation-chip").nth(2).click();
  await expect(page.getByTestId("table-panel")).toBeVisible();

  const scroll = page.getByTestId("table-scroll");
  await expect(scroll).toBeVisible();
  expect(await scroll.evaluate((el) => getComputedStyle(el).overflowX)).toBe("auto");
  await expect(page.getByTestId("table-block")).toContainText("सेवा");
  await expect(page.getByTestId("table-block")).toContainText("ডেটা");
  await expect(page.getByTestId("table-block").locator("th")).toHaveCount(10);
});

test("switching citations swaps the table panel — text-only citations open none", async ({ page, context }) => {
  await openChatWithTable(page, context);

  await page.getByTestId("citation-chip").nth(0).click();
  await expect(page.getByTestId("table-panel")).toBeVisible();

  // The text-only citation (C2) carries no stored HTML: no panel, viewer stays.
  await page.getByTestId("citation-chip").nth(1).click();
  await expect(page.getByTestId("pdf-viewer")).toBeVisible();
  await expect(page.getByTestId("table-panel")).toBeHidden();

  // Back to the table citation: the panel returns.
  await page.getByTestId("citation-chip").nth(0).click();
  await expect(page.getByTestId("table-panel")).toBeVisible();
});