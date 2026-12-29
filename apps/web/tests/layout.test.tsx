// @vitest-environment jsdom
/**
 * P6-T01: accessible base layout — skip link, landmark nav, single main.
 */
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { AppShell } from "../components/app-shell";

// Vitest runs without globals here, so RTL's automatic cleanup never
// registers — do it explicitly.
afterEach(cleanup);

describe("AppShell", () => {
  it("offers a skip link to the main region", () => {
    render(
      <AppShell>
        <p>page body</p>
      </AppShell>,
    );
    const skip = screen.getByRole("link", { name: /skip to main content/i });
    expect(skip.getAttribute("href")).toBe("#main");
  });

  it("has one named navigation landmark with the three routes", () => {
    render(
      <AppShell>
        <p>page body</p>
      </AppShell>,
    );
    const nav = screen.getByRole("navigation", { name: /primary/i });
    expect(nav).toBeTruthy();
    expect(screen.getByRole("link", { name: "Home" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Library" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Chat" })).toBeTruthy();
  });

  it("has exactly one main landmark with id=main and renders children", () => {
    render(
      <AppShell>
        <p>page body</p>
      </AppShell>,
    );
    const mains = document.querySelectorAll("main");
    expect(mains).toHaveLength(1);
    expect(mains[0].id).toBe("main");
    expect(screen.getByText("page body")).toBeTruthy();
  });
});