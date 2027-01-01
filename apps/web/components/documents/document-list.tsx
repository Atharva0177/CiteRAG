"use client";

/**
 * P6-T02: the document list with explicit empty/loading/error states —
 * no success state is ever shown before server confirmation (TASKS
 * acceptance), and load failures surface a retry affordance.
 */

import type { DocumentSummary } from "@/lib/types";

import { DocumentRow } from "./document-row";

export interface DocumentListProps {
  documents: DocumentSummary[];
  loading: boolean;
  error: string | null;
  /** Document id with an in-flight delete (disables its buttons). */
  busyId: number | null;
  onDelete: (documentId: number) => void;
  onRetry: () => void;
}

export function DocumentList({ documents, loading, error, busyId, onDelete, onRetry }: DocumentListProps) {
  if (loading) {
    return (
      <p role="status" aria-live="polite" data-testid="documents-loading">
        Loading documents…
      </p>
    );
  }
  if (error !== null) {
    return (
      <div data-testid="documents-error">
        <p role="alert">Could not load documents: {error}</p>
        <button type="button" onClick={onRetry}>
          Retry
        </button>
      </div>
    );
  }
  if (documents.length === 0) {
    return (
      <p data-testid="documents-empty">No documents yet — upload a PDF, PNG, or JPG to get started.</p>
    );
  }
  return (
    <ul className="document-list" data-testid="document-list">
      {documents.map((doc) => (
        <DocumentRow key={doc.document_id} doc={doc} busy={busyId === doc.document_id} onDelete={onDelete} />
      ))}
    </ul>
  );
}