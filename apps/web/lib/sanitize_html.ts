/**
 * P6-T06: stored table HTML sanitization (FR-UI-6, D-F05).
 *
 * The backend reconstructs escaped <table> HTML at chunk time, but the client
 * never trusts stored markup. This is a strict allowlist walker over the
 * native DOM parser:
 *
 * - only table-structure elements survive (table/thead/tbody/tfoot/tr/th/td);
 * - only layout-safe attributes survive (colspan/rowspan on cells, scope on
 *   headers) with validated values — everything else is dropped;
 * - script/style/foreign-object elements are removed **with their content**;
 * - any other element is unwrapped, keeping its text.
 *
 * `sanitizeTableHtml` returns null when no table structure survives, so the
 * panel can fall back to flattened text instead of rendering something wrong.
 */

/** Elements that may survive the allowlist. */
const ALLOWED_ELEMENTS = new Set(["table", "thead", "tbody", "tfoot", "tr", "th", "td"]);

/** Elements removed together with all of their content. */
const DROPPED_ELEMENTS = new Set([
  "script",
  "style",
  "iframe",
  "object",
  "embed",
  "link",
  "meta",
  "base",
  "form",
  "input",
  "button",
  "select",
  "textarea",
  "svg",
  "math",
  "template",
  "noscript",
]);

/** Attribute allowlist: element tag → allowed attributes. */
const ALLOWED_ATTRIBUTES: Record<string, Set<string>> = {
  th: new Set(["scope", "colspan", "rowspan"]),
  td: new Set(["colspan", "rowspan"]),
};

/** colspan/rowspan must be positive integers; scope must be row or col. */
function isSafeAttribute(name: string, value: string): boolean {
  if (name === "scope") return value === "row" || value === "col";
  return /^[1-9]\d*$/.test(value);
}

function cleanAttributes(element: Element, target: Element): void {
  const allowed = ALLOWED_ATTRIBUTES[element.tagName.toLowerCase()];
  if (allowed === undefined) return;
  for (const name of allowed) {
    const value = element.getAttribute(name);
    if (value !== null && isSafeAttribute(name, value)) {
      target.setAttribute(name, value);
    }
  }
}

/**
 * Deep-copy `node` into `container`, keeping only allowlisted structure.
 * Returns false when the node contributes nothing (dropped element).
 */
function cleanNode(node: Node, container: ParentNode): boolean {
  if (node.nodeType === Node.COMMENT_NODE) return false;
  if (node.nodeType === Node.TEXT_NODE) {
    container.appendChild(document.createTextNode(node.textContent ?? ""));
    return true;
  }
  if (node.nodeType !== Node.ELEMENT_NODE) return false;

  const element = node as Element;
  const tag = element.tagName.toLowerCase();

  if (DROPPED_ELEMENTS.has(tag)) return false;

  if (ALLOWED_ELEMENTS.has(tag)) {
    const clean = document.createElement(tag);
    cleanAttributes(element, clean);
    for (const child of Array.from(element.childNodes)) {
      cleanNode(child, clean);
    }
    container.appendChild(clean);
    return true;
  }

  // Unwrap: keep the element's content, drop the element itself.
  let contributed = false;
  for (const child of Array.from(element.childNodes)) {
    if (cleanNode(child, container)) contributed = true;
  }
  return contributed;
}

/**
 * Sanitize stored HTML down to table structure.
 *
 * Returns the cleaned HTML string, or null when the input is not a string,
 * is empty, or no table element survives — the caller falls back to
 * flattened text rather than rendering a wrong or unsafe fragment.
 */
export function sanitizeTableHtml(html: unknown): string | null {
  if (typeof html !== "string" || html.trim() === "") return null;

  const parsed = new DOMParser().parseFromString(html, "text/html");
  const container = document.createElement("div");
  for (const child of Array.from(parsed.body.childNodes)) {
    cleanNode(child, container);
  }
  if (container.querySelector("table") === null) return null;
  return container.innerHTML;
}

/**
 * Flatten stored HTML to readable text — the honest fallback when no safe
 * table can be rendered. Script/style content is removed first.
 */
export function tablePlainText(html: unknown): string {
  if (typeof html !== "string" || html.trim() === "") return "";

  const parsed = new DOMParser().parseFromString(html, "text/html");
  for (const tag of ["script", "style"]) {
    for (const el of Array.from(parsed.body.querySelectorAll(tag))) {
      el.remove();
    }
  }

  // Row-wise flattening keeps tables readable; non-table text passes through.
  const lines: string[] = [];
  const walk = (node: Node): void => {
    if (node.nodeType === Node.TEXT_NODE) {
      const text = (node.textContent ?? "").trim();
      if (text !== "") lines.push(text);
      return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    const element = node as Element;
    const tag = element.tagName.toLowerCase();
    if (tag === "tr") {
      const cells: string[] = [];
      for (const cell of Array.from(element.children)) {
        const cellTag = cell.tagName.toLowerCase();
        if (cellTag === "td" || cellTag === "th") {
          cells.push((cell.textContent ?? "").trim());
        } else {
          walk(cell);
        }
      }
      lines.push(cells.join(" | "));
      return;
    }
    for (const child of Array.from(element.childNodes)) walk(child);
  };
  for (const child of Array.from(parsed.body.childNodes)) walk(child);

  return lines.join("\n").replace(/\n{3,}/g, "\n\n").trim();
}