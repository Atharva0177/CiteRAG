/**
 * P6-T04: Playwright citation interaction coverage on deterministic SSE
 * fixtures — numbered chips matching numbered sources, the keyboard
 * multi-citation chooser with persisted selection, the visible partial
 * badge, and removed citations that never orphan a chip. No backend, no
 * quota — the same wire shapes the unit tests drive.
 */
import { expect, test } from "@playwright/test";

import { sseFrame, TRACE } from "../fixtures/api-mocks";
import { API, ask, mockChatSurface, openChat, sseRoute } from "./chat-helpers";
import type { CitationResolution } from "../../lib/types";

function citation(
  claimIndex: number,
  chunkId: string,
  overrides: Partial<CitationResolution> = {},
): CitationResolution {
  return {
    claim_index: claimIndex,
    verdict: "supported",
    chunk_id: chunkId,
    document_id: 1,
    match: "single_block",
    page_number: 2,
    page_start: 2,
    page_end: 2,
    continues_from: null,
    quote: "recall_at_k_chunk >= 0.90",
    best_score: 0.98,
    reason: null,
    blocks: [],
    ...overrides,
  };
}

const STAGES = ["rewriting", "retrieving", "reranking", "answering", "verifying"];

/** One partial claim citing two chunks, plus a removed citation that must
 *  never surface as a chip or a source (no orphan numbers). */
const MULTI_PAYLOAD = {
  trace_id: TRACE,
  message_id: 202,
  summary: "The target is 0.90 and the baseline partially met it.",
  paragraphs: [
    [
      {
        text: "The Recall@8 target is 0.90.",
        type: "claim" as const,
        badge: "partial",
        chunk_ids: ["C1", "C3"],
        quote: "recall_at_k_chunk >= 0.90",
        claim_index: 0,
      },
    ],
  ],
  citations: [
    citation(0, "C1", { page_number: 2 }),
    citation(0, "C3", { page_number: 5, document_id: 7, verdict: "partial" }),
    citation(1, "C9", { verdict: "removed" }),
  ],
};

function multiStream(): string {
  return (
    STAGES.map((stage) => sseFrame(stage, { trace_id: TRACE, stage })).join("") +
    sseFrame("answer", MULTI_PAYLOAD)
  );
}

test("chips match numbered sources and a removed citation never orphans a chip", async ({
  page,
  context,
}) => {
  await mockChatSurface(context);
  await context.route(`${API}/chat`, sseRoute(multiStream()));
  await openChat(page);
  await ask(page, "What was the Recall@8 target?");

  const chips = page.getByTestId("citation-chip");
  await expect(chips).toHaveCount(2);
  await expect(chips.nth(0)).toHaveAttribute("data-citation-number", "1");
  await expect(chips.nth(1)).toHaveAttribute("data-citation-number", "2");

  const sources = page.getByTestId("source-item");
  await expect(sources).toHaveCount(2);
  await expect(sources.nth(0)).toHaveAttribute("data-source-number", "1");
  await expect(sources.nth(1)).toHaveAttribute("data-source-number", "2");
  // The removed citation's source is gone — numbers stay contiguous.
  await expect(page.locator('[data-verdict="removed"]')).toHaveCount(0);
});

test("a multiple-citation sentence opens a keyboard chooser and persists the selection", async ({
  page,
  context,
}) => {
  await mockChatSurface(context);
  await context.route(`${API}/chat`, sseRoute(multiStream()));
  await openChat(page);
  await ask(page, "What was the Recall@8 target?");

  const chips = page.getByTestId("citation-chip");
  await expect(chips).toHaveCount(2);
  await chips.nth(0).click();

  const listbox = page.getByRole("listbox");
  await expect(listbox).toBeVisible();
  // Scoped to the listbox: the collection <select> also exposes native
  // role="option" elements page-wide.
  const options = listbox.getByRole("option");
  await expect(options).toHaveCount(2);
  await expect(options.nth(1)).toContainText("Document 7");
  await expect(options.nth(1)).toContainText("page 5");

  await listbox.focus();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");

  await expect(listbox).toBeHidden();
  // The chosen citation (C3, number 2) stays selected on its chip.
  await expect(chips.nth(1)).toHaveAttribute("data-selected", "true");
  await expect(chips.nth(0)).not.toHaveAttribute("data-selected", "true");
});

test("a partial claim shows the visible badge and the source states the same verdict", async ({
  page,
  context,
}) => {
  await mockChatSurface(context);
  await context.route(`${API}/chat`, sseRoute(multiStream()));
  await openChat(page);
  await ask(page, "What was the Recall@8 target?");

  const badge = page.getByTestId("partial-badge");
  await expect(badge).toBeVisible();
  await expect(badge).toHaveText("Partially supported");

  const verdicts = page.getByTestId("source-verdict");
  await expect(verdicts.nth(1)).toHaveText("Partially supported");
});