# P0-T03 parser fixtures

Three committed one-page synthetic PDFs support local parser proof. They contain no credentials, confidential text, private questions, or external source material.

- `digital.pdf`: born-digital heading and prose with an extractable text layer.
- `scanned.pdf`: scanned-like page made by rasterizing synthetic content at 150 dpi. It has one page image and no text layer; it is not evidence of broad real-scanner quality.
- `table.pdf`: born-digital heading and a populated four-column, five-row table.
- `manifest.json`: expected source text, source regions, structural facts, page numbers, and SHA-256 provenance consumed by the explicit live parser smoke.

Routine tests only inspect committed artifacts. They do not regenerate PDFs, invoke a model, or open network connections.

## Maintenance

Regeneration is a separate intentional command using Conda `cv`:

```bash
conda run -n cv python tests/fixtures/parse/generate.py
```

Verify byte-for-byte reproducibility without changing committed files:

```bash
conda run -n cv python tests/fixtures/parse/generate.py --check
```

Review any changed PDF visually and structurally before accepting new hashes. Do not use generator output as a substitute for parser output or manual overlay review.
