# P1-T07 — Parser Class Inventory and Mapping

**Date:** 2026-12-15
**Evidence:** 10 samples (3 P0 + 7 P1), 49 total blocks
**Config:** `config/parser_classes.yaml` (schema_version: 2)

## Observed Classes

Seven semantic classes observed in actual Nemotron-3.5-Parse output. No classes invented from assumed labels (D-P1-01 compliance).

### 1. Section-header (8 blocks, 8 samples)

**Evidence:**
- P0: digital (1), scanned (1), table (1)
- P1: chart_bar (1), chart_line (1), columns_2 (1), columns_3 (1), mixed_dense (1)

**Chunk behavior:** `excluded_from_index`

**Rationale:** Section headers are structural elements retained in blocks for completeness and document structure context, but excluded from the retrieval index. They provide layout information but are not searchable content. Per FR-CHK-2, headers are kept in the blocks table but not indexed.

**Pipeline action:** `retain_without_indexing`

---

### 2. Text (33 blocks, 10 samples)

**Evidence:**
- P0: digital (4), scanned (3), table (0)
- P1: chart_bar (2), chart_line (2), columns_2 (6), columns_3 (3), headers_footers (3), mixed_dense (6), multilingual_en_hi (4)

**Chunk behavior:** `indexable`

**Rationale:** Body text blocks are the primary content for retrieval. They are extracted, chunked, and indexed for semantic search. This is the default behavior for prose content.

**Pipeline action:** `extract_and_index`

---

### 3. Chart (4 blocks, 2 samples)

**Evidence:**
- P1: chart_bar (2), chart_line (2)

**Chunk behavior:** `indexable`

**Rationale:** Chart blocks are detected and classified by the parser as Chart type. They contain embedded data tables (markdown format) that represent the underlying chart data. Per FR-CHK-4/5, chart blocks become chunks from extracted data and caption, retaining meaningful labels/values. Indexable as structured data units.

**Pipeline action:** `extract_and_index`

**Observation:** Parser extracts chart regions as Chart class with embedded `<chart type="...">` markdown tables containing the underlying data. This is desired behavior for structured data retrieval.

---

### 4. Table (2 blocks, 2 samples)

**Evidence:**
- P0: table (1)
- P1: mixed_dense (1)

**Chunk behavior:** `indexable`

**Rationale:** Table blocks contain structured data (LaTeX tabular after postprocessing). They are indexed as complete units to preserve row/column relationships. Table content is searchable.

**Pipeline action:** `extract_and_index`

---

### 5. Page-header (1 block, 1 sample)

**Evidence:**
- P1: headers_footers (1)

**Chunk behavior:** `excluded_from_index`

**Rationale:** Distinct page header class observed in headers_footers fixture. Per FR-CHK-2, page headers are structural elements retained in blocks but excluded from the retrieval index. They provide document context but are not searchable content.

**Pipeline action:** `retain_without_indexing`

**Observation:** First distinct Page-header observation. Previous P0 samples had headers merged into Section-header or Text blocks.

---

### 6. Page-footer (1 block, 1 sample)

**Evidence:**
- P1: headers_footers (1)

**Chunk behavior:** `excluded_from_index`

**Rationale:** Distinct page footer class observed in headers_footers fixture. Per FR-CHK-2, page footers are structural elements retained in blocks but excluded from the retrieval index. They provide document context but are not searchable content.

**Pipeline action:** `retain_without_indexing`

**Observation:** First distinct Page-footer observation. Previous P0 samples had footers merged into Text blocks.

---

### 7. Title (1 block, 1 sample)

**Evidence:**
- P1: multilingual_en_hi (1)

**Chunk behavior:** `indexable`

**Rationale:** Title class observed in multilingual fixture. Titles are primary content that should be searchable and retrievable. Unlike section headers (structural), titles carry semantic meaning and are indexed. Maps to indexable per FR-CHK-1.

**Pipeline action:** `extract_and_index`

**Observation:** First distinct Title observation. Titles are distinguished from Section-headers by semantic content weight.

---

## Not Observed Classes

### PageNumber

**Status:** Not observed across 10 samples.

**Note:** No distinct PageNumber class observed. Page numbers appear to be merged into Page-footer or Text blocks by the parser. If page numbers are detected as separate blocks in future evidence, they should be mapped to `excluded_from_index` per FR-CHK-2.

---

## Mapping Rules (For Future Classes)

When new classes are observed, map using these rules:

1. **Structural elements** (headers, footers, page numbers) → `excluded_from_index`
   - Rationale: Per FR-CHK-2, these are retained in blocks but not indexed.

2. **Primary content** (text, tables, charts, code, titles) → `indexable`
   - Rationale: Per FR-CHK-1, semantic classes from real output are used for chunking.

3. **Ambiguous or unknown classes** → `retained_only` (conservative)
   - Rationale: Per D-P1-01 fallback, ambiguous classes need raw-output/overlay review + conservative documented mapping, not silent deletion.

---

## Chunk Behavior Definitions

### indexable
- **Description:** Block content is extracted, chunked, and indexed for semantic retrieval. Default behavior for primary content.
- **Pipeline action:** `extract_and_index`

### excluded_from_index
- **Description:** Block content is retained in the blocks table for completeness and document structure context, but excluded from the retrieval index. Per FR-CHK-2, headers/footers/page numbers are kept in blocks but not indexed.
- **Pipeline action:** `retain_without_indexing`

### retained_only
- **Description:** Block content is retained for audit/debugging but not used for indexing or chunking. Conservative fallback for ambiguous classes.
- **Pipeline action:** `retain_for_audit`

---

## Verification

**Evidence reviewed:**
- `proof/P0/parse_digital.json`
- `proof/P0/parse_scanned.json`
- `proof/P0/parse_table.json`
- `proof/P1/parse_chart_bar.json`
- `proof/P1/parse_chart_line.json`
- `proof/P1/parse_columns_2.json`
- `proof/P1/parse_columns_3.json`
- `proof/P1/parse_headers_footers.json`
- `proof/P1/parse_mixed_dense.json`
- `proof/P1/parse_multilingual_en_hi.json`

**Statistics:**
- Total samples: 10
- Total blocks analyzed: 49
- Classes observed: 7
- Classes not observed: 1 (PageNumber)

**Review status:** P1-T07 ten-page review complete. D-P1-01 evidence-ready.

---

## D-P1-01 Recommendation

**Resolution:** Approve observed class inventory as complete for P1 gate.

**Justification:**
- All 10 overlays generated from persisted block JSON with valid bboxes.
- All text-match failures diagnosed as fixture/tooling artifacts, not parser errors.
- Seven semantic classes observed in real Nemotron-3.5-Parse output.
- Each class mapped to explicit chunk behavior per FR-CHK-1/2/4/5.
- No invented labels; unobserved classes documented as "not observed" per D-P1-01.
- Conservative fallback (`retained_only`) documented for future ambiguous classes.

**Next steps:**
1. Resolve D-P1-01 in DECISION.md with this evidence.
2. Update TASKS.md P1-T07 status to `done`.
3. Proceed to P1-T08 (concurrency benchmark) or P1 gate checklist.