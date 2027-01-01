"use client";

/**
 * P6-T05: pdf.js viewer for a cited document region (FR-UI-4, D-F04).
 *
 * - the file streams from GET /documents/{id}/file (documentFileUrl);
 * - overlays are bbox_pdf × viewport.scale in display space — no rotation,
 *   landscape, or dpi math (see lib/pdf_geometry.ts);
 * - navigation: prev/next, first/last jump, zoom in ×1.25 steps clamped to
 *   [0.5, 4];
 * - honest states: loading, error with retry, and no overlay rather than a
 *   wrong box when a bbox is malformed.
 *
 * The pdf.js worker is copied into public/ by scripts/copy-pdf-worker.mjs
 * (postinstall), so it is version-pinned by the lockfile and never fetched
 * from a CDN.
 */

import { GlobalWorkerOptions, getDocument } from "pdfjs-dist";
import type { PDFDocumentLoadingTask, PDFDocumentProxy, RenderTask } from "pdfjs-dist";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { BlockOverlay } from "@/components/pdf/highlight";
import { TablePanel } from "@/components/pdf/table_panel";
import { blockViewportRect, blocksByPage } from "@/lib/pdf_geometry";
import type { ResolvedBlock } from "@/lib/types";

GlobalWorkerOptions.workerSrc = "/pdf.worker.min.mjs";

const ZOOM_STEP = 1.25;
const MIN_SCALE = 0.5;
const MAX_SCALE = 4;

export interface PdfViewerProps {
  documentId: number;
  /** Page to open on — the citation's page, clamped to the document. */
  pageNo: number;
  /** Resolved blocks of the cited chunk (may span pages). */
  blocks: ResolvedBlock[];
  /** Block the opened citation points at; null = no highlight. */
  highlightBlockId: number | null;
  quote: string | null;
  fileUrl: string;
  onClose?: () => void;
}

type Status = "loading" | "ready" | "error";

export function PdfViewer({
  documentId,
  pageNo,
  blocks,
  highlightBlockId,
  quote,
  fileUrl,
  onClose,
}: PdfViewerProps) {
  const [status, setStatus] = useState<Status>("loading");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [pdfDoc, setPdfDoc] = useState<PDFDocumentProxy | null>(null);
  const [numPages, setNumPages] = useState(0);
  const [currentPage, setCurrentPage] = useState(() => Math.max(1, pageNo));
  const [scale, setScale] = useState(1);
  // P6-T06: the table side panel can be dismissed independently of the
  // viewer; a fresh document (or retry) brings it back.
  const [tableDismissed, setTableDismissed] = useState(false);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  // Load: fetch the file once per (fileUrl, reloadKey). The loading task owns
  // the worker — destroying it on cleanup keeps unmount and retry leak-free.
  useEffect(() => {
    let cancelled = false;
    let task: PDFDocumentLoadingTask | null = null;
    setStatus("loading");
    setErrorMsg(null);
    setTableDismissed(false);
    void (async () => {
      try {
        const res = await fetch(fileUrl);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.arrayBuffer();
        const loadingTask = getDocument({ data });
        task = loadingTask;
        const doc: PDFDocumentProxy = await loadingTask.promise;
        if (cancelled) return;
        setPdfDoc(doc);
        setNumPages(doc.numPages);
        setCurrentPage(Math.min(Math.max(1, pageNo), doc.numPages));
        setStatus("ready");
      } catch {
        if (!cancelled) {
          setErrorMsg("Could not load the document.");
          setStatus("error");
        }
      }
    })();
    return () => {
      cancelled = true;
      if (task) void task.destroy();
    };
  }, [fileUrl, pageNo, reloadKey]);

  // Render the current page at the current zoom. Device pixel ratio goes
  // through the render transform (canvas backing store), never the layout.
  useEffect(() => {
    if (pdfDoc === null || status !== "ready") return;
    let cancelled = false;
    let renderTask: RenderTask | null = null;
    void (async () => {
      try {
        const page = await pdfDoc.getPage(currentPage);
        if (cancelled) return;
        const viewport = page.getViewport({ scale });
        const canvas = canvasRef.current;
        if (!canvas) return;
        const ctx = canvas.getContext("2d");
        if (!ctx) return; // jsdom or no 2d context — overlays still work
        const dpr = window.devicePixelRatio || 1;
        canvas.width = Math.floor(viewport.width * dpr);
        canvas.height = Math.floor(viewport.height * dpr);
        canvas.style.width = `${viewport.width}px`;
        canvas.style.height = `${viewport.height}px`;
        renderTask = page.render({
          canvas,
          viewport,
          transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : undefined,
        });
        await renderTask.promise;
      } catch {
        // A cancelled render rejects with the cancel error — benign.
      }
    })();
    return () => {
      cancelled = true;
      renderTask?.cancel();
    };
  }, [pdfDoc, currentPage, scale, status]);

  const overlays = useMemo(
    () =>
      (blocksByPage(blocks).get(currentPage) ?? []).map((block) => ({
        block,
        rect: blockViewportRect(block.bbox_pdf, scale),
        highlighted: highlightBlockId !== null && block.block_id === highlightBlockId,
      })),
    [blocks, currentPage, highlightBlockId, scale],
  );

  const goTo = useCallback(
    (page: number) => {
      setCurrentPage(Math.min(Math.max(1, page), Math.max(1, numPages)));
    },
    [numPages],
  );

  const zoom = useCallback((factor: number) => {
    setScale((current) => Math.min(MAX_SCALE, Math.max(MIN_SCALE, current * factor)));
  }, []);

  const navDisabled = status !== "ready";

  return (
    <section data-testid="pdf-viewer" aria-label={`Document ${documentId}`}>
      <div data-testid="viewer-toolbar">
        {onClose !== undefined && (
          <button type="button" data-testid="viewer-close" onClick={onClose}>
            Close
          </button>
        )}
        <button
          type="button"
          data-testid="viewer-first"
          disabled={navDisabled || currentPage <= 1}
          onClick={() => goTo(1)}
        >
          First
        </button>
        <button
          type="button"
          data-testid="viewer-prev"
          disabled={navDisabled || currentPage <= 1}
          onClick={() => goTo(currentPage - 1)}
        >
          Previous
        </button>
        <span data-testid="viewer-page">
          Page {currentPage} of {numPages > 0 ? numPages : "?"}
        </span>
        <button
          type="button"
          data-testid="viewer-next"
          disabled={navDisabled || currentPage >= numPages}
          onClick={() => goTo(currentPage + 1)}
        >
          Next
        </button>
        <button
          type="button"
          data-testid="viewer-last"
          disabled={navDisabled || currentPage >= numPages}
          onClick={() => goTo(numPages)}
        >
          Last
        </button>
        <button
          type="button"
          data-testid="viewer-zoom-out"
          disabled={scale <= MIN_SCALE}
          onClick={() => zoom(1 / ZOOM_STEP)}
        >
          Zoom out
        </button>
        <button
          type="button"
          data-testid="viewer-zoom-in"
          disabled={scale >= MAX_SCALE}
          onClick={() => zoom(ZOOM_STEP)}
        >
          Zoom in
        </button>
      </div>
      {status === "loading" && <p data-testid="viewer-loading">Loading document…</p>}
      {status === "error" && (
        <>
          <p role="alert" data-testid="viewer-error">
            {errorMsg ?? "Could not load the document."}
          </p>
          <button type="button" data-testid="viewer-retry" onClick={() => setReloadKey((k) => k + 1)}>
            Retry
          </button>
        </>
      )}
      {status === "ready" && (
        <div
          data-testid="viewer-body"
          style={{ display: "flex", flexWrap: "wrap", gap: "1rem", alignItems: "flex-start" }}
        >
          <div
            data-testid="pdf-canvas-wrap"
            style={{ position: "relative", display: "inline-block" }}
          >
            <canvas ref={canvasRef} data-testid="pdf-canvas" />
            {overlays.map(({ block, rect, highlighted }) => (
              <BlockOverlay
                key={`${block.page_no}:${block.block_id}`}
                block={block}
                rect={rect}
                highlighted={highlighted}
              />
            ))}
          </div>
          {!tableDismissed && (
            <div style={{ flex: "1 1 320px", minWidth: 0 }}>
              <TablePanel
                blocks={blocks}
                currentPage={currentPage}
                quote={quote}
                onClose={() => setTableDismissed(true)}
              />
            </div>
          )}
        </div>
      )}
      {quote !== null && quote !== "" && <aside data-testid="viewer-quote">{quote}</aside>}
    </section>
  );
}