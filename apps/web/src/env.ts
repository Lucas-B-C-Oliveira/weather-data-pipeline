import { createEnv } from "@t3-oss/env-nextjs";
import { z } from "zod";

/**
 * Every environment variable the web app reads, validated when the app builds (`next.config.ts`)
 * and when its server starts (`instrumentation.ts`), so a bad value fails the build or start-up,
 * not the first request. `server` values never reach the
 * browser: reading one from a Client Component throws.
 */
export const env = createEnv({
  server: {
    /** Where the server reaches the API. In Docker, the `api` service. */
    API_URL: z.url().default("http://localhost:8000"),
    /** Where a browser reaches the API, for links to its documentation. */
    API_PUBLIC_URL: z.url().default("http://localhost:8000"),
  },
  client: {},
  experimental__runtimeEnv: {},
  emptyStringAsUndefined: true,
});
