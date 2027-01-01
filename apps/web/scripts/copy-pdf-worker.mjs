/**
 * P6-T05: copy the pdf.js worker into public/ so the viewer can load it as
 * a same-origin static asset (no CDN, offline-deterministic). The worker is
 * version-pinned by package-lock through pdfjs-dist; it is generated at
 * install time and gitignored, never vendored into the repo.
 */
import { copyFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = dirname(dirname(fileURLToPath(import.meta.url)));
const source = join(root, "node_modules", "pdfjs-dist", "build", "pdf.worker.min.mjs");
const targetDir = join(root, "public");
const target = join(targetDir, "pdf.worker.min.mjs");

mkdirSync(targetDir, { recursive: true });
copyFileSync(source, target);
console.log(`copy-pdf-worker: ${source} -> ${target}`);