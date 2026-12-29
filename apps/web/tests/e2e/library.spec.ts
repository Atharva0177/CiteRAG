/**
 * P6-T02: Playwright library workflows against deterministic API fixtures
 * (no backend, no quota). Covers the TASKS Verify line: all seven ingestion
 * states, partial page failures, invalid/duplicate upload errors, delete
 * cancel/confirm/error, and collection isolation — plus live polling.
 */
import { expect, test, type Route } from "@playwright/test";

import { ALL_DOCUMENT_STATES } from "../fixtures/api-mocks";

const API = "http://127.0.0.1:8000";

function summary(documentId: number, overrides: Record<string, unknown> = {}) {
  return {
    document_id: documentId,
    sha256: "ab".repeat(32),
    filename: `doc-${documentId}.pdf`,
    status: "queued",
    page_count: 0,
    pages_done: 0,
    pages_failed: 0,
    created_at: "2026-12-29T00:00:00",
    updated_at: "2026-12-29T00:00:00",
    ...overrides,
  };
}

function fulfillJson(route: Route, body: unknown, status = 200) {
  return route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
}

async function mockLibrary(
  context: import("@playwright/test").BrowserContext,
  documents: unknown[],
) {
  await context.route(`${API}/collections`, (route) =>
    fulfillJson(route, [
      { id: 1, name: "papers", confidential: false },
      { id: 2, name: "empty-set", confidential: true },
    ]),
  );
  await context.route(`${API}/collections/1/documents`, (route) => fulfillJson(route, documents));
  await context.route(`${API}/collections/2/documents`, (route) => fulfillJson(route, []));
}

test("all seven ingestion states render with truthful badges", async ({ page, context }) => {
  const docs = ALL_DOCUMENT_STATES.map((state, i) =>
    summary(i + 1, { status: state, filename: `${state}.pdf`, page_count: state === "queued" ? 0 : 2 }),
  );
  await mockLibrary(context, docs);
  await page.goto("/library");
  for (const state of ALL_DOCUMENT_STATES) {
    const badge = page.locator(`[data-testid="status-badge"][data-state="${state}"]`);
    await expect(badge).toBeVisible();
  }
  await expect(page.getByTestId("document-list").locator("li")).toHaveCount(7);
});

test("partial page failure shows an accessible alert", async ({ page, context }) => {
  await mockLibrary(
    context,
    [summary(1, { status: "parsing", page_count: 3, pages_done: 1, pages_failed: 1 })],
  );
  await page.goto("/library");
  await expect(page.getByTestId("page-progress")).toHaveText("1/3 pages (1 failed)");
  // scoped to the row: Next.js injects its own role="alert" route announcer
  await expect(page.getByTestId("document-row").getByRole("alert")).toHaveText("1 page failed");
});

test("collection isolation: switching collections swaps the document list", async ({ page, context }) => {
  await mockLibrary(context, [summary(1, { filename: "only-in-papers.pdf" })]);
  await page.goto("/library");
  await expect(page.getByTestId("document-row")).toHaveCount(1);
  await page.getByTestId("collection-option-2").click();
  await expect(page.getByTestId("documents-empty")).toBeVisible();
  await expect(page.getByTestId("document-row")).toHaveCount(0);
  await page.getByTestId("collection-option-1").click();
  await expect(page.getByTestId("document-row")).toHaveCount(1);
});

test("unsupported upload shows the server-enforced type error", async ({ page, context }) => {
  await mockLibrary(context, []);
  await context.route(`${API}/collections/1/documents`, async (route) => {
    if (route.request().method() === "POST") {
      return fulfillJson(route, { detail: "unsupported magic bytes" }, 415);
    }
    return fulfillJson(route, []);
  });
  await page.goto("/library");
  await page.getByTestId("upload-input").setInputFiles({
    name: "notes.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("hello"),
  });
  await expect(page.getByTestId("upload-error")).toContainText("PDF, PNG, or JPG");
});

test("duplicate upload shows the D-P1-03 reject message with the existing id", async ({ page, context }) => {
  await mockLibrary(context, []);
  await context.route(`${API}/collections/1/documents`, async (route) => {
    if (route.request().method() === "POST") {
      return fulfillJson(
        route,
        { detail: { message: "duplicate sha256 in this collection (D-P1-03: reject, not link)", existing_document_id: 7 } },
        409,
      );
    }
    return fulfillJson(route, []);
  });
  await page.goto("/library");
  await page.getByTestId("upload-input").setInputFiles({
    name: "dupe.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-1.4 dupe"),
  });
  await expect(page.getByTestId("upload-error")).toContainText("already exists");
  await expect(page.getByTestId("upload-error")).toContainText("#7");
});

test("delete requires confirmation: cancel keeps the row, confirm removes it", async ({ page, context }) => {
  let deleted = false;
  await mockLibrary(context, [summary(9), summary(10, { filename: "keep.pdf" })]);
  await context.route(`${API}/collections/1/documents`, async (route) => {
    if (route.request().method() === "GET") {
      return fulfillJson(route, deleted ? [summary(10, { filename: "keep.pdf" })] : [summary(9), summary(10, { filename: "keep.pdf" })]);
    }
    return route.continue();
  });
  await context.route(`${API}/documents/9`, (route) => {
    expect(route.request().method()).toBe("DELETE");
    deleted = true;
    return route.fulfill({ status: 204 });
  });

  await page.goto("/library");
  const row9 = page.getByTestId("document-row").filter({ hasText: "doc-9.pdf" });

  // cancel path
  await row9.getByTestId("delete-button").click();
  await row9.getByTestId("cancel-delete").click();
  await expect(page.getByTestId("document-row")).toHaveCount(2);

  // confirm path
  await row9.getByTestId("delete-button").click();
  await row9.getByTestId("confirm-delete").click();
  await expect(page.getByTestId("document-row")).toHaveCount(1);
  await expect(page.getByTestId("document-row")).toContainText("keep.pdf");
});

test("a failed delete surfaces the error and keeps the row", async ({ page, context }) => {
  await mockLibrary(context, [summary(9)]);
  await context.route(`${API}/documents/9`, (route) =>
    fulfillJson(route, { detail: "index unreachable" }, 502),
  );
  await page.goto("/library");
  const row9 = page.getByTestId("document-row").filter({ hasText: "doc-9.pdf" });
  await row9.getByTestId("delete-button").click();
  await row9.getByTestId("confirm-delete").click();
  // the error replaces the list view with a retry path; the row is NOT gone
  await expect(page.getByTestId("documents-error")).toContainText("index unreachable");
  await page.getByRole("button", { name: "Retry" }).click();
  await expect(page.getByTestId("document-row")).toHaveCount(1);
});

test("ingestion progress polls: a queued document updates to indexed live", async ({ page, context }) => {
  let calls = 0;
  await context.route(`${API}/collections`, (route) =>
    fulfillJson(route, [{ id: 1, name: "papers", confidential: false }]),
  );
  await context.route(`${API}/collections/1/documents`, (route) => {
    calls += 1;
    const doc = calls === 1
      ? summary(1, { status: "parsing", page_count: 2, pages_done: 1 })
      : summary(1, { status: "indexed", page_count: 2, pages_done: 2 });
    return fulfillJson(route, [doc]);
  });
  await page.goto("/library");
  await expect(page.locator('[data-testid="status-badge"][data-state="parsing"]')).toBeVisible();
  // polling stops at terminal states; the second fetch flips the badge
  await expect(page.locator('[data-testid="status-badge"][data-state="indexed"]')).toBeVisible({
    timeout: 10_000,
  });
  expect(calls).toBeGreaterThanOrEqual(2);
});