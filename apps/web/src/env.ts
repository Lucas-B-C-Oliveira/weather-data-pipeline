import { createEnv } from "@t3-oss/env-nextjs";
import { z } from "zod";

/**
 * Every environment variable the web app reads, validated once, typed everywhere.
 *
 * - `server`: never sent to the browser. Reading one from a Client Component throws, instead of
 *   quietly giving `undefined` or leaking it into the bundle.
 * - `client`: only `NEXT_PUBLIC_*` names, inlined into the browser bundle at build time. None is
 *   needed yet; this is where one goes.
 *
 * `next.config.ts` imports this file, so a missing or malformed value fails `next build` and
 * `next dev` at once, not the first request that needs it. No secret lives here: the app talks
 * to an API that has no credentials.
 */
export const env = createEnv({
  server: {
    /** Where the server reaches the API. In Docker, the `api` service. */
    API_URL: z.url().default("http://localhost:8000"),
    /** Where a browser reaches the API, for links to its documentation. */
    API_PUBLIC_URL: z.url().default("http://localhost:8000"),
  },
  client: {},
  // Client values must be named one by one for Next.js to inline them; server values are read
  // from process.env at runtime.
  experimental__runtimeEnv: {},
  emptyStringAsUndefined: true,
});
