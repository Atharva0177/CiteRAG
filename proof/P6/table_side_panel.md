# P6-T06 proof — sanitized table HTML side panel

Task: [`TASKS.md#p6-t06`](../../TASKS.md) — render sanitized table HTML beside
the highlighted PDF page (PRD §7.7 FR-UI-6, §7.2 FR-CHK-4, §3 UC2; D-F05,
D-F08). Branch: `feat/p6-t06-table-panel` (stacked on `feat/p6-t05-pdf-viewer`).

## Gate results

| Gate | Command | Result |
| --- | --- | --- |
| Unit/component (vitest) | `npx vitest run` | 154/154 pass, 14 files (27 new: 14 sanitize + 13 panel) |
| Typecheck | `npx tsc --noEmit` | 0 errors |
| Lint | `npx eslint .` | 0 errors, 0 warnings |
| E2E (Playwright) | `npm run test:e2e` | 30/30 pass (7.9s, 3 new table-panel specs) |
| Secret bundle audit | `npm run audit:secrets` | PASS — 78 build files scanned |

Sanitization/panel test transcript: [`table_sanitization_tests.log`](table_sanitization_tests.log).

## Threat model (honest)

The backend reconstructs **escaped** table HTML at chunk time
(`packages/chunking/tables.py::render_html` — cells pass through
`html.escape`, malformed source HTML is re-serialized from parsed cells, see
[`P2 example 08`](../P2/table_examples/08_malformed_html_sanitized.json)).
Stored markup is therefore *probably* safe already — but the client never
trusts stored data:

- the API serves `html` verbatim from PG, so any writer (bug, migration,
  future feature, restored backup) can put arbitrary bytes in the column;
- `dangerouslySetInnerHTML` is the one sink in the web app — it gets a strict
  allowlist gate, not a hope.

## Sanitizer design (`lib/sanitize_html.ts`)

Strict allowlist walker over the native `DOMParser` (no new dependency —
repo policy pins deps; DOMPurify was considered and rejected for this single
sink):

| Rule | Behavior |
| --- | --- |
| Table structure | `table/thead/tbody/tfoot/tr/th/td` survive |
| Attributes | `colspan`/`rowspan` (positive integers) on cells, `scope` (`row`/`col`) on `th` — everything else dropped |
| `script/style/iframe/object/embed/link/meta/base/form/input/button/select/textarea/svg/math/template/noscript` | removed **with content** |
| Any other element | unwrapped, text kept |
| Comments | dropped |
| No table survives | `sanitizeTableHtml` → `null` → panel falls back to `tablePlainText` (flattened, script content stripped) |

`tablePlainText` flattens row-wise (`cell | cell` per line) so the fallback
stays readable; non-table text passes through.

## What is tested

### `tests/sanitize_html.test.ts` — 14 specs (RED-first: module missing)

Well-formed table kept; script removed with content; `onclick` stripped;
`style` attributes and `javascript:` CSS stripped; `iframe/object/embed`
removed with content; non-table containers unwrapped keeping text; attribute
allowlist (scope/colspan/rowspan kept, class/width/data-* dropped);
non-numeric colspan/rowspan dropped; malformed markup repaired (P2 fixture
shape); null when no table survives (text-only, empty, script-only);
non-string input → null; `tablePlainText` flattening, script stripping,
empty-input honesty.

### `tests/table_panel.test.tsx` — 13 specs (RED-first: component missing)

Panel renders sanitized table for the current page with `data-block-id`/
`data-page`; page/block context text; **live-DOM XSS check** — no `script`
element, no `onclick`, no `javascript:` in rendered output; wide-table
scroll wrapper (`overflow-x: auto`); multilingual cells (Devanagari +
Bengali) intact; flattened-text fallback with no `table-block` id when no
safe table renders; verbatim quote beside the table; **row-split chunks with
repeated headers render as two aligned sections** (D-F05); nothing renders
when the current page has no table blocks; close button fires `onClose`.

Viewer integration (3 specs, RED-first: viewer not wired): panel beside the
highlighted page; panel hidden when navigating to a page without table
blocks; `table-close` dismisses the panel without closing the viewer (viewer
`tableDismissed` state, reset on load/retry).

### `tests/e2e/table-panel.spec.ts` — 3 specs, real browser

- Malicious fixture (script + `onclick` + `javascript:` href + iframe) in
  stored HTML: both row-split parts render with repeated headers, **zero
  executable trace** — no `script`/`[onclick]`/`iframe` in the live DOM,
  `window.__xss` never set, no dialog fired; quote + page context beside.
  Screenshot: [`table_panel_example.png`](table_panel_example.png).
- Wide (10-column) multilingual table: computed `overflow-x: auto`, 10
  headers, text intact.
- Citation switching: table citation → panel; text-only citation → no panel,
  viewer stays; switching back → panel returns.

## Wiring

`PdfViewer` renders `<TablePanel>` beside the canvas inside a wrapping flex
body (`viewer-body`): side-by-side on wide viewports, stacked when the panel
cannot fit (flex-wrap + `flex: 1 1 320px` — the responsive/mobile behavior).
The panel follows page navigation (filters `blocks` by `currentPage`, same
source as overlays). Its close button sets viewer `tableDismissed`; loading a
document or retrying resets it.

The T05 verbatim-quote `<aside>` is unchanged; for table citations the quote
appears both beside the page (T05 contract) and inside the panel toolbar —
deliberate duplication so each region stays self-contained.

## Deviations from the TASKS file list

- TASKS lists `apps/web/tests/table_panel.spec.ts`; delivered as
  `tests/table_panel.test.tsx` (vitest include pattern is `*.test.ts(x)`)
  and `tests/e2e/table-panel.spec.ts` — same split-by-environment pattern as
  T05.
- Sanitizer is hand-rolled (native `DOMParser` + allowlist walker) instead of
  DOMPurify: single sink, table-only allowlist, no new dependency under the
  repo's pinned-toolchain policy. Trade-off recorded honestly: a
  battle-tested library is stronger against parser differentials; the
  allowlist-walker shape (drop-by-default, content-removal for dangerous
  tags, validated attribute values) is the same defense DOMPurify applies.

## Known limits (honest)

- Sanitization runs client-side only; the API still stores/returns raw
  `html` — P7 should sanitize or re-serialize at the boundary too.
- `colspan`/`rowspan` > stored column count render as the browser decides
  (no column-count normalization); alignment of *split* chunks is preserved
  by rendering each stored part separately, never by merging.
- No virtualization: very large tables render fully inside the scroll
  wrapper (acceptable at P2 `TABLE_MAX_TOKENS` chunk sizes).