/**
 * @vitest-environment jsdom
 */
/**
 * P6-T06: stored table HTML sanitization (FR-UI-6, D-F05).
 *
 * The backend reconstructs escaped <table> HTML at chunk time, but the client
 * never trusts stored markup: only table-structure elements and layout-safe
 * attributes survive the allowlist. Everything else is unwrapped to text or
 * removed with its content — unsafe markup must never render.
 */
import { describe, expect, it } from "vitest";

import { sanitizeTableHtml, tablePlainText } from "@/lib/sanitize_html";

describe("sanitizeTableHtml", () => {
  it("keeps a well-formed table with headers and rows", () => {
    const html =
      "<table><thead><tr><th>A</th><th>B</th></tr></thead>" +
      "<tbody><tr><td>1</td><td>2</td></tr></tbody></table>";
    const out = sanitizeTableHtml(html)!;
    expect(out).toContain("<table>");
    expect(out).toContain("<th>A</th>");
    expect(out).toContain("<td>1</td>");
  });

  it("removes script elements together with their content", () => {
    const html =
      "<table><tr><td>ok</td></tr></table><script>alert('xss')</script>";
    const out = sanitizeTableHtml(html)!;
    expect(out).not.toContain("script");
    expect(out).not.toContain("alert");
    expect(out).toContain("ok");
  });

  it("strips event-handler attributes", () => {
    const html = '<table><tr><td onclick="steal()">1</td></tr></table>';
    const out = sanitizeTableHtml(html)!;
    expect(out).not.toContain("onclick");
    expect(out).not.toContain("steal");
    expect(out).toContain("<td>1</td>");
  });

  it("strips style attributes and unsafe CSS", () => {
    const html = '<table style="position:fixed"><tr><td style="background:url(javascript:x)">1</td></tr></table>';
    const out = sanitizeTableHtml(html)!;
    expect(out).not.toContain("style");
    expect(out).not.toContain("javascript:");
  });

  it("removes foreign objects (iframe/object/embed) with their content", () => {
    const html =
      '<table><tr><td>1</td></tr></table><iframe src="https://evil"></iframe><object data="x">fallback</object><embed src="y">';
    const out = sanitizeTableHtml(html)!;
    expect(out).not.toContain("iframe");
    expect(out).not.toContain("object");
    expect(out).not.toContain("embed");
    expect(out).not.toContain("evil");
    expect(out).not.toContain("fallback");
  });

  it("unwraps non-table containers but keeps their text", () => {
    const html = "<div><p><b>keep</b> me</p><table><tr><td>1</td></tr></table></div>";
    const out = sanitizeTableHtml(html)!;
    expect(out).toContain("keep");
    expect(out).toContain("me");
    expect(out).toContain("<td>1</td>");
    expect(out).not.toContain("<div");
    expect(out).not.toContain("<b");
  });

  it("keeps only layout-safe attributes on cells", () => {
    const html =
      '<table><thead><tr><th scope="col" class="x" width="10">H</th></tr></thead>' +
      "<tbody><tr><td colspan=\"2\" rowspan=\"1\" data-z=\"1\">1</td></tr></tbody></table>";
    const out = sanitizeTableHtml(html)!;
    expect(out).toContain('scope="col"');
    expect(out).toContain('colspan="2"');
    expect(out).toContain('rowspan="1"');
    expect(out).not.toContain("class=");
    expect(out).not.toContain("width=");
    expect(out).not.toContain("data-z");
  });

  it("drops non-numeric colspan/rowspan values", () => {
    const html = '<table><tr><td colspan="2px;behavior:x">1</td></tr></table>';
    const out = sanitizeTableHtml(html)!;
    expect(out).not.toContain("colspan");
    expect(out).toContain("<td>1</td>");
  });

  it("repairs malformed markup into a renderable table", () => {
    // The P2 fixture shape: unclosed cells, header without thead.
    const html = "<table><tr><th>A</th><th>B</th></tr><tr><td>1<td>2</table>";
    const out = sanitizeTableHtml(html)!;
    expect(out).toContain("<table>");
    expect(out).toContain("<td>1</td>");
    expect(out).toContain("<td>2</td>");
  });

  it("returns null when no table structure survives", () => {
    expect(sanitizeTableHtml("<p>just text</p>")).toBeNull();
    expect(sanitizeTableHtml(null)).toBeNull();
    expect(sanitizeTableHtml(undefined)).toBeNull();
    expect(sanitizeTableHtml("")).toBeNull();
    expect(sanitizeTableHtml("<script>alert(1)</script>")).toBeNull();
  });

  it("returns null for non-string input", () => {
    expect(sanitizeTableHtml(42)).toBeNull();
    expect(sanitizeTableHtml({})).toBeNull();
    expect(sanitizeTableHtml(["<table>"])).toBeNull();
  });
});

describe("tablePlainText", () => {
  it("flattens a table to its cell text — the honest fallback", () => {
    const html =
      "<table><thead><tr><th>A</th><th>B</th></tr></thead>" +
      "<tbody><tr><td>1</td><td>2</td></tr></tbody></table>";
    const text = tablePlainText(html);
    expect(text).toContain("A");
    expect(text).toContain("2");
    expect(text).not.toContain("<");
  });

  it("drops script content from the flattened text", () => {
    const text = tablePlainText("<table><tr><td>1</td></tr></table><script>alert(1)</script>");
    expect(text).toContain("1");
    expect(text).not.toContain("alert");
  });

  it("returns empty string for missing or unusable input", () => {
    expect(tablePlainText(null)).toBe("");
    expect(tablePlainText("")).toBe("");
    expect(tablePlainText(42)).toBe("");
  });
});