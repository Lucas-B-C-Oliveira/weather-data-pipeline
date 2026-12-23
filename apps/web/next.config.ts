import path from "node:path";
import type { NextConfig } from "next";
// Validates every environment variable when the app builds; src/instrumentation.ts does it again
// when the server starts (see src/env.ts).
import "./src/env";

const isDev = process.env.NODE_ENV !== "production";

/**
 * Content Security Policy: only this origin may serve scripts, styles, images, fonts and data.
 * Scripts also allow inline code: Next.js streams its data as inline scripts and the theme is set
 * by one before first paint. A nonce would remove that need, but it forces every page to render
 * per request, giving up the prerendered shell; with no user content on the page, the trade is not
 * worth it. Development adds what hot reload needs (eval, a WebSocket).
 */
const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data:",
  "font-src 'self'",
  `connect-src 'self'${isDev ? " ws:" : ""}`,
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: csp },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=()" },
  // Ignored over plain HTTP; once deployed behind HTTPS, browsers never downgrade.
  { key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains" },
];

const nextConfig: NextConfig = {
  output: "standalone",
  // The monorepo's root, set rather than detected: the standalone server must land at
  // `.next/standalone/apps/web/server.js`, where the Dockerfile runs it (node_modules/next/dist/
  // docs/app/api-reference/config/next-config-js/output.md, "Caveats").
  outputFileTracingRoot: path.join(import.meta.dirname, "../.."),
  // T3 Env with standalone output must be transpiled, or the server bundle misses it
  // (env.t3.gg/docs/nextjs).
  transpilePackages: ["@t3-oss/env-nextjs", "@t3-oss/env-core"],
  cacheComponents: true,
  partialPrefetching: true,
  reactCompiler: true,
  poweredByHeader: false,
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
  turbopack: {
    root: path.join(import.meta.dirname, "../.."),
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
