/**
 * P6-T01: typed REST client for the CiteRAG FastAPI surface (D-F09).
 *
 * Mirrors the backend OpenAPI schema exactly. Development identity is a
 * server-side concern: the browser sends no credentials and no auth headers
 * (PRD §12 Secrets, D-F10) — provider keys never reach this layer at all.
 *
 * Errors are typed: every non-2xx response becomes an `ApiError` carrying
 * the HTTP status and a human-readable detail (FastAPI `detail` strings,
 * validation arrays, or the D-P1-03 duplicate-upload object are all
 * normalized; the raw body stays available for structured handling).
 */

import type {
  Collection,
  CollectionCreate,
  Conversation,
  DocumentStatus,
  DocumentSummary,
  Message,
  PageBlocks,
  UploadResult,
} from "./types";

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;
  /** Raw parsed response body, when JSON (e.g. the 409 duplicate payload). */
  readonly body: unknown;

  constructor(status: number, detail: string, body: unknown) {
    super(`API ${status}: ${detail}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.body = body;
  }
}

export interface ClientOptions {
  /** API origin without trailing slash (lib/config.ts). */
  baseUrl: string;
  /** Injectable for tests; defaults to global fetch. */
  fetch?: typeof fetch;
}

export interface ApiClient {
  listCollections(): Promise<Collection[]>;
  createCollection(body: CollectionCreate): Promise<Collection>;
  createConversation(collectionId: number): Promise<Conversation>;
  listMessages(conversationId: number): Promise<Message[]>;
  uploadDocument(collectionId: number, file: File): Promise<UploadResult>;
  listDocuments(collectionId: number): Promise<DocumentSummary[]>;
  getDocument(documentId: number): Promise<DocumentStatus>;
  getPageBlocks(documentId: number, pageNo: number): Promise<PageBlocks>;
  /** Delete one document (204). Index points, DB row, stored original. */
  deleteDocument(documentId: number): Promise<void>;
  /** Absolute URL of the original file (viewer/pdf.js source, FR-UI-4). */
  documentFileUrl(documentId: number): string;
}

function detailFrom(body: unknown, res: Response): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (typeof item === "object" && item !== null && "msg" in item) {
          return String((item as { msg: unknown }).msg);
        }
        return JSON.stringify(item);
      })
      .join("; ");
  }
  if (typeof detail === "object" && detail !== null && "message" in detail) {
    return String((detail as { message: unknown }).message);
  }
  return res.statusText || `HTTP ${res.status}`;
}

export function createClient(options: ClientOptions): ApiClient {
  const doFetch = options.fetch ?? globalThis.fetch;
  const base = options.baseUrl.replace(/\/+$/, "");

  async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const res = await doFetch(`${base}${path}`, {
      ...init,
      method: init.method ?? "GET",
      headers: { Accept: "application/json", ...(init.headers as Record<string, string> | undefined) },
    });
    if (!res.ok) {
      let body: unknown = null;
      try {
        body = await res.json();
      } catch {
        body = null;
      }
      throw new ApiError(res.status, detailFrom(body, res), body);
    }
    if (res.status === 204) {
      return undefined as T;
    }
    return (await res.json()) as T;
  }

  function jsonRequest<T>(method: string, path: string, body: unknown): Promise<T> {
    return request<T>(path, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  }

  return {
    listCollections: () => request<Collection[]>("/collections"),

    createCollection: (body) => jsonRequest<Collection>("POST", "/collections", body),

    createConversation: (collectionId) =>
      jsonRequest<Conversation>("POST", "/conversations", { collection_id: collectionId }),

    listMessages: (conversationId) =>
      request<Message[]>(`/conversations/${conversationId}/messages`),

    uploadDocument: (collectionId, file) => {
      const form = new FormData();
      // Backend field name is `file` (apps/api/routers/documents.py).
      form.append("file", file);
      // No Content-Type header: fetch sets the multipart boundary itself.
      return request<UploadResult>(`/collections/${collectionId}/documents`, {
        method: "POST",
        body: form,
      });
    },

    listDocuments: (collectionId) =>
      request<DocumentSummary[]>(`/collections/${collectionId}/documents`),

    getDocument: (documentId) => request<DocumentStatus>(`/documents/${documentId}`),

    getPageBlocks: (documentId, pageNo) =>
      request<PageBlocks>(`/documents/${documentId}/pages/${pageNo}/blocks`),

    deleteDocument: (documentId) =>
      request<void>(`/documents/${documentId}`, { method: "DELETE" }),

    documentFileUrl: (documentId) => `${base}/documents/${documentId}/file`,
  };
}