/**
 * P6-T01: source-level secret audit (PRD §12 Secrets, D-F10). The browser
 * bundle must never see provider credentials: no `process.env` access to
 * the NVIDIA, NIM, or DATABASE_URL names anywhere in client code, and the
 * only NEXT_PUBLIC variable the code may read is the API base URL. The
 * built bundle is audited separately by scripts/audit-secrets.mjs
 * (proof/P6/secret_bundle_audit.md).
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

const ROOT = process.cwd();
const SCANNED_DIRS = ["lib", "app", "components"];
// lib/config.ts declares the forbidden NAMES as data (it never reads them
// from process.env); every other file must not touch provider secrets.
const EXEMPT = new Set([join("lib", "config.ts")]);

function sourceFiles(): string[] {
  const out: string[] = [];
  const walk = (dir: string) => {
    for (const entry of readdirSync(dir)) {
      const full = join(dir, entry);
      const rel = relative(ROOT, full).replace(/\\/g, "/");
      if (statSync(full).isDirectory()) {
        if (entry !== "node_modules") walk(full);
      } else if (/\.(ts|tsx|mjs|js)$/.test(entry)) {
        out.push(rel);
      }
    }
  };
  for (const dir of SCANNED_DIRS) {
    const abs = join(ROOT, dir);
    let exists = true;
    try {
      statSync(abs);
    } catch {
      exists = false;
    }
    if (exists) walk(abs);
  }
  return out;
}

const FORBIDDEN_ENV_ACCESS =
  /process\.env\.(NVIDIA_[A-Z_]*|NIM_[A-Z_]*|DATABASE_URL)\b/;
const FORBIDDEN_LITERAL = /nvapi-[A-Za-z0-9]{8,}/;
const ALLOWED_PUBLIC_ENV = /process\.env\.NEXT_PUBLIC_API_BASE_URL\b/;

describe("client source secret audit", () => {
  const files = sourceFiles();

  it("finds the scanned sources (guard against a vacuous pass)", () => {
    expect(files.length).toBeGreaterThan(5);
    expect(files).toContain("lib/sse.ts");
    expect(files).toContain("lib/api.ts");
  });

  it("never reads provider secrets from process.env", () => {
    const violations = files
      .filter((f) => !EXEMPT.has(f))
      .filter((f) => FORBIDDEN_ENV_ACCESS.test(readFileSync(join(ROOT, f), "utf8")));
    expect(violations).toEqual([]);
  });

  it("never embeds a provider key literal", () => {
    const violations = files.filter((f) =>
      FORBIDDEN_LITERAL.test(readFileSync(join(ROOT, f), "utf8")),
    );
    expect(violations).toEqual([]);
  });

  it("only exposes NEXT_PUBLIC_API_BASE_URL as a public env read", () => {
    const violations = files
      .filter((f) => !EXEMPT.has(f))
      .flatMap((f) => {
        const text = readFileSync(join(ROOT, f), "utf8");
        const reads = text.match(/process\.env\.NEXT_PUBLIC_[A-Z_]+/g) ?? [];
        return reads.filter((r) => r !== "process.env.NEXT_PUBLIC_API_BASE_URL").map((r) => `${f}: ${r}`);
      });
    expect(violations).toEqual([]);
    expect(ALLOWED_PUBLIC_ENV.source).toContain("NEXT_PUBLIC_API_BASE_URL");
  });
});