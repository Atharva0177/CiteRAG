/**
 * P6-T01: schema-parity guard (D-F09: "typed client handles complete
 * API/event surface without `any` escapes at trust boundaries").
 *
 * tests/fixtures/openapi.json is the FastAPI schema generated from
 * apps/api (regenerate: storage/tmp_openapi_dump.py). This test fails when
 * a backend route, schema, or field has no TypeScript mirror in lib/, or
 * when a TS interface drifts from the schema — so backend changes cannot
 * silently desync the web client.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const ROOT = process.cwd();
const openapi = JSON.parse(
  readFileSync(join(ROOT, "tests", "fixtures", "openapi.json"), "utf8"),
) as {
  paths: Record<string, Record<string, unknown>>;
  components: { schemas: Record<string, { properties?: Record<string, unknown> }> };
};

const typesSrc = readFileSync(join(ROOT, "lib", "types.ts"), "utf8");
const apiSrc = readFileSync(join(ROOT, "lib", "api.ts"), "utf8");
const sseSrc = readFileSync(join(ROOT, "lib", "sse.ts"), "utf8");
const clientSrc = apiSrc + sseSrc;

/** OpenAPI schema name → TypeScript interface in lib/types.ts. */
const SCHEMA_TO_TS: Record<string, string> = {
  CollectionOut: "Collection",
  CollectionCreate: "CollectionCreate",
  ConversationOut: "Conversation",
  ConversationCreate: "ConversationCreate",
  DocumentOut: "UploadResult",
  DocumentSummaryOut: "DocumentSummary",
  DocumentStatusOut: "DocumentStatus",
  PageStatusOut: "PageStatus",
  CitationBlockOut: "CitationBlock",
  PageBlocksOut: "PageBlocks",
  MessageOut: "Message",
  ChatRequest: "ChatRequest",
};

function interfaceBody(name: string): string {
  const match = typesSrc.match(new RegExp(`export interface ${name} \\{([\\s\\S]*?)\\n\\}`));
  if (match === null) {
    throw new Error(`lib/types.ts has no \`export interface ${name}\``);
  }
  return match[1];
}

describe("OpenAPI schema parity", () => {
  it("maps every backend schema (except FastAPI internals) to a TS interface", () => {
    const backend = Object.keys(openapi.components.schemas).filter(
      (name) => !["HTTPValidationError", "ValidationError"].includes(name) && !name.startsWith("Body_"),
    );
    expect(backend.length).toBeGreaterThan(0);
    for (const name of backend) {
      expect(SCHEMA_TO_TS[name], `no TS mirror declared for schema ${name}`).toBeDefined();
    }
  });

  it("every TS mirror declares exactly the schema's fields (no drift, no extras)", () => {
    for (const [schemaName, tsName] of Object.entries(SCHEMA_TO_TS)) {
      const schema = openapi.components.schemas[schemaName];
      const body = interfaceBody(tsName);
      const tsFields = new Set(
        [...body.matchAll(/^  ([A-Za-z_][A-Za-z0-9_]*)(\?)?:/gm)].map((m) => m[1]),
      );
      const schemaFields = new Set(Object.keys(schema.properties ?? {}));
      // `class` is a TS-reserved word; the interface uses it unquoted — fine.
      const missing = [...schemaFields].filter((f) => !tsFields.has(f));
      const extra = [...tsFields].filter((f) => !schemaFields.has(f));
      expect(missing, `${tsName} missing fields of ${schemaName}`).toEqual([]);
      expect(extra, `${tsName} has fields absent from ${schemaName}`).toEqual([]);
    }
  });

  it("every backend route is exercised by the typed client", () => {
    for (const path of Object.keys(openapi.paths)) {
      // {param} → template-literal hole in the client sources.
      const pattern = new RegExp(
        path.replace(/\{[A-Za-z_]+\}/g, "\\$\\{[^}]*\\}").replace(/\//g, "/"),
      );
      expect(
        pattern.test(clientSrc),
        `route ${path} not reachable from lib/api.ts or lib/sse.ts`,
      ).toBe(true);
    }
  });

  it("no `any` escapes at trust boundaries in the client libraries", () => {
    for (const [file, src] of [
      ["lib/types.ts", typesSrc],
      ["lib/api.ts", apiSrc],
      ["lib/sse.ts", sseSrc],
      ["lib/config.ts", readFileSync(join(ROOT, "lib", "config.ts"), "utf8")],
    ] as const) {
      const hits = [...src.matchAll(/:\s*any\b|as any\b|<any>/g)].map((m) => m[0]);
      expect(hits, `${file} uses any`).toEqual([]);
    }
  });
});