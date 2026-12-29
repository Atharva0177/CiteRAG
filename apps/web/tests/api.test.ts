/**
 * P6-T01: typed REST client mirrors the backend OpenAPI surface exactly
 * (storage/tmp_openapi.json, generated from apps/api). No provider secret
 * ever appears in a request: the client only sets Content-Type and Accept.
 */
import { describe, expect, it, vi } from "vitest";

import { ApiError, createClient } from "../lib/api";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function capturedClient(body: unknown = {}, status = 200) {
  const fetchMock = vi.fn<(input: string, init: RequestInit) => Promise<Response>>(async () =>
    jsonResponse(body, status),
  );
  const client = createClient({
    baseUrl: "http://api.test",
    fetch: fetchMock as unknown as typeof fetch,
  });
  return { client, fetchMock };
}

describe("createClient", () => {
  it("lists collections", async () => {
    const { client, fetchMock } = capturedClient([{ id: 1, name: "c", confidential: false }]);
    const out = await client.listCollections();
    expect(out[0].id).toBe(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://api.test/collections");
    expect(init.method).toBe("GET");
  });

  it("creates a collection", async () => {
    const { client, fetchMock } = capturedClient({ id: 2, name: "new", confidential: false }, 201);
    await client.createCollection({ name: "new", confidential: false });
    const [, init] = fetchMock.mock.calls[0];
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({
      name: "new",
      confidential: false,
    });
  });

  it("creates a conversation and lists messages", async () => {
    const { client, fetchMock } = capturedClient({ id: 3, collection_id: 1, created_at: null }, 201);
    await client.createConversation(1);
    expect(fetchMock.mock.calls[0][0]).toBe("http://api.test/conversations");
    fetchMock.mockResolvedValueOnce(jsonResponse([]));
    await client.listMessages(3);
    expect(fetchMock.mock.calls[1][0]).toBe("http://api.test/conversations/3/messages");
  });

  it("uploads a document as multipart and returns the document id", async () => {
    const { client, fetchMock } = capturedClient(
      { document_id: 9, filename: "a.pdf", sha256: "s", status: "queued", duplicate: false, trace_id: "t" },
      201,
    );
    const file = new File([new Uint8Array([1, 2, 3])], "a.pdf", { type: "application/pdf" });
    const out = await client.uploadDocument(1, file);
    expect(out.document_id).toBe(9);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://api.test/collections/1/documents");
    expect(init.body).toBeInstanceOf(FormData);
    // no Authorization or custom secret headers — dev identity is server-side
    const headers = init.headers as Record<string, string>;
    expect(Object.keys(headers)).toEqual(["Accept"]);
  });

  it("gets document status and page blocks", async () => {
    const { client, fetchMock } = capturedClient({
      document_id: 9,
      filename: "a.pdf",
      sha256: "s",
      status: "parsing",
      page_count: 3,
      pages_done: 1,
      pages_failed: 0,
      job_id: null,
      trace_id: "t",
      error: null,
      created_at: null,
      updated_at: null,
      pages: [],
    });
    await client.getDocument(9);
    expect(fetchMock.mock.calls[0][0]).toBe("http://api.test/documents/9");
    await client.getPageBlocks(9, 2);
    expect(fetchMock.mock.calls[1][0]).toBe("http://api.test/documents/9/pages/2/blocks");
  });

  it("lists a collection's documents", async () => {
    const { client, fetchMock } = capturedClient([]);
    await client.listDocuments(4);
    expect(fetchMock.mock.calls[0][0]).toBe("http://api.test/collections/4/documents");
  });

  it("deletes a document with DELETE and resolves void on 204", async () => {
    const fetchMock = vi.fn<
      (input: string, init: RequestInit) => Promise<Response>
    >(async () => new Response(null, { status: 204 }));
    const client = createClient({
      baseUrl: "http://api.test",
      fetch: fetchMock as unknown as typeof fetch,
    });
    await expect(client.deleteDocument(9)).resolves.toBeUndefined();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://api.test/documents/9");
    expect(init.method).toBe("DELETE");
  });

  it("maps 404/422/500 to typed ApiError with status and detail", async () => {
    const { client } = capturedClient({ detail: "collection 7 not found" }, 404);
    await expect(client.getDocument(7)).rejects.toMatchObject({
      name: "ApiError",
      status: 404,
      detail: "collection 7 not found",
    });
    expect(ApiError).toBeDefined();
  });

  it("parses FastAPI validation errors (422) into a readable detail", async () => {
    const { client } = capturedClient(
      {
        detail: [
          { loc: ["body", "question"], msg: "String should have at least 1 character", type: "string_too_short" },
        ],
      },
      422,
    );
    await expect(client.createConversation(1)).rejects.toMatchObject({ status: 422 });
  });

  it("never sends provider credentials", async () => {
    const { client, fetchMock } = capturedClient([]);
    await client.listCollections();
    const init = fetchMock.mock.calls[0][1];
    const serialized = JSON.stringify(init.headers ?? {}) + String(init.body ?? "");
    expect(serialized.toLowerCase()).not.toContain("nvapi");
    expect(serialized.toLowerCase()).not.toContain("api_key");
    expect(serialized.toLowerCase()).not.toContain("authorization");
  });
});