/**
 * @vitest-environment jsdom
 */
/**
 * P6-T06: sanitized table side panel (FR-UI-6, D-F05).
 *
 * The panel renders stored table HTML beside the highlighted PDF page:
 * allowlist-sanitized, one section per stored block (row-split chunks repeat
 * their header, so each self-contained table keeps its alignment), wide-table
 * scrolling, multilingual cells, an honest flattened-text fallback, and the
 * verbatim quote beside the table.
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PdfViewer } from "@/components/pdf/viewer";
import { TablePanel } from "@/components/pdf/table_panel";
import type { ResolvedBlock } from "@/lib/types";

// Hoisted pdf.js mocks for the viewer-integration specs (same contract the
// T05 viewer tests own: getDocument → promise, getPage → getViewport/render).
const pdfMocks = vi.hoisted(() => {
  const page = {
    getViewport: ({ scale }: { scale: number }) => ({ scale, width: 300 * scale, height: 400 * scale }),
    render: vi.fn(() => ({ promise: Promise.resolve(), cancel: vi.fn() })),
  };
  const doc = { numPages: 2, getPage: vi.fn(async () => page) };
  return {
    doc,
    getDocument: vi.fn(() => ({ promise: Promise.resolve(doc), destroy: vi.fn() })),
  };
});

vi.mock("pdfjs-dist", () => ({
  GlobalWorkerOptions: { workerSrc: "" },
  getDocument: pdfMocks.getDocument,
}));

function tableBlock(blockId: number, pageNo: number, html: string | null, text: string | null = null): ResolvedBlock {
  return {
    block_id: blockId,
    page_no: pageNo,
    order_idx: 0,
    class: "table",
    bbox_pdf: [60, 100, 240, 180],
    bbox_px: null,
    html,
    text,
  };
}

const SIMPLE_TABLE =
  "<table><thead><tr><th>A</th><th>B</th></tr></thead>" +
  "<tbody><tr><td>1</td><td>2</td></tr></tbody></table>";

afterEach(cleanup);

describe("TablePanel", () => {
  it("renders the sanitized table for the current page", () => {
    render(<TablePanel blocks={[tableBlock(3, 1, SIMPLE_TABLE)]} currentPage={1} quote={null} />);
    const panel = screen.getByTestId("table-panel");
    expect(panel).not.toBeNull();
    const block = screen.getByTestId("table-block");
    expect(block.getAttribute("data-block-id")).toBe("3");
    expect(block.getAttribute("data-page")).toBe("1");
    expect(block.textContent).toContain("A");
    expect(block.querySelector("th")).not.toBeNull();
    expect(block.querySelector("td")).not.toBeNull();
  });

  it("shows page/region context beside the table", () => {
    render(<TablePanel blocks={[tableBlock(3, 2, SIMPLE_TABLE)]} currentPage={2} quote={null} />);
    const block = screen.getByTestId("table-block");
    expect(block.textContent).toContain("page 2");
    expect(block.textContent).toContain("block 3");
  });

  it("never renders unsafe markup — script content and handlers are gone", () => {
    const malicious =
      "<table><tr><td onclick=\"steal()\">1</td></tr></table>" +
      "<script>alert('xss')</script>" +
      '<a href="javascript:bad()">link</a>';
    const { container } = render(
      <TablePanel blocks={[tableBlock(3, 1, malicious)]} currentPage={1} quote={null} />,
    );
    expect(container.querySelector("script")).toBeNull();
    expect(container.innerHTML).not.toContain("alert");
    expect(container.innerHTML).not.toContain("onclick");
    expect(container.innerHTML).not.toContain("javascript:");
    expect(screen.getByTestId("table-block").textContent).toContain("1");
  });

  it("wraps wide tables in a horizontally scrollable region", () => {
    render(<TablePanel blocks={[tableBlock(3, 1, SIMPLE_TABLE)]} currentPage={1} quote={null} />);
    const scroll = screen.getByTestId("table-scroll");
    expect(scroll.style.overflowX).toBe("auto");
  });

  it("keeps multilingual cell text intact", () => {
    const html =
      "<table><tr><th>सेवा</th><th>मदद</th></tr><tr><td>ডেটা</td><td>Help</td></tr></table>";
    render(<TablePanel blocks={[tableBlock(3, 1, html)]} currentPage={1} quote={null} />);
    const text = screen.getByTestId("table-block").textContent ?? "";
    expect(text).toContain("सेवा");
    expect(text).toContain("ডেটা");
  });

  it("falls back to flattened text when no safe table can be rendered", () => {
    // Text disguised as a table citation: no table structure survives.
    render(<TablePanel blocks={[tableBlock(3, 1, "<p>no table here</p>")]} currentPage={1} quote={null} />);
    const fallback = screen.getByTestId("table-fallback");
    expect(fallback.textContent).toContain("no table here");
    expect(fallback.textContent).not.toContain("<");
    expect(screen.queryByTestId("table-block")).toBeNull();
  });

  it("shows the verbatim quote beside the table", () => {
    render(
      <TablePanel
        blocks={[tableBlock(3, 1, SIMPLE_TABLE)]}
        currentPage={1}
        quote="the cited sentence"
      />,
    );
    expect(screen.getByTestId("table-quote").textContent).toContain("the cited sentence");
  });

  it("keeps repeated headers aligned across row-split chunks", () => {
    // Row-split table chunks each repeat the header (D-F05): both parts are
    // stored blocks on the page and must render as two aligned sections.
    const part0 =
      "<table><thead><tr><th>A</th><th>B</th></tr></thead><tbody><tr><td>1</td><td>2</td></tr></tbody></table>";
    const part1 =
      "<table><thead><tr><th>A</th><th>B</th></tr></thead><tbody><tr><td>3</td><td>4</td></tr></tbody></table>";
    render(
      <TablePanel
        blocks={[tableBlock(3, 1, part0), tableBlock(4, 1, part1)]}
        currentPage={1}
        quote={null}
      />,
    );
    const blocks = screen.getAllByTestId("table-block");
    expect(blocks).toHaveLength(2);
    expect(blocks[0].querySelectorAll("th")).toHaveLength(2);
    expect(blocks[1].querySelectorAll("th")).toHaveLength(2);
    expect(blocks[0].textContent).toContain("1");
    expect(blocks[1].textContent).toContain("4");
  });

  it("renders the stored block text as an honest fallback when html is NULL", () => {
    // P6-T07/UC2: every table block in the gold corpus was parsed without
    // structured HTML (blocks.html is NULL corpus-wide). The panel must not
    // stay empty — the stored block text is the honest fallback source.
    const latex =
      "\\begin{tabular}{cccc}\nTenure & Accrual \\\\\n3 to 5 & 22 days \\\\\n\\end{tabular}";
    render(<TablePanel blocks={[tableBlock(317, 1, null, latex)]} currentPage={1} quote={null} />);
    const fallback = screen.getByTestId("table-fallback");
    expect(fallback.textContent).toContain("3 to 5");
    expect(fallback.textContent).toContain("22 days");
    expect(screen.queryByTestId("table-block")).toBeNull();
  });

  it("renders nothing for a table block with neither html nor text", () => {
    const { container } = render(
      <TablePanel blocks={[tableBlock(317, 1, null)]} currentPage={1} quote={null} />,
    );
    expect(container.firstChild).toBeNull();
  });

  it("never falls back to non-table block text", () => {
    // Row-split/continuation chunks can carry narrative blocks; their text is
    // not a table render and must not appear in the table panel.
    const narrative: ResolvedBlock = {
      block_id: 63,
      page_no: 1,
      order_idx: 0,
      class: "Text",
      bbox_pdf: [60, 100, 240, 180],
      bbox_px: null,
      html: null,
      text: "Employees accrue 22 days per year.",
    };
    const { container } = render(
      <TablePanel blocks={[narrative]} currentPage={1} quote={null} />,
    );
    expect(container.firstChild).toBeNull();
  });

  it("renders nothing when the current page has no table blocks", () => {
    const { container } = render(
      <TablePanel
        blocks={[tableBlock(3, 2, SIMPLE_TABLE), tableBlock(9, 1, null)]}
        currentPage={1}
        quote={null}
      />,
    );
    expect(container.firstChild).toBeNull();
  });

  it("closes via the close button", () => {
    const onClose = vi.fn();
    render(
      <TablePanel blocks={[tableBlock(3, 1, SIMPLE_TABLE)]} currentPage={1} quote={null} onClose={onClose} />,
    );
    fireEvent.click(screen.getByTestId("table-close"));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe("TablePanel inside PdfViewer", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  function stubFetch() {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(8) }) as Response),
    );
  }

  async function renderViewer(blocks: ResolvedBlock[], props: Partial<Parameters<typeof PdfViewer>[0]> = {}) {
    stubFetch();
    const result = render(
      <PdfViewer
        documentId={11}
        pageNo={1}
        blocks={blocks}
        highlightBlockId={blocks[0]?.block_id ?? null}
        quote={null}
        fileUrl="http://127.0.0.1:8000/documents/11/file"
        {...props}
      />,
    );
    await waitFor(() => expect(screen.queryByTestId("viewer-loading")).toBeNull());
    return result;
  }

  it("shows the table panel beside the highlighted page", async () => {
    await renderViewer([tableBlock(3, 1, SIMPLE_TABLE)]);
    expect(screen.getByTestId("pdf-viewer")).not.toBeNull();
    expect(screen.getByTestId("table-panel")).not.toBeNull();
  });

  it("hides the panel on a page without table blocks", async () => {
    await renderViewer([tableBlock(3, 1, SIMPLE_TABLE)]);
    expect(screen.getByTestId("table-panel")).not.toBeNull();
    fireEvent.click(screen.getByTestId("viewer-next"));
    await waitFor(() => expect(screen.getByTestId("viewer-page").textContent).toBe("Page 2 of 2"));
    expect(screen.queryByTestId("table-panel")).toBeNull();
  });

  it("closes the panel without closing the viewer", async () => {
    await renderViewer([tableBlock(3, 1, SIMPLE_TABLE)]);
    fireEvent.click(screen.getByTestId("table-close"));
    expect(screen.queryByTestId("table-panel")).toBeNull();
    expect(screen.getByTestId("pdf-viewer")).not.toBeNull();
  });
});