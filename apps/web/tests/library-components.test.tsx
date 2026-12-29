/**
 * @vitest-environment jsdom
 */
/**
 * P6-T02: library component contracts — the seven ingestion states,
 * honest empty/loading/error states, two-step explicit delete, and
 * server-error text mapping (415/413/409 D-P1-03).
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CollectionPicker } from "@/components/collections/collection-picker";
import { DocumentList } from "@/components/documents/document-list";
import { DocumentRow } from "@/components/documents/document-row";
import {
  isKnownState,
  isTerminalState,
  statusLabel,
  StatusBadge,
} from "@/components/documents/status-badge";
import { uploadErrorText } from "@/components/documents/upload-error";
import { ApiError } from "@/lib/api";
import { DOCUMENT_STATES, type DocumentSummary } from "@/lib/types";

afterEach(cleanup);

function summary(overrides: Partial<DocumentSummary> = {}): DocumentSummary {
  return {
    document_id: 9,
    sha256: "ab".repeat(32),
    filename: "paper.pdf",
    status: "queued",
    page_count: 0,
    pages_done: 0,
    pages_failed: 0,
    created_at: null,
    updated_at: null,
    ...overrides,
  };
}

describe("status labels", () => {
  it("labels all seven ingestion states and flags terminality", () => {
    expect(DOCUMENT_STATES).toHaveLength(7);
    for (const state of DOCUMENT_STATES) {
      expect(statusLabel(state)).toMatch(/\S/);
      expect(isKnownState(state)).toBe(true);
    }
    expect(isTerminalState("indexed")).toBe(true);
    expect(isTerminalState("failed")).toBe(true);
    for (const state of ["queued", "rendering", "parsing", "chunking", "embedding"]) {
      expect(isTerminalState(state)).toBe(false);
    }
  });

  it("passes unknown states through instead of hiding them", () => {
    expect(statusLabel("weird-state")).toBe("weird-state");
    expect(isKnownState("weird-state")).toBe(false);
  });

  it("badge exposes its state for styling and tests", () => {
    render(<StatusBadge state="parsing" />);
    const badge = screen.getByTestId("status-badge");
    expect(badge.textContent).toBe("Parsing");
    expect(badge.getAttribute("data-state")).toBe("parsing");
  });
});

describe("uploadErrorText", () => {
  it("maps 415 to a type message", () => {
    const err = new ApiError(415, "unsupported media type", null);
    expect(uploadErrorText(err)).toContain("PDF, PNG, or JPG");
  });

  it("maps 413 to the MiB limit", () => {
    const err = new ApiError(413, "file too large", null);
    expect(uploadErrorText(err)).toContain("50 MiB");
  });

  it("maps 409 duplicates to the D-P1-03 reject message with the existing id", () => {
    const err = new ApiError(409, "duplicate", {
      detail: { message: "duplicate sha256 in this collection (D-P1-03: reject, not link)", existing_document_id: 7 },
    });
    const text = uploadErrorText(err);
    expect(text).toContain("already exists");
    expect(text).toContain("#7");
  });

  it("falls back to the ApiError detail and plain errors", () => {
    expect(uploadErrorText(new ApiError(500, "boom", null))).toBe("boom");
    expect(uploadErrorText(new Error("network down"))).toBe("network down");
    expect(uploadErrorText("nonsense")).toBe("Upload failed.");
  });
});

describe("DocumentRow delete flow", () => {
  it("requires an explicit confirm and reports the id", () => {
    const onDelete = vi.fn();
    render(<DocumentRow doc={summary()} busy={false} onDelete={onDelete} />);
    fireEvent.click(screen.getByTestId("delete-button"));
    expect(onDelete).not.toHaveBeenCalled(); // first click only arms the confirm
    fireEvent.click(screen.getByTestId("confirm-delete"));
    expect(onDelete).toHaveBeenCalledWith(9);
  });

  it("cancel returns to the plain Delete button without calling anything", () => {
    const onDelete = vi.fn();
    render(<DocumentRow doc={summary()} busy={false} onDelete={onDelete} />);
    fireEvent.click(screen.getByTestId("delete-button"));
    fireEvent.click(screen.getByTestId("cancel-delete"));
    expect(screen.getByTestId("delete-button")).toBeDefined();
    expect(screen.queryByTestId("confirm-delete")).toBeNull();
    expect(onDelete).not.toHaveBeenCalled();
  });

  it("disables both confirm buttons while the delete is pending", () => {
    // real flow: Delete arms the confirm while not busy, then the parent
    // flips busy=true once the request starts — the confirm must lock.
    const { rerender } = render(<DocumentRow doc={summary()} busy={false} onDelete={vi.fn()} />);
    fireEvent.click(screen.getByTestId("delete-button"));
    rerender(<DocumentRow doc={summary()} busy={true} onDelete={vi.fn()} />);
    expect(screen.getByTestId("confirm-delete")).toHaveProperty("disabled", true);
    expect(screen.getByTestId("cancel-delete")).toHaveProperty("disabled", true);
  });

  it("shows page progress and a partial-failure alert", () => {
    render(
      <DocumentRow
        doc={summary({ status: "parsing", page_count: 3, pages_done: 1, pages_failed: 1 })}
        busy={false}
        onDelete={vi.fn()}
      />,
    );
    expect(screen.getByTestId("page-progress").textContent).toBe("1/3 pages (1 failed)");
    expect(screen.getByRole("alert").textContent).toContain("1 page failed");
  });
});

describe("DocumentList states", () => {
  it("shows loading, empty, and error states truthfully", () => {
    const { unmount } = render(
      <DocumentList documents={[]} loading={true} error={null} busyId={null} onDelete={vi.fn()} onRetry={vi.fn()} />,
    );
    expect(screen.getByTestId("documents-loading")).toBeDefined();
    unmount();

    render(
      <DocumentList documents={[]} loading={false} error={null} busyId={null} onDelete={vi.fn()} onRetry={vi.fn()} />,
    );
    expect(screen.getByTestId("documents-empty").textContent).toContain("No documents yet");
    unmount();

    render(
      <DocumentList
        documents={[]}
        loading={false}
        error="API 500: boom"
        busyId={null}
        onDelete={vi.fn()}
        onRetry={vi.fn()}
      />,
    );
    expect(screen.getByTestId("documents-error").textContent).toContain("boom");
    expect(screen.getByRole("button", { name: "Retry" })).toBeDefined();
  });

  it("renders one row per document with the pending row busy", () => {
    render(
      <DocumentList
        documents={[summary({ document_id: 1 }), summary({ document_id: 2, filename: "b.pdf" })]}
        loading={false}
        error={null}
        busyId={2}
        onDelete={vi.fn()}
        onRetry={vi.fn()}
      />,
    );
    expect(screen.getAllByTestId("document-row")).toHaveLength(2);
    const rows = screen.getAllByTestId("document-row");
    expect(rows[0].querySelector("[data-testid='delete-button']")).not.toBeNull();
    // row 2 is busy: its delete button starts disabled
    expect(rows[1].querySelector("[data-testid='delete-button']")).toHaveProperty("disabled", true);
  });
});

describe("CollectionPicker", () => {
  it("selects collections and submits the create form with the name trimmed", () => {
    const onSelect = vi.fn();
    const onCreate = vi.fn();
    render(
      <CollectionPicker
        collections={[{ id: 1, name: "papers", confidential: false }, { id: 2, name: "secrets", confidential: true }]}
        selectedId={1}
        onSelect={onSelect}
        onCreate={onCreate}
        creating={false}
        error={null}
      />,
    );
    fireEvent.click(screen.getByTestId("collection-option-2"));
    expect(onSelect).toHaveBeenCalledWith(2);
    expect(screen.getByText("secrets (confidential)")).toBeDefined();

    fireEvent.change(screen.getByLabelText("New collection"), { target: { value: "  drafts  " } });
    fireEvent.click(screen.getByTestId("collection-create"));
    expect(onCreate).toHaveBeenCalledWith("drafts", false);
  });

  it("shows the empty state and create errors", () => {
    render(
      <CollectionPicker
        collections={[]}
        selectedId={null}
        onSelect={vi.fn()}
        onCreate={vi.fn()}
        creating={false}
        error="API 409: collection name 'x' already exists"
      />,
    );
    expect(screen.getByTestId("collections-empty")).toBeDefined();
    expect(screen.getByTestId("collection-error").textContent).toContain("already exists");
  });
});