/**
 * Runs once when the server starts. The production server (`server.js`, Next.js standalone) does
 * not load `next.config.ts`, so this is where a bad environment variable stops it at start-up
 * instead of failing the first request (see `env.ts`). The check needs Node.js (it exits the
 * process), so it lives in a file the Edge runtime never loads.
 */
export async function register() {
  if (process.env.NEXT_RUNTIME === "nodejs") {
    const { stopOnInvalidEnvironment } = await import("./instrumentation-node");
    await stopOnInvalidEnvironment();
  }
}
