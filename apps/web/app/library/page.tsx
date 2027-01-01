"use client";

/**
 * P6-T02: the library — collection selection, upload with server-enforced
 * error display, live ingestion progress (polling GET while any document is
 * non-terminal), and explicit two-step deletion. Everything is truthful:
 * no success state before server confirmation, polling stops at terminal
 * states, and errors surface with a retry path.
 */

import { useCallback, useEffect, useMemo, useState } from "react";

import { CollectionPicker } from "@/components/collections/collection-picker";
import { DocumentList } from "@/components/documents/document-list";
import { isTerminalState } from "@/components/documents/status-badge";
import { uploadErrorText } from "@/components/documents/upload-error";
import { createClient } from "@/lib/api";
import { loadConfig } from "@/lib/config";
import type { Collection, DocumentSummary } from "@/lib/types";

/** Poll cadence while any document is mid-ingestion (FR-ING-7). */
const POLL_MS = 2500;

export default function LibraryPage() {
  const client = useMemo(
    () => createClient({ baseUrl: loadConfig(process.env).apiBaseUrl }),
    [],
  );

  const [collections, setCollections] = useState<Collection[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [createError, setCreateError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [docsLoading, setDocsLoading] = useState(false);
  const [docsError, setDocsError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);

  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const refreshCollections = useCallback(async () => {
    try {
      const list = await client.listCollections();
      setCollections(list);
      setSelectedId((current) => current ?? list[0]?.id ?? null);
    } catch {
      setCreateError("Could not load collections.");
    }
  }, [client]);

  const refreshDocuments = useCallback(
    async (collectionId: number) => {
      setDocsLoading(true);
      try {
        const list = await client.listDocuments(collectionId);
        setDocuments(list);
        setDocsError(null);
      } catch (err) {
        setDocsError(err instanceof Error ? err.message : "request failed");
      } finally {
        setDocsLoading(false);
      }
    },
    [client],
  );

  useEffect(() => {
    void refreshCollections();
  }, [refreshCollections]);

  useEffect(() => {
    if (selectedId === null) return;
    void refreshDocuments(selectedId);
  }, [selectedId, refreshDocuments]);

  // Live progress: keep polling while any document is mid-ingestion.
  const hasInFlight = documents.some((d) => !isTerminalState(d.status));
  useEffect(() => {
    if (selectedId === null || !hasInFlight) return;
    const timer = setTimeout(() => void refreshDocuments(selectedId), POLL_MS);
    return () => clearTimeout(timer);
  }, [selectedId, documents, hasInFlight, refreshDocuments]);

  async function handleCreate(name: string, confidential: boolean) {
    setCreating(true);
    setCreateError(null);
    try {
      const created = await client.createCollection({ name, confidential });
      setCollections((current) => [...current, created]);
      setSelectedId(created.id);
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : "Could not create collection.");
    } finally {
      setCreating(false);
    }
  }

  async function handleUpload(files: FileList | null) {
    if (!files || files.length === 0 || selectedId === null) return;
    setUploading(true);
    setUploadError(null);
    try {
      for (const file of Array.from(files)) {
        await client.uploadDocument(selectedId, file);
      }
      await refreshDocuments(selectedId);
    } catch (err) {
      setUploadError(uploadErrorText(err));
    } finally {
      setUploading(false);
    }
  }

  async function handleDelete(documentId: number) {
    setBusyId(documentId);
    try {
      await client.deleteDocument(documentId);
      if (selectedId !== null) await refreshDocuments(selectedId);
    } catch (err) {
      setDocsError(err instanceof Error ? err.message : "Delete failed.");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <>
      <h1>Library</h1>
      <CollectionPicker
        collections={collections}
        selectedId={selectedId}
        onSelect={setSelectedId}
        onCreate={handleCreate}
        creating={creating}
        error={createError}
      />
      {selectedId !== null && (
        <section aria-label="Documents" data-testid="documents-section">
          <h2>Documents</h2>
          <p>
            <label htmlFor="upload-input" data-testid="upload-label">
              Upload PDF, PNG, or JPG (max 50 MiB each)
            </label>
            <input
              id="upload-input"
              data-testid="upload-input"
              type="file"
              accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
              disabled={uploading}
              onChange={(e) => {
                void handleUpload(e.target.files);
                e.target.value = ""; // same file can be re-picked after a failure
              }}
            />
            {uploading && (
              <span role="status" aria-live="polite" data-testid="upload-status">
                Uploading…
              </span>
            )}
          </p>
          {uploadError !== null && (
            <p role="alert" data-testid="upload-error">
              {uploadError}
            </p>
          )}
          <DocumentList
            documents={documents}
            loading={docsLoading}
            error={docsError}
            busyId={busyId}
            onDelete={handleDelete}
            onRetry={() => selectedId !== null && void refreshDocuments(selectedId)}
          />
        </section>
      )}
    </>
  );
}