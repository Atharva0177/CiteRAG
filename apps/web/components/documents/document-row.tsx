"use client";

/**
 * P6-T02: one library row. Deletion is a two-step explicit confirm (TASKS
 * acceptance: "destructive action is explicit"), disabled while the request
 * is pending so it can never double-fire.
 */

import { useState } from "react";

import type { DocumentSummary } from "@/lib/types";

import { StatusBadge } from "./status-badge";

export interface DocumentRowProps {
  doc: DocumentSummary;
  /** True while this row's delete request is in flight. */
  busy: boolean;
  onDelete: (documentId: number) => void;
}

function pageProgress(doc: DocumentSummary): string {
  if (doc.page_count === 0) return "no pages yet";
  const parts = `${doc.pages_done}/${doc.page_count} pages`;
  return doc.pages_failed > 0 ? `${parts} (${doc.pages_failed} failed)` : parts;
}

export function DocumentRow({ doc, busy, onDelete }: DocumentRowProps) {
  const [confirming, setConfirming] = useState(false);

  return (
    <li className="document-row" data-testid="document-row" data-document-id={doc.document_id}>
      <span className="document-row__name" title={doc.filename}>
        {doc.filename}
      </span>
      <StatusBadge state={doc.status} />
      <span className="document-row__progress" data-testid="page-progress">
        {pageProgress(doc)}
      </span>
      {doc.pages_failed > 0 && (
        <span className="document-row__failed" role="alert">
          {doc.pages_failed} page{doc.pages_failed === 1 ? "" : "s"} failed
        </span>
      )}
      {confirming ? (
        <span className="document-row__confirm">
          <button type="button" data-testid="confirm-delete" disabled={busy} onClick={() => onDelete(doc.document_id)}>
            {busy ? "Deleting…" : `Delete ${doc.filename}`}
          </button>
          <button type="button" data-testid="cancel-delete" disabled={busy} onClick={() => setConfirming(false)}>
            Cancel
          </button>
        </span>
      ) : (
        <button
          type="button"
          className="document-row__delete"
          data-testid="delete-button"
          disabled={busy}
          onClick={() => setConfirming(true)}
        >
          Delete
        </button>
      )}
    </li>
  );
}