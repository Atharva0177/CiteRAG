# P6-T04 proof — citation chips, chooser, partial badges, and quotes

Branch `feat/p6-t04-citations`, base `94a56a0` (P6-T03). Wire facts this task
builds on (verified against `apps/api/services/chat_orchestrator.py` and
`apps/api/verifier/{policy,citations}.py`):

- the answer event's `paragraphs` carry per-sentence `badge` (`"partial"` for
  retained partial claims) and `claim_index` (document-order claim position);
- `citations` holds **one resolution per (claim, cited chunk) pair** — a claim
  with two chunk ids yields two resolutions sharing its `claim_index`;
- the backend removal policy (D-F08) strips unsupported/unavailable claims
  **before** the event is sent, so a well-formed `answer` event never contains
  a removed claim. The UI therefore treats removal as a **defensive second
  layer**: if a stale persisted `answer_json` ever carries one, the claim text,
  its chips, and its source entry are all hidden together.

## Deliverables

| File | What it does |
|---|---|
| `apps/web/components/citations/citation-chip.tsx` | Numbered chip `[n]`; `n` = position in the **displayed** citations array; aria-label carries document/page; `aria-haspopup="listbox"`/`aria-expanded` only when the sentence has multiple citations; `aria-current`/`data-selected` when chosen |
| `apps/web/components/citations/citation-chooser.tsx` | WAI-ARIA listbox for multi-citation sentences: focus moves to it on open, ArrowUp/Down/Home/End move the active option (`aria-activedescendant`), Enter/Space chooses, Escape closes without choosing |
| `apps/web/components/answer/claim.tsx` | One claim sentence: text, visible **Partially supported** badge (wire `badge === "partial"`, falling back to the citation verdict for pre-T04 persisted answers), its chips, and the chooser |
| `apps/web/components/answer/answer-card.tsx` | Numbering + removal filtering: displayed citations numbered 1..N in wire order; chips and source entries share those numbers exactly; a claim whose citations were all removed is hidden; `onOpenCitation` callback + selection state persist for the T05 viewer |
| `apps/web/lib/types.ts` | `AnswerSentence` mirrors the wire `badge`/`claim_index` fields (optional — persisted rows may lack them; UI falls back) |
| `apps/web/app/globals.css` | `overflow-wrap: anywhere` on source quotes (long/multilingual wrapping); chooser options as blocks |
| `apps/web/tests/e2e/chat-helpers.ts` | Shared Playwright chat surface mock (extracted from `chat.spec.ts`, unchanged behaviour) |

## Interaction rules (FR-UI-3/4/5, D-F07/D-F08)

1. **Numbering is one-to-one.** Chip `[n]` ↔ source entry `n` ↔ chooser option
   `Source n`. Numbers are assigned over displayed citations only, so they
   stay contiguous after removals — no orphan chips, no gaps.
2. **Lone citation opens directly.** One chip click fires `onOpenCitation`
   immediately; no chooser.
3. **Multiple citations open a chooser.** Any chip on a multi-citation sentence
   toggles the listbox; the chosen citation's key (`claimIndex:chunkId`) is
   stored in the card and persists across re-renders — the selection survives
   viewer navigation (T05 wires `onOpenCitation` to pdf.js).
4. **Partial never implies full support.** The badge text is exactly
   "Partially supported"; the source entry repeats the same verdict. There is
   no visual state that could read as "fully supported".
5. **Removed claims are hidden whole.** Claim text + chips + source entry go
   together (defensive layer over the backend policy); a claim with one
   surviving citation keeps its text and shows only the surviving chip.
   Refusals and failures never reach the answer card at all — T03 notices
   stand, unchanged.
6. **Quotes render in full** beside document/page, long (300 chars) and
   multilingual (Hindi) included, wrapping via CSS.

## Verification

| Gate | Command | Result |
|---|---|---|
| Unit/component | `npm test` (vitest, 10 files) | 106 passed / 106 |
| Typecheck | `npm run typecheck` | 0 errors |
| Lint | `npm run lint` | 0 errors, 0 warnings |
| E2E | `npm run test:e2e` (Playwright) | 22 passed / 22 (19 prior + 3 citation) |
| Secrets audit | `npm run audit:secrets` | PASS — 76 build files scanned, no credential material |

TDD trail: `tests/citations-components.test.tsx` written first — RED run
failed 12/14 with `Unable to find an element by: [data-testid="citation-chip"]`
before any component existed; the two initial GREEN misses were badge
whitespace only (fixed by moving spacing outside the badge span).

### Coverage highlights

- **vitest (14 specs):** chip↔source numbering (single + multi), chooser
  open/arrow/Enter/Escape + focus return + persisted selection, lone-citation
  direct open, haspopup/expanded semantics, partial badge + verdict fallback,
  supported-no-badge, all-removed hidden, unsupported-treated-as-removed,
  half-removed claim kept, long + Hindi quotes in full.
- **Playwright e2e (3 new specs):** removed citation orphans nothing (chips
  and sources contiguous, no `data-verdict="removed"` row); keyboard chooser
  (ArrowDown + Enter → second chip `data-selected="true"`, chooser hidden);
  partial badge visible with matching source verdict. Prior 19 specs re-run
  against the refactored shared helpers.

### Deviations

- Task Files line named `apps/web/tests/citations.spec.ts`; repo convention
  (since T01) splits unit and e2e — shipped as `tests/citations-components.test.tsx`
  + `tests/e2e/citations.spec.ts`.
- Shared e2e helpers extracted to `tests/e2e/chat-helpers.ts` so T03 and T04
  specs mock the identical surface; `chat.spec.ts` behaviour unchanged.