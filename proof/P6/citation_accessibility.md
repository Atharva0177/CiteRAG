# P6-T04 proof — citation accessibility

Keyboard and screen-reader behaviour of the citation UI (FR-UI-4, D-F08),
verified by `tests/citations-components.test.tsx` and
`tests/e2e/citations.spec.ts` (jsdom assertions + real-browser keyboard
drive).

## Chip (trigger)

- `<button type="button">` — native focus, Enter/Space activation.
- `aria-label`: `Citation {n}, document {doc}, page {page}` (+ `, choose among
  multiple sources` when the sentence has more than one) — the number,
  document, and page are announced without needing the visual layout.
- `aria-haspopup="listbox"` + `aria-expanded` only on multi-citation chips;
  a lone citation is a plain button (no bogus popup semantics).
- Chosen citation: `aria-current="true"` + `data-selected="true"`.

## Chooser (multi-citation sentences)

WAI-ARIA 1.2 listbox pattern:

| Behaviour | Implementation |
|---|---|
| Open | Any chip on a multi-citation sentence toggles it; `aria-expanded` flips |
| Focus | Moves to the listbox on open (`useEffect` mount focus, `tabIndex=0`) |
| Active option | `aria-activedescendant` → `citation-option-{claim}-{i}`; ArrowDown/ArrowUp/Home/End move it (clamped) |
| Choose | Enter or Space → `onOpenCitation`, chooser closes |
| Dismiss | Escape closes without choosing |
| Focus return | After choose **and** after Escape, focus returns to the trigger chip (stored `currentTarget` ref) — keyboard users are never dropped |
| Options | `role="option"` with `aria-selected`; label `Source {n} — Document {d}, page {p}, chunk {id}` — the same number as the chip and source entry |
| Initial active option | The currently selected citation if one exists, else the first |

## Partial claims

- Badge is a real element (`role="note"`, `data-testid="partial-badge"`) with
  the text **Partially supported** — announced with the claim, never implying
  full support; the source entry repeats the identical verdict text.

## Removed claims

- Hidden from the accessibility tree entirely (not rendered): no text node,
  no chip, no option, no source entry. Screen-reader users never encounter a
  citation that points nowhere; sighted users never see a gap in numbering.

## Known limits (honest)

- The chooser is not a modal dialog — it is an inline listbox; focus is not
  trapped, Escape/Enter always resolve it. Acceptable for a two-item list
  anchored in the answer flow; revisit if choosers grow.
- `aria-activedescendant` (not roving tabindex) — the listbox itself holds
  focus; standard for compact listboxes.
- The viewer (T05) will own the "open PDF at bbox" step; this task guarantees
  the selection state that navigation must preserve.