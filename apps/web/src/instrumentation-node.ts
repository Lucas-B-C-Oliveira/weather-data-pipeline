/** Next.js only logs an error thrown from `register()` and keeps serving: this exits the process. */
export async function stopOnInvalidEnvironment(): Promise<void> {
  try {
    await import("./env");
  } catch {
    // `env.ts` has already printed which variables are invalid.
    process.exit(1);
  }
}
