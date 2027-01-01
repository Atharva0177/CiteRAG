/**
 * P6-T02: map upload failures to honest user-facing text. Server-enforced
 * errors (415 type, 413 size, 409 duplicate per D-P1-03) are what the user
 * sees; client-side hints only pre-filter the file picker.
 */

import { ApiError } from "@/lib/api";

/** Default cap mirrors config/settings.yaml upload_max_bytes (50 MiB). */
export const DEFAULT_UPLOAD_MAX_BYTES = 52_428_800;

export function uploadErrorText(err: unknown, maxBytes: number = DEFAULT_UPLOAD_MAX_BYTES): string {
  if (err instanceof ApiError) {
    if (err.status === 415) {
      return "Unsupported file type. Upload a PDF, PNG, or JPG.";
    }
    if (err.status === 413) {
      return `File is larger than the ${Math.round(maxBytes / (1024 * 1024))} MiB upload limit.`;
    }
    if (err.status === 409) {
      // D-P1-03: duplicates are rejected, never linked.
      const body = err.body as { detail?: { existing_document_id?: number } } | null;
      const existing = body?.detail?.existing_document_id;
      return existing !== undefined
        ? `A document with identical content already exists in this collection (document #${existing}).`
        : "A document with identical content already exists in this collection.";
    }
    return err.detail;
  }
  return err instanceof Error ? err.message : "Upload failed.";
}