/**
 * Shared Playwright helpers for the chat surface (P6-T03/T04): the mocked
 * REST surface, an SSE route helper, and the open/ask flow. No backend, no
 * quota — deterministic fixtures only.
 */
import { expect, type BrowserContext, type Page, type Route } from "@playwright/test";

export const API = "http://127.0.0.1:8000";

export const COLLECTIONS = [
  { id: 1, name: "public-papers", confidential: false },
  { id: 2, name: "internal-notes", confidential: true },
];

/** Route the REST surface the chat page needs; /chat is routed per test. */
export async function mockChatSurface(context: BrowserContext) {
  await context.route(`${API}/collections`, (route) =>
    route.request().method() === "POST"
      ? route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(COLLECTIONS[0]) })
      : route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(COLLECTIONS) }),
  );
  await context.route(new RegExp(`${API}/collections/\\d+/documents$`), (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([
        {
          document_id: 11,
          sha256: "ab".repeat(32),
          filename: "recall.pdf",
          status: "indexed",
          page_count: 3,
          pages_done: 3,
          pages_failed: 0,
          created_at: null,
          updated_at: null,
        },
      ]),
    }),
  );
  await context.route(`${API}/conversations`, (route) =>
    route.fulfill({
      status: 201,
      contentType: "application/json",
      body: JSON.stringify({ id: 7, collection_id: 1, created_at: null }),
    }),
  );
  await context.route(new RegExp(`${API}/conversations/\\d+/messages$`), (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: "[]" }),
  );
}

export function sseRoute(body: string) {
  return (route: Route) =>
    route.fulfill({
      status: 200,
      headers: { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" },
      body,
    });
}

export async function openChat(page: Page) {
  await page.goto("/chat");
  await expect(page.getByTestId("collection-select")).toBeVisible();
}

export async function ask(page: Page, question: string) {
  await page.getByTestId("question-input").fill(question);
  await page.getByTestId("ask-button").click();
}