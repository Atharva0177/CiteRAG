/**
 * P6-T01: client config — API base URL only, no secrets, strict validation.
 */
import { describe, expect, it } from "vitest";

import { FORBIDDEN_PUBLIC_ENV_NAMES, FORBIDDEN_PUBLIC_ENV_PREFIXES, loadConfig } from "../lib/config";

describe("loadConfig", () => {
  it("defaults to the local API origin", () => {
    expect(loadConfig({}).apiBaseUrl).toBe("http://127.0.0.1:8000");
    expect(loadConfig({ NEXT_PUBLIC_API_BASE_URL: "  " }).apiBaseUrl).toBe("http://127.0.0.1:8000");
  });

  it("accepts an override and strips trailing slashes", () => {
    expect(loadConfig({ NEXT_PUBLIC_API_BASE_URL: "https://api.example.com/" }).apiBaseUrl).toBe(
      "https://api.example.com",
    );
  });

  it("rejects non-http(s) and malformed URLs", () => {
    expect(() => loadConfig({ NEXT_PUBLIC_API_BASE_URL: "file:///etc" })).toThrow(/http\(s\)/);
    expect(() => loadConfig({ NEXT_PUBLIC_API_BASE_URL: "not a url" })).toThrow(/valid URL/);
  });

  it("forbids provider-secret env names from ever being public", () => {
    expect(FORBIDDEN_PUBLIC_ENV_NAMES).toContain("NVIDIA_API_KEY");
    expect(FORBIDDEN_PUBLIC_ENV_NAMES).toContain("DATABASE_URL");
    expect(FORBIDDEN_PUBLIC_ENV_PREFIXES).toContain("NVIDIA_");
    expect(FORBIDDEN_PUBLIC_ENV_PREFIXES).toContain("NIM_");
  });
});