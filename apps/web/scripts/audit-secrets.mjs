/**
 * P6-T01: secret-bundle audit (proof/P6/secret_bundle_audit.md).
 *
 * Scans the production build output (.next/) for any provider credential
 * material: NVIDIA/NIM key literals, key-shaped strings, DATABASE_URL, or
 * forbidden env names inlined into client chunks. Exits 1 on any hit.
 *
 * Usage: node scripts/audit-secrets.mjs [--dir .next]
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const args = process.argv.slice(2);
const dirIdx = args.indexOf("--dir");
const target = dirIdx >= 0 ? args[dirIdx + 1] : ".next";

const PATTERNS = [
  { name: "nvidia key literal", re: /nvapi-[A-Za-z0-9]{8,}/ },
  { name: "NVIDIA_API_KEY", re: /NVIDIA_API_KEY/ },
  { name: "NIM_ env name", re: /NIM_[A-Z_]{3,}/ },
  { name: "DATABASE_URL", re: /DATABASE_URL/ },
  { name: "bearer-style secret", re: /["'](?:sk|pk|key)-[A-Za-z0-9]{16,}["']/ },
];

function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (/\.(?:js|mjs|cjs|json|map|css|html)$/.test(entry)) out.push(full);
  }
  return out;
}

let files;
try {
  files = walk(target);
} catch {
  console.error(`audit:secrets: cannot read build output at ${target} — run \`npm run build\` first`);
  process.exit(2);
}

const hits = [];
for (const file of files) {
  const text = readFileSync(file, "utf8");
  for (const { name, re } of PATTERNS) {
    if (re.test(text)) hits.push(`${relative(target, file)}: ${name}`);
  }
}

if (hits.length > 0) {
  console.error("audit:secrets: FAIL — credential material found in build output:");
  for (const hit of hits) console.error(`  ${hit}`);
  process.exit(1);
}
console.log(`audit:secrets: PASS — ${files.length} build files scanned, no credential material`);