"use client";

/**
 * P6-T03: question scope controls (FR-UI-2) — collection selection and an
 * optional document subset. Nothing checked means the whole collection
 * (`doc_ids: null`); checking documents narrows retrieval to exactly the
 * checked ids. Confidential collections are labelled so the user knows the
 * hosted-call boundary before asking (D-F10).
 */

import { StatusBadge } from "@/components/documents/status-badge";
import type { Collection, DocumentSummary } from "@/lib/types";

export interface ScopeControlsProps {
  collections: Collection[];
  selectedCollectionId: number | null;
  documents: DocumentSummary[];
  checkedDocIds: number[];
  onSelectCollection: (collectionId: number) => void;
  onToggleDocument: (documentId: number) => void;
}

export function ScopeControls({
  collections,
  selectedCollectionId,
  documents,
  checkedDocIds,
  onSelectCollection,
  onToggleDocument,
}: ScopeControlsProps) {
  return (
    <section aria-label="Question scope" data-testid="scope-controls">
      <p>
        <label htmlFor="collection-select">Collection</label>{" "}
        <select
          id="collection-select"
          data-testid="collection-select"
          value={selectedCollectionId ?? ""}
          onChange={(e) => {
            const id = Number(e.target.value);
            if (Number.isFinite(id)) onSelectCollection(id);
          }}
        >
          {collections.map((collection) => (
            <option key={collection.id} value={collection.id}>
              {collection.name}
              {collection.confidential ? " (confidential — local models only)" : ""}
            </option>
          ))}
        </select>
      </p>
      <fieldset data-testid="doc-scope">
        <legend>Documents (none checked = ask across the whole collection)</legend>
        {documents.length === 0 ? (
          <p data-testid="doc-scope-empty">No documents in this collection yet.</p>
        ) : (
          documents.map((doc) => (
            <label key={doc.document_id}>
              <input
                type="checkbox"
                data-testid={`doc-check-${doc.document_id}`}
                checked={checkedDocIds.includes(doc.document_id)}
                onChange={() => onToggleDocument(doc.document_id)}
              />{" "}
              {doc.filename} <StatusBadge state={doc.status} />
            </label>
          ))
        )}
      </fieldset>
    </section>
  );
}