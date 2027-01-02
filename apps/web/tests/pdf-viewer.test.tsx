/**
 * @vitest-environment jsdom
 */
/**
 * P6-T05: pdf.js viewer navigation + bbox overlays (FR-UI-4, D-F04).
 *
 * pdfjs-dist and fetch are mocked: the tests own the wire contract
 * (getDocument / getPage / getViewport / render / destroy), the component owns
 * navigation, zoom, overlay geometry, and honest load states. jsdom has no
 * 2d context, so rendering is skipped — overlays are asserted via their CSS
 * geometry, which is exactly bbox_pdf × scale.
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PdfViewer } from "@/components/pdf/viewer";
import type { ResolvedBlock } from "@/lib/types";

// Hoisted so the vi.mock factory and the tests share one fake document.
const mocks = vi.hoisted(() => {
  const page = {
    getViewport: ({ scale }: { scale: number }) => ({
      scale,
      width: 300 * scale,
      height: 400 * scale,
    }),
    render: vi.fn(() => ({ promise: Promise.resolve(), cancel: vi.fn() })),
  };
  const doc = {
    numPages: 2,
    getPage: vi.fn(async () => page),
  };
  // pdf.js v6: the loading task owns the worker — destroy() lives on it.
  const taskDestroy = vi.fn();
  return { page, doc, taskDestroy };
});

vi.mock("pdfjs-dist", () => ({
  GlobalWorkerOptions: { workerSrc: "" },
  getDocument: vi.fn(() => ({
    promise: Promise.resolve(mocks.doc),
    destroy: mocks.taskDestroy,
  })),
}));

const FILE_URL = "http://127.0.0.1:8000/documents/11/file";

function okResponse(): Response {
  return { ok: true, arrayBuffer: async () => new ArrayBuffer(8) } as Response;
}

function stubFetch(impl: () => Promise<Response>) {
  const fn = vi.fn(impl);
  vi.stubGlobal("fetch", fn);
  return fn;
}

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

const TWO_PAGES = [block(7, 1, [60, 100, 240, 180]), block(8, 2, [60, 100, 240, 180])];

async function renderViewer(overrides: Partial<ComponentProps<typeof PdfViewer>> = {}) {
  const result = render(
    <PdfViewer
      documentId={11}
      pageNo={1}
      blocks={TWO_PAGES}
      highlightBlockId={7}
      quote="the source quote"
      fileUrl={FILE_URL}
      onClose={vi.fn()}
      {...overrides}
    />,
  );
  await waitFor(() => expect(screen.queryByTestId("viewer-loading")).toBeNull());
  return result;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("PdfViewer loading", () => {
  it("fetches the file, loads the document, and shows the first page", async () => {
    const fetchFn = stubFetch(async () => okResponse());
    render(
      <PdfViewer
        documentId={11}
        pageNo={1}
        blocks={TWO_PAGES}
        highlightBlockId={7}
        quote={null}
        fileUrl={FILE_URL}
      />,
    );
    expect(screen.getByTestId("viewer-loading")).not.toBeNull();
    await waitFor(() => expect(screen.queryByTestId("viewer-loading")).toBeNull());
    expect(fetchFn).toHaveBeenCalledWith(FILE_URL);
    expect(screen.getByTestId("pdf-canvas")).not.toBeNull();
    expect(screen.getByTestId("viewer-page").textContent).toBe("Page 1 of 2");
  });

  it("shows an honest error and retries on demand", async () => {
    let calls = 0;
    const fetchFn = stubFetch(async () => {
      calls += 1;
      if (calls === 1) throw new Error("network down");
      return okResponse();
    });
    render(
      <PdfViewer
        documentId={11}
        pageNo={1}
        blocks={TWO_PAGES}
        highlightBlockId={null}
        quote={null}
        fileUrl={FILE_URL}
      />,
    );
    await waitFor(() => expect(screen.getByTestId("viewer-error")).not.toBeNull());
    fireEvent.click(screen.getByTestId("viewer-retry"));
    await waitFor(() => expect(screen.queryByTestId("viewer-error")).toBeNull());
    expect(fetchFn).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId("pdf-canvas")).not.toBeNull();
  });
});

describe("PdfViewer overlays", () => {
  it("draws the cited block at bbox × scale with highlighted semantics", async () => {
    stubFetch(async () => okResponse());
    await renderViewer();
    const overlay = screen.getByTestId("block-overlay");
    expect(overlay.style.left).toBe("60px");
    expect(overlay.style.top).toBe("100px");
    expect(overlay.style.width).toBe("180px");
    expect(overlay.style.height).toBe("80px");
    expect(overlay.getAttribute("data-block-id")).toBe("7");
    expect(overlay.getAttribute("data-page")).toBe("1");
    expect(overlay.getAttribute("data-highlighted")).toBe("true");
    expect(overlay.getAttribute("aria-label")).toBe("Cited region, block 7, page 1");
  });

  it("zoom scales every overlay edge", async () => {
    stubFetch(async () => okResponse());
    await renderViewer();
    fireEvent.click(screen.getByTestId("viewer-zoom-in"));
    const overlay = screen.getByTestId("block-overlay");
    expect(overlay.style.left).toBe("75px"); // 60 × 1.25
    expect(overlay.style.top).toBe("125px");
    expect(overlay.style.width).toBe("225px"); // 180 × 1.25
    expect(overlay.style.height).toBe("100px"); // 80 × 1.25
  });

  it("draws one overlay per stored block on the same page", async () => {
    stubFetch(async () => okResponse());
    await renderViewer({
      blocks: [block(7, 1, [60, 100, 240, 180]), block(9, 1, [60, 220, 240, 300])],
      highlightBlockId: 7,
    });
    const overlays = screen.getAllByTestId("block-overlay");
    expect(overlays).toHaveLength(2);
    const cited = overlays.find((el) => el.getAttribute("data-block-id") === "7")!;
    const sibling = overlays.find((el) => el.getAttribute("data-block-id") === "9")!;
    expect(cited.getAttribute("data-highlighted")).toBe("true");
    expect(sibling.getAttribute("data-highlighted")).toBe("false");
    expect(sibling.style.top).toBe("220px");
  });

  it("draws no overlay for a malformed bbox — no wrong box", async () => {
    stubFetch(async () => okResponse());
    await renderViewer({ blocks: [block(7, 1, "not-a-bbox"), block(9, 1, [60, 100, 60, 180])] });
    expect(screen.queryByTestId("block-overlay")).toBeNull();
  });

  it("shows the source quote beside the page", async () => {
    stubFetch(async () => okResponse());
    await renderViewer();
    expect(screen.getByTestId("viewer-quote").textContent).toContain("the source quote");
  });
});

describe("PdfViewer navigation", () => {
  it("next/prev swap pages and their overlays", async () => {
    stubFetch(async () => okResponse());
    await renderViewer();
    expect(screen.getByTestId("viewer-prev").hasAttribute("disabled")).toBe(true);
    fireEvent.click(screen.getByTestId("viewer-next"));
    await waitFor(() => expect(screen.getByTestId("viewer-page").textContent).toBe("Page 2 of 2"));
    const overlay = screen.getByTestId("block-overlay");
    expect(overlay.getAttribute("data-block-id")).toBe("8");
    expect(overlay.getAttribute("data-page")).toBe("2");
    expect(screen.getByTestId("viewer-prev").hasAttribute("disabled")).toBe(false);
    fireEvent.click(screen.getByTestId("viewer-prev"));
    await waitFor(() => expect(screen.getByTestId("viewer-page").textContent).toBe("Page 1 of 2"));
    expect(screen.getByTestId("block-overlay").getAttribute("data-block-id")).toBe("7");
  });

  it("jumps straight to the last page for multi-page citations", async () => {
    stubFetch(async () => okResponse());
    await renderViewer();
    fireEvent.click(screen.getByTestId("viewer-last"));
    await waitFor(() => expect(screen.getByTestId("viewer-page").textContent).toBe("Page 2 of 2"));
    expect(screen.getByTestId("block-overlay").getAttribute("data-block-id")).toBe("8");
  });

  it("closes via the close button", async () => {
    stubFetch(async () => okResponse());
    const onClose = vi.fn();
    await renderViewer({ onClose });
    fireEvent.click(screen.getByTestId("viewer-close"));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("destroys the loading task (and its worker) on unmount", async () => {
    stubFetch(async () => okResponse());
    const { unmount } = await renderViewer();
    unmount();
    expect(mocks.taskDestroy).toHaveBeenCalled();
  });
});