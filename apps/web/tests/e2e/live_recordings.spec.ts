/**
 * P6-T07: live UC1–UC5 recordings against the real stack (API on 8000 with
 * --allow-live, vLLM embed/rerank, PG 55440, Qdrant 6333, frozen gold corpus
 * in citerag_gold). Gated behind LIVE_RECORDING=1 — CI never runs these;
 * the deterministic mocked UC1–UC5 live in use_cases.spec.ts.
 *
 * Run (video is enabled by the config when LIVE_RECORDING=1):
 *   LIVE_RECORDING=1 npx playwright test tests/e2e/live_recordings.spec.ts \
 *     --workers=1
 *
 * Questions are frozen gold ids (packages/eval/gold/final_v1.jsonl); the
 * citation-correctness gate is the python audit (highlight_audit.csv), these
 * recordings demonstrate the UI flow and are checked by an independent
 * reviewer against the stored source blocks.
 */
import { expect, test, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";

import { ask, openChat } from "./chat-helpers";

const LIVE = process.env.LIVE_RECORDING === "1";
// tests/e2e → tests → web → apps → repo root (four levels up).
const SHOT_DIR =
  process.env.RECORDINGS_DIR ?? path.resolve(__dirname, "../../../../proof/P6/recordings");
if (LIVE) mkdirSync(SHOT_DIR, { recursive: true });

test.describe.configure({ mode: "serial" });
test.describe("live UC recordings", () => {
  test.skip(!LIVE, "set LIVE_RECORDING=1 against the live stack to run");

  test.setTimeout(300_000);

  async function shoot(page: Page, name: string) {
    await page.screenshot({ path: `${SHOT_DIR}/${name}.png`, fullPage: true });
  }

  /**
   * "Citation 1, document 11, page 1[, choose among multiple sources]".
   * The page is optional: an `all_chunk_blocks` resolution (no unique block)
   * honestly reports no single page and the chip renders "page ?" — observed
   * live on 086 doc 6. UC1/UC4 still assert the exact page, so a null there
   * fails loudly; UC3 only needs the document identity.
   */
  function parseChip(label: string | null): { document: number; page: number | null } | null {
    const match = label?.match(/document (\d+)(?:, page (\d+))?/);
    return match
      ? { document: Number(match[1]), page: match[2] !== undefined ? Number(match[2]) : null }
      : null;
  }

  async function askAndWait(page: Page, question: string) {
    await ask(page, question);
    await expect(page.getByTestId("answer-card")).toBeVisible({ timeout: 240_000 });
  }

  test("UC1 live: factual answer opens the source passage with the quote", async ({ page }) => {
    // gold-final-v1-001 (factoid, doc 1 page 1 block 9)
    await openChat(page);
    await askAndWait(
      page,
      "What are the standard working hours at Northstar Analytics, and how long is the meal break?",
    );

    const chips = page.getByTestId("citation-chip");
    await expect(chips.first()).toBeVisible();
    const chip = parseChip((await chips.first().getAttribute("aria-label")) ?? null);
    expect(chip).not.toBeNull();

    await chips.first().click();
    await expect(page.getByTestId("pdf-viewer")).toBeVisible();
    await expect(page.getByTestId("viewer-quote")).not.toHaveText("");
    await expect(page.getByTestId("viewer-page")).toContainText(`Page ${chip!.page} of`);
    // The viewer must have actually loaded the file: with storage/uploads
    // missing it rendered "Page 1 of ?" plus an error alert, which still
    // satisfied the contains() check above — an empty pass, observed live.
    await expect(page.getByTestId("viewer-error")).toHaveCount(0);
    await shoot(page, "uc1-factual-answer");
  });

  test("UC2 live: a table citation opens the cited table panel", async ({ page }) => {
    // gold-final-v1-044 (table, doc 11, block 317 — the single gold expected
    // source; the question names the table). Drafted on 010, whose gold
    // expects BOTH the narrative block 63 and the table blocks 64+65
    // (rev-3 multi-source): the frozen gate run cited the tables, but three
    // later live answers varied (tables-only / mixed / narrative-only) — all
    // gold-valid, but only a table citation demonstrates this panel. 044's
    // gate-run answer cited exactly the expected table block. The chip walk
    // below still tolerates citation-order variance. Documented in
    // proof/P6/use_case_recordings.md, not cropped.
    await openChat(page);
    await askAndWait(
      page,
      "According to the Aetheris PTO table, how much annual accrual and carryover do employees with 3 to 5 years of tenure get?",
    );

    const chips = page.getByTestId("citation-chip");
    const count = await chips.count();
    expect(count).toBeGreaterThan(0);
    let panelOpen = false;
    for (let i = 0; i < count && !panelOpen; i += 1) {
      await chips.nth(i).click();
      try {
        await expect(page.getByTestId("table-panel")).toBeVisible({ timeout: 10_000 });
        panelOpen = true;
      } catch {
        // Text citation → pdf viewer only; keep walking the chips.
      }
    }
    expect(panelOpen, "no citation opened the table panel").toBe(true);
    // Safe HTML renders a table; a block without safe HTML falls back to text.
    const tables = page.getByTestId("table-block");
    const fallbacks = page.getByTestId("table-fallback");
    await expect(tables.or(fallbacks).first()).toBeVisible();
    await expect(page.getByTestId("table-quote")).not.toHaveText("");
    await shoot(page, "uc2-table-panel");
  });

  test("UC3 live: a multi-source answer opens the cited document per chip", async ({ page }) => {
    // gold-final-v1-086 (cross_document; live run cited doc 6 block 148 and
    // doc 13 block 351, both gold expected sources). The originally drafted
    // question (059) was refused by the calibrated abstention gate in the
    // live run — one of the documented over-refusals (D-P5-01 coverage
    // 0.788); the refusal is recorded in proof/P6/use_case_recordings.md and
    // the audit, so UC3 records a cross-document item the system answers.
    await openChat(page);
    await askAndWait(
      page,
      "What were Helios Renewables' FY2025 revenue from operations and Aetheris Systems' Q3 2026 total revenue?",
    );

    const chips = page.getByTestId("citation-chip");
    await expect(chips.first()).toBeVisible();
    const first = parseChip((await chips.first().getAttribute("aria-label")) ?? null);
    expect(first).not.toBeNull();

    await chips.first().click();
    await expect(page.getByTestId("pdf-viewer")).toBeVisible();
    await expect(page.getByTestId("pdf-viewer")).toHaveAttribute(
      "aria-label",
      `Document ${first!.document}`,
    );
    // The aria-label renders even when the file fails to load — require the
    // document bytes themselves (same hollow-pass guard as UC1).
    await expect(page.getByTestId("viewer-error")).toHaveCount(0);

    if ((await chips.count()) > 1) {
      const second = parseChip((await chips.nth(1).getAttribute("aria-label")) ?? null);
      if (second && second.document !== first!.document) {
        await chips.nth(1).click();
        await expect(page.getByTestId("pdf-viewer")).toHaveAttribute(
          "aria-label",
          `Document ${second.document}`,
        );
      }
    }
    await shoot(page, "uc3-cross-document");
  });

  test("UC4 live: a citation click lands on the cited page and block region", async ({ page }) => {
    // gold-final-v1-019 (multi_passage, doc 5 page 2 block 130)
    await openChat(page);
    await askAndWait(
      page,
      "What was the technical root cause of incident INC-2026-071?",
    );

    const chip = parseChip(
      (await page.getByTestId("citation-chip").first().getAttribute("aria-label")) ?? null,
    );
    expect(chip).not.toBeNull();

    await page.getByTestId("citation-chip").first().click();
    await expect(page.getByTestId("viewer-page")).toContainText(`Page ${chip!.page} of`, {
      timeout: 30_000,
    });
    const highlighted = page.locator('[data-testid="block-overlay"][data-highlighted="true"]');
    await expect(highlighted.first()).toBeVisible();
    await expect(highlighted.first()).toHaveAttribute("data-page", String(chip!.page));
    await shoot(page, "uc4-highlight");
  });

  test("UC5 live: an unanswerable question refuses with a reason and no answer", async ({ page }) => {
    // gold-final-v1-053 (unanswerable)
    await openChat(page);
    await ask(
      page,
      "What is the price of replacement filters for the AquaPure X200?",
    );

    const turn = page.getByTestId("turn");
    await expect(turn.getByTestId("turn-notice")).toBeVisible({ timeout: 240_000 });
    await expect(turn.getByTestId("answer-card")).toHaveCount(0);
    await expect(page.getByTestId("citation-chip")).toHaveCount(0);
    await shoot(page, "uc5-refusal");
  });
});