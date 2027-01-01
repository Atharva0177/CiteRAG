/**
 * P6-T01: Playwright smoke — the shell serves and navigates; API/SSE states
 * are intercepted with deterministic fixtures (no backend, no quota). Full
 * chat/library UI state coverage lands with T02/T03 on top of these fixtures.
 */
import { expect, test } from "@playwright/test";

import {
  ALL_DOCUMENT_STATES,
  CHAT_SSE_STATES,
  TRACE,
  documentStatus,
  type DocumentState,
} from "../fixtures/api-mocks";

test("home renders the shell with accessible navigation", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "CiteRAG" })).toBeVisible();
  const nav = page.getByRole("navigation", { name: /primary/i });
  await expect(nav.getByRole("link", { name: "Library" })).toBeVisible();
  await expect(nav.getByRole("link", { name: "Chat" })).toBeVisible();
});

test("skip link is reachable by keyboard", async ({ page }) => {
  await page.goto("/");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: /skip to main content/i })).toBeFocused();
});

test("library and chat routes render their placeholders", async ({ page }) => {
  await page.goto("/library");
  await expect(page.getByRole("heading", { name: "Library" })).toBeVisible();
  await page.goto("/chat");
  await expect(page.getByRole("heading", { name: "Chat" })).toBeVisible();
});

test("the mocked /chat endpoint streams the fixture answer state over the wire", async ({
  page,
  context,
}) => {
  await context.route("**/chat", (route) =>
    route.fulfill({
      status: 200,
      headers: { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" },
      body: CHAT_SSE_STATES.answer,
    }),
  );
  await page.goto("/");
  const result = await page.evaluate(async () => {
    const res = await fetch("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ collection_id: 1, conversation_id: 1, question: "q" }),
    });
    const text = await res.text();
    return {
      status: res.status,
      frames: text.split("\n\n").filter((block) => block.startsWith("event:")).length,
      hasAnswer: text.includes("event: answer"),
      trace: text.includes("fixture-trace-0001"),
    };
  });
  expect(result.status).toBe(200);
  expect(result.frames).toBe(6); // 5 stages + 1 terminal
  expect(result.hasAnswer).toBe(true);
  expect(result.trace).toBe(true);
  void TRACE;
});

test("the mocked document endpoint serves all seven ingestion states", async ({
  page,
  context,
}) => {
  await context.route("**/documents/9**", async (route) => {
    const url = new URL(route.request().url());
    const state = (url.searchParams.get("fixture") ?? "queued") as DocumentState;
    await route.fulfill({
      status: 200,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(documentStatus(state)),
    });
  });
  await page.goto("/");
  const states = await page.evaluate(async (seven: string[]) => {
    const seen: string[] = [];
    for (const state of seven) {
      const res = await fetch(`/documents/9?fixture=${state}`);
      const body = (await res.json()) as { status: string };
      seen.push(body.status);
    }
    return seen;
  }, ALL_DOCUMENT_STATES as unknown as string[]);
  expect(states).toEqual([...ALL_DOCUMENT_STATES]);
});