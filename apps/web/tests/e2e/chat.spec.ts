/**
 * P6-T03: Playwright chat coverage on deterministic SSE fixtures — the same
 * `CHAT_SSE_STATES` wire bodies the unit tests drive. No backend, no quota.
 * Asserts the acceptance rules: the original question stays visible, the
 * answer only ever appears after the terminal event, refusals/failures/
 * disconnects/cancels render honest non-answer states, and retry works.
 */
import { expect, test } from "@playwright/test";

import {
  CHAT_SSE_STATES,
  REFUSAL_PAYLOAD,
} from "../fixtures/api-mocks";
import { API, ask, mockChatSurface, openChat, sseRoute } from "./chat-helpers";

test("a verified answer renders with its summary and sources; the question stays visible", async ({
  page,
  context,
}) => {
  await mockChatSurface(context);
  await context.route(`${API}/chat`, sseRoute(CHAT_SSE_STATES.answer));
  await openChat(page);
  await ask(page, "What is the Recall@8 target?");

  const turn = page.getByTestId("turn");
  await expect(turn).toBeVisible();
  await expect(turn.getByTestId("turn-question")).toContainText("Recall@8 target");
  const card = turn.getByTestId("answer-card");
  await expect(card).toBeVisible();
  await expect(card.getByTestId("answer-summary")).toContainText("Recall@8 target is 0.90");
  await expect(card.getByTestId("source-item")).toHaveCount(1);
  await expect(card.getByTestId("source-item")).toContainText("Document 1");
  await expect(card.getByTestId("source-item")).toContainText("page 2");
  await expect(page.getByTestId("status-line")).toHaveCount(0);
});

test("a refusal renders its reason and never an answer", async ({ page, context }) => {
  await mockChatSurface(context);
  await context.route(`${API}/chat`, sseRoute(CHAT_SSE_STATES.refusal));
  await openChat(page);
  await ask(page, "Tell me the confidential secret");

  const turn = page.getByTestId("turn");
  await expect(turn.getByTestId("turn-notice")).toContainText(REFUSAL_PAYLOAD.reason);
  await expect(turn.getByTestId("answer-card")).toHaveCount(0);
});

test("a pipeline failure shows the error and retry produces the answer", async ({ page, context }) => {
  await mockChatSurface(context);
  let calls = 0;
  await context.route(`${API}/chat`, (route) => {
    calls += 1;
    return sseRoute(calls === 1 ? CHAT_SSE_STATES.failure : CHAT_SSE_STATES.answer)(route);
  });
  await openChat(page);
  await ask(page, "Why did the pipeline fail?");

  const error = page.getByTestId("turn-error");
  await expect(error).toContainText("retrieval_error: qdrant unreachable");

  await page.getByTestId("retry-button").first().click();
  await expect(page.getByTestId("answer-card")).toBeVisible();
  expect(calls).toBe(2);
});

test("a stream that ends without a terminal event is reported, never answered", async ({
  page,
  context,
}) => {
  await mockChatSurface(context);
  await context.route(`${API}/chat`, sseRoute(CHAT_SSE_STATES["stream-ended"]));
  await openChat(page);
  await ask(page, "Ghost stream question");

  await expect(page.getByTestId("turn-error")).toContainText(/ended/i);
  await expect(page.getByTestId("answer-card")).toHaveCount(0);
});

test("an unreachable API is an honest transport failure with retry", async ({ page, context }) => {
  await mockChatSurface(context);
  await context.route(`${API}/chat`, (route) => route.abort());
  await openChat(page);
  await ask(page, "Is the server there?");

  await expect(page.getByTestId("turn-error")).toContainText(/could not reach/i);
  await expect(page.getByTestId("answer-card")).toHaveCount(0);
});

test("cancel stops a pending turn and reports no answer was produced", async ({ page, context }) => {
  await mockChatSurface(context);
  await context.route(`${API}/chat`, async (route) => {
    // Hold the response so the cancel lands mid-flight.
    await new Promise((resolve) => setTimeout(resolve, 4000));
    try {
      await sseRoute(CHAT_SSE_STATES.answer)(route);
    } catch {
      // The client already aborted after cancel — the route is gone.
    }
  });
  await openChat(page);
  await ask(page, "Cancel this question");

  const cancelButton = page.getByTestId("cancel-button");
  await expect(cancelButton).toBeVisible();
  await cancelButton.click();

  await expect(page.getByTestId("turn-notice")).toContainText(/cancel/i);
  // The late answer must never surface after a cancel.
  await page.waitForTimeout(4500);
  await expect(page.getByTestId("answer-card")).toHaveCount(0);
  // The input is cleared on submit, so the ask button stays disabled while empty;
  // what matters is that the turn settled and the question box is usable again.
  await expect(page.getByTestId("cancel-button")).toHaveCount(0);
  await expect(page.getByTestId("question-input")).toBeEnabled();
});