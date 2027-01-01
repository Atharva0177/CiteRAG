/**
 * P6-T01: client-visible configuration. The API base URL is the only
 * environment input the browser needs; provider credentials (NVIDIA_API_KEY
 * and friends) live server-side only and must never appear here, in a
 * NEXT_PUBLIC_* variable, or in any bundled asset (PRD §12 Secrets,
 * D-F10). tests/secret.test.ts enforces this at the source level.
 */

export interface WebConfig {
  /** FastAPI origin, no trailing slash. */
  apiBaseUrl: string;
}

const DEFAULT_API_BASE_URL = "http://127.0.0.1:8000";

export function loadConfig(env: Record<string, string | undefined> = {}): WebConfig {
  const raw = env.NEXT_PUBLIC_API_BASE_URL?.trim() ?? "";
  if (raw.length === 0) {
    return { apiBaseUrl: DEFAULT_API_BASE_URL };
  }
  let parsed: URL;
  try {
    parsed = new URL(raw);
  } catch {
    throw new Error(`NEXT_PUBLIC_API_BASE_URL is not a valid URL: ${raw}`);
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error(`NEXT_PUBLIC_API_BASE_URL must be http(s), got ${parsed.protocol}`);
  }
  return { apiBaseUrl: raw.replace(/\/+$/, "") };
}

/** Names that must never reach the browser bundle (D-F10 / PRD §12). */
export const FORBIDDEN_PUBLIC_ENV_PREFIXES = ["NIM_", "NVIDIA_"] as const;
export const FORBIDDEN_PUBLIC_ENV_NAMES = ["DATABASE_URL", "NVIDIA_API_KEY"] as const;