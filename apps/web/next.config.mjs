/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Provider credentials never exist in this build: no env passthrough
  // beyond NEXT_PUBLIC_* (PRD §12 Secrets, D-F10). The secret-bundle audit
  // (scripts/audit-secrets.mjs) enforces it on the build output.
};

export default nextConfig;