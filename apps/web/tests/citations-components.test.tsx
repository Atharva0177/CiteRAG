/**
 * @vitest-environment jsdom
 */
/**
 * P6-T04: citation interaction contracts (FR-UI-3/4/5, D-F07/D-F08).
 *
 * - every surviving claim sentence carries numbered inline chips whose
 *   numbers match the numbered source entries exactly (no orphan chips);
 * - one citation on a sentence opens directly; multiple citations open an
 *   accessible chooser (listbox: arrow keys, Enter/Space, Escape, focus
 *   return) and the selection persists;
 * - partial claims show a visible "Partially supported" badge that never
 *   implies full support;
 * - removed/unsupported claims and their citations are hidden from the
 *   normal answer presentation — text, chips, and source entries all go
 *   together, and remaining numbers stay contiguous;
 * - exact quotes (long, multilingual) render in full beside document/page.
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AnswerCard } from "@/components/answer/answer-card";
import type { AnswerEventData, AnswerSentence, CitationResolution } from "@/lib/types";

afterEach(() => {
  cleanup();
});

// --- payload builders ---------------------------------------------------------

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

function claim(
  text: string,
  chunkIds: string[],
  overrides: Partial<AnswerSentence> = {},
): AnswerSentence {
  return {
    text,
    type: "claim",
    badge: null,
    chunk_ids: chunkIds,
    quote: null,
    claim_index: null,
    ...overrides,
  };
}

function connective(text: string): AnswerSentence {
  return { text, type: "connective", badge: null, chunk_ids: [], quote: null, claim_index: null };
}

function answer(paragraphs: AnswerSentence[][], citations: CitationResolution[]): AnswerEventData {
  return { trace_id: "t04-trace", message_id: 201, summary: "summary", paragraphs, citations };
}

function chipNumbers(): string[] {
  return screen
    .getAllByTestId("citation-chip")
    .map((el) => el.getAttribute("data-citation-number") ?? "");
}

function sourceNumbers(): string[] {
  return screen
    .getAllByTestId("source-item")
    .map((el) => el.getAttribute("data-source-number") ?? "");
}

// --- chips ↔ sources numbering --------------------------------------------------

describe("citation chip and source numbering", () => {
  it("a single citation renders chip 1 matching source 1", () => {
    render(
      <AnswerCard
        data={answer([[claim("The target is 0.90.", ["C1"], { claim_index: 0 })]], [citation(0, "C1")])}
      />,
    );
    expect(chipNumbers()).toEqual(["1"]);
    expect(sourceNumbers()).toEqual(["1"]);
    expect(screen.getByTestId("citation-chip").getAttribute("aria-label")).toContain("Citation 1");
  });

  it("numbers match one-to-one across claims and chunks — no orphan chips", () => {
    render(
      <AnswerCard
        data={answer(
          [
            [
              claim("First claim.", ["C1", "C2"], { claim_index: 0 }),
              connective("Therefore."),
              claim("Second claim.", ["C3"], { claim_index: 1 }),
            ],
          ],
          [citation(0, "C1"), citation(0, "C2"), citation(1, "C3")],
        )}
      />,
    );
    expect(chipNumbers()).toEqual(["1", "2", "3"]);
    expect(sourceNumbers()).toEqual(["1", "2", "3"]);
    // Every chip's number exists as a source number and vice versa.
    expect(chipNumbers()).toEqual(sourceNumbers());
  });
});

// --- chooser ---------------------------------------------------------------------

describe("citation chooser (multiple citations on one sentence)", () => {
  const multi = () =>
    answer(
      [[claim("Two sources support this.", ["C1", "C3"], { claim_index: 0 })]],
      [
        citation(0, "C1", { page_number: 2 }),
        citation(0, "C3", { page_number: 5, document_id: 7 }),
      ],
    );

  it("clicking a chip opens a listbox chooser listing every citation", () => {
    render(<AnswerCard data={multi()} />);
    fireEvent.click(screen.getAllByTestId("citation-chip")[0]);
    const listbox = screen.getByRole("listbox");
    const options = screen.getAllByRole("option");
    expect(options).toHaveLength(2);
    expect(options[0].textContent).toContain("Document 1");
    expect(options[0].textContent).toContain("page 2");
    expect(options[1].textContent).toContain("Document 7");
    expect(options[1].textContent).toContain("page 5");
    expect(listbox.getAttribute("aria-activedescendant")).toBe(options[0].id);
  });

  it("arrow keys move the active option and Enter chooses it, persisting selection", () => {
    const onOpen = vi.fn();
    render(<AnswerCard data={multi()} onOpenCitation={onOpen} />);
    const chips = screen.getAllByTestId("citation-chip");
    fireEvent.click(chips[0]);
    const listbox = screen.getByRole("listbox");
    const options = screen.getAllByRole("option");

    fireEvent.keyDown(listbox, { key: "ArrowDown" });
    expect(listbox.getAttribute("aria-activedescendant")).toBe(options[1].id);

    fireEvent.keyDown(listbox, { key: "Enter" });
    // Chooser closed; the second citation was chosen.
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(onOpen).toHaveBeenCalledTimes(1);
    expect(onOpen.mock.calls[0][0].chunk_id).toBe("C3");
    // Selection persists on the chip (survives re-render — viewer navigation, T05).
    const updated = screen.getAllByTestId("citation-chip");
    expect(updated[1].getAttribute("data-selected")).toBe("true");
    expect(updated[1].getAttribute("aria-current")).toBe("true");
    expect(updated[0].getAttribute("data-selected")).not.toBe("true");
    // Focus returns to the trigger chip.
    expect(document.activeElement).toBe(chips[0]);
  });

  it("Escape closes the chooser without choosing and returns focus", () => {
    const onOpen = vi.fn();
    render(<AnswerCard data={multi()} onOpenCitation={onOpen} />);
    const chips = screen.getAllByTestId("citation-chip");
    fireEvent.click(chips[0]);
    expect(screen.getByRole("listbox")).toBeTruthy();

    fireEvent.keyDown(screen.getByRole("listbox"), { key: "Escape" });
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(onOpen).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(chips[0]);
  });

  it("a lone citation opens directly — no chooser", () => {
    const onOpen = vi.fn();
    render(
      <AnswerCard
        data={answer([[claim("One source.", ["C1"], { claim_index: 0 })]], [citation(0, "C1")])}
        onOpenCitation={onOpen}
      />,
    );
    fireEvent.click(screen.getByTestId("citation-chip"));
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(onOpen).toHaveBeenCalledTimes(1);
    expect(onOpen.mock.calls[0][0].chunk_id).toBe("C1");
  });

  it("the trigger chip exposes haspopup/expanded only when multiple citations exist", () => {
    render(<AnswerCard data={multi()} />);
    const chips = screen.getAllByTestId("citation-chip");
    expect(chips[0].getAttribute("aria-haspopup")).toBe("listbox");
    expect(chips[0].getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(chips[0]);
    expect(chips[0].getAttribute("aria-expanded")).toBe("true");

    cleanup();
    render(
      <AnswerCard
        data={answer([[claim("One source.", ["C1"], { claim_index: 0 })]], [citation(0, "C1")])}
      />,
    );
    const lone = screen.getByTestId("citation-chip");
    expect(lone.getAttribute("aria-haspopup")).toBeNull();
  });
});

// --- partial badges ----------------------------------------------------------------

describe("partial claim badges (FR-UI-5)", () => {
  it("renders a visible Partially supported badge and never implies full support", () => {
    render(
      <AnswerCard
        data={answer(
          [[claim("Partially true claim.", ["C1"], { claim_index: 0, badge: "partial" })]],
          [citation(0, "C1", { verdict: "partial" })],
        )}
      />,
    );
    const badge = screen.getByTestId("partial-badge");
    expect(badge.textContent).toBe("Partially supported");
    expect(badge.textContent?.toLowerCase()).not.toContain("supported fully");
    // The source entry states the same verdict honestly.
    expect(screen.getByTestId("source-verdict").textContent).toBe("Partially supported");
  });

  it("supported claims carry no badge", () => {
    render(
      <AnswerCard
        data={answer([[claim("Fully true.", ["C1"], { claim_index: 0 })]], [citation(0, "C1")])}
      />,
    );
    expect(screen.queryByTestId("partial-badge")).toBeNull();
  });

  it("falls back to the citation verdict when the sentence lacks a badge field", () => {
    render(
      <AnswerCard
        data={answer(
          [
            [
              {
                text: "Old persisted claim.",
                type: "claim",
                chunk_ids: ["C1"],
                quote: null,
              } as AnswerSentence,
            ],
          ],
          [citation(0, "C1", { verdict: "partial" })],
        )}
      />,
    );
    expect(screen.getByTestId("partial-badge").textContent).toBe("Partially supported");
  });
});

// --- removed claims are hidden, never orphaned -------------------------------------

describe("removed / unsupported claims are hidden (D-F08)", () => {
  it("hides a claim whose citations were all removed and drops its chips and source", () => {
    render(
      <AnswerCard
        data={answer(
          [
            [
              claim("Kept claim.", ["C1"], { claim_index: 0 }),
              claim("Removed claim.", ["C2"], { claim_index: 1 }),
            ],
          ],
          [citation(0, "C1"), citation(1, "C2", { verdict: "removed" })],
        )}
      />,
    );
    // The removed claim's text is gone; the kept claim stays.
    expect(screen.getByTestId("claim-sentence").textContent).toContain("Kept claim.");
    expect(screen.queryByText(/Removed claim\./)).toBeNull();
    // Its source entry and chip are gone too — numbers stay contiguous.
    expect(sourceNumbers()).toEqual(["1"]);
    expect(chipNumbers()).toEqual(["1"]);
  });

  it("treats unsupported citations as removed", () => {
    render(
      <AnswerCard
        data={answer(
          [[claim("Bad claim.", ["C1"], { claim_index: 0 })]],
          [citation(0, "C1", { verdict: "unsupported" })],
        )}
      />,
    );
    expect(screen.queryByTestId("claim-sentence")).toBeNull();
    expect(screen.queryAllByTestId("citation-chip")).toHaveLength(0);
    expect(screen.queryAllByTestId("source-item")).toHaveLength(0);
  });

  it("keeps a claim when one of its two citations survives", () => {
    render(
      <AnswerCard
        data={answer(
          [[claim("Half-supported claim.", ["C1", "C2"], { claim_index: 0 })]],
          [citation(0, "C1"), citation(0, "C2", { verdict: "removed" })],
        )}
      />,
    );
    expect(screen.getByTestId("claim-sentence").textContent).toContain("Half-supported claim.");
    expect(chipNumbers()).toEqual(["1"]);
    expect(sourceNumbers()).toEqual(["1"]);
  });
});

// --- quotes beside sources ----------------------------------------------------------

describe("exact quotes beside document/page", () => {
  it("renders long and multilingual quotes in full", () => {
    const longQuote = "x".repeat(300);
    const hindiQuote = "रीकॉल@8 लक्ष्य 0.90 है और आधार उसने पूरा किया।";
    render(
      <AnswerCard
        data={answer(
          [
            [
              claim("Long quote claim.", ["C1"], { claim_index: 0 }),
              claim("Hindi quote claim.", ["C2"], { claim_index: 1 }),
            ],
          ],
          [
            citation(0, "C1", { quote: longQuote }),
            citation(1, "C2", { quote: hindiQuote }),
          ],
        )}
      />,
    );
    const quotes = screen.getAllByTestId("source-quote");
    expect(quotes).toHaveLength(2);
    expect(quotes[0].textContent).toContain(longQuote);
    expect(quotes[1].textContent).toContain(hindiQuote);
  });
});