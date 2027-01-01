/**
 * P6-T07: end-to-end use-case specs UC1–UC5 (PRD §3, §14 P6) against the
 * deterministic mocked surface — the CI-safe half of the use-case gate. The
 * live recordings (real stack, real corpus) live under
 * proof/P6/recordings/ with the run transcript in use_case_recordings.md.
 *
 * UC1 factual answer + source passage | UC2 exact table cell region
 * UC3 cross-document answer | UC4 citation → highlighted PDF region
 * UC5 clear refusal.
 */
import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

import { CHAT_SSE_STATES, REFUSAL_PAYLOAD, sseFrame, TRACE } from "../fixtures/api-mocks";
import { API, ask, mockChatSurface, openChat, sseRoute } from "./chat-helpers";

const PDF_BYTES = readFileSync(path.join(__dirname, "../fixtures/sample-page.pdf"));

const STAGES = ["rewriting", "retrieving", "reranking", "answering", "verifying"];

function stream(payload: unknown): string {
  return (
    STAGES.map((stage) => sseFrame(stage, { trace_id: TRACE, stage })).join("") +
    sseFrame("answer", payload)
  );
}

function answerPayload(citations: unknown[], summary = "A factual summary.") {
  return {
    trace_id: TRACE,
    message_id: 601,
    summary,
    paragraphs: [
      [
        {
          text: "The answer cites the sources below.",
          type: "claim" as const,
          chunk_ids: citations.length > 0 ? ["C1"] : [],
          quote: citations.length > 0 ? "the cited quote" : "",
          claim_index: 0,
        },
      ],
    ],
    citations,
  };
}

function textCitation(documentId: number, claimIndex = 0) {
  return {
    claim_index: claimIndex,
    verdict: "supported",
    chunk_id: "C1",
    document_id: documentId,
    match: "single_block",
    page_number: 1,
    page_start: 1,
    page_end: 1,
    continues_from: null,
    quote: "the cited quote",
    best_score: 0.97,
    reason: null,
    blocks: [
      { block_id: 5, page_no: 1, order_idx: 0, class: "text", bbox_pdf: [60, 100, 240, 180], bbox_px: null, html: null },
    ],
  };
}

const TABLE_CITATION = {
  claim_index: 0,
  verdict: "supported",
  chunk_id: "C2",
  document_id: 11,
  match: "single_block",
  page_number: 1,
  page_start: 1,
  page_end: 1,
  continues_from: null,
  quote: "the table quote",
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
      html: "<table><thead><tr><th>Region</th></tr></thead><tbody><tr><td>north</td></tr></tbody></table>",
    },
  ],
};

async function routeFile(context: BrowserContext, documentId: number) {
  await context.route(`${API}/documents/${documentId}/file`, (route) =>
    route.fulfill({ status: 200, contentType: "application/pdf", body: PDF_BYTES }),
  );
}

async function askWith(context: BrowserContext, page: Page, payload: string | unknown, question: string) {
  await mockChatSurface(context);
  const body = typeof payload === "string" ? payload : stream(payload);
  await context.route(`${API}/chat`, sseRoute(body));
  await openChat(page);
  await ask(page, question);
}

test("UC1: a factual answer shows its source passage with page and quote", async ({ page, context }) => {
  await routeFile(context, 11);
  await askWith(context, page, answerPayload([textCitation(11)]), "What is the answer?");

  const turn = page.getByTestId("turn");
  await expect(turn.getByTestId("answer-card")).toBeVisible();
  await expect(turn.getByTestId("citation-chip")).toHaveCount(1);

  // Clicking through to the source passage: viewer + verbatim quote.
  await turn.getByTestId("citation-chip").click();
  await expect(page.getByTestId("pdf-viewer")).toBeVisible();
  await expect(page.getByTestId("viewer-quote")).toContainText("the cited quote");
  await expect(page.getByTestId("block-overlay")).toHaveAttribute("data-block-id", "5");
});

test("UC2: a table citation opens the exact cited table beside the page", async ({ page, context }) => {
  await routeFile(context, 11);
  await askWith(context, page, answerPayload([TABLE_CITATION]), "Show the table.");

  await page.getByTestId("citation-chip").click();
  await expect(page.getByTestId("table-panel")).toBeVisible();
  await expect(page.getByTestId("table-block")).toHaveAttribute("data-block-id", "8");
  await expect(page.getByTestId("table-block")).toContainText("north");
  await expect(page.getByTestId("table-quote")).toContainText("the table quote");
});

test("UC3: a cross-document answer opens the right document per citation", async ({ page, context }) => {
  await routeFile(context, 11);
  await routeFile(context, 12);
  // Two claims, each backed by one document — a claim citing several sources
  // would open the accessible chooser instead of the viewer directly.
  const payload = answerPayload(
    [textCitation(11, 0), textCitation(12, 1)],
    "The answer draws on two documents.",
  );
  payload.paragraphs[0].push({
    text: "The second document adds its own evidence.",
    type: "claim" as const,
    chunk_ids: ["C2"],
    quote: "the cited quote",
    claim_index: 1,
  });
  await askWith(context, page, payload, "Compare the documents.");

  const chips = page.getByTestId("citation-chip");
  await expect(chips).toHaveCount(2);

  await chips.nth(0).click();
  await expect(page.getByTestId("pdf-viewer")).toHaveAttribute("aria-label", "Document 11");

  await chips.nth(1).click();
  await expect(page.getByTestId("pdf-viewer")).toHaveAttribute("aria-label", "Document 12");
});

test("UC4: a citation click highlights the correct page and block region", async ({ page, context }) => {
  await routeFile(context, 11);
  await askWith(context, page, answerPayload([textCitation(11)]), "Where is it stated?");

  await page.getByTestId("citation-chip").click();
  await expect(page.getByTestId("viewer-page")).toHaveText("Page 1 of 2");
  const highlighted = page.locator('[data-testid="block-overlay"][data-highlighted="true"]');
  await expect(highlighted).toHaveAttribute("data-block-id", "5");
  await expect(highlighted).toHaveAttribute("data-page", "1");

  const canvasBox = (await page.getByTestId("pdf-canvas").boundingBox())!;
  const overlayBox = (await highlighted.boundingBox())!;
  expect(overlayBox.x - canvasBox.x).toBeCloseTo(60, 0);
  expect(overlayBox.y - canvasBox.y).toBeCloseTo(100, 0);
});

test("UC5: a refusal renders its reason and never an answer", async ({ page, context }) => {
  await askWith(context, page, CHAT_SSE_STATES.refusal, "Tell me the confidential secret.");

  const turn = page.getByTestId("turn");
  await expect(turn.getByTestId("turn-notice")).toContainText(REFUSAL_PAYLOAD.reason);
  await expect(turn.getByTestId("answer-card")).toHaveCount(0);
  await expect(page.getByTestId("citation-chip")).toHaveCount(0);
});