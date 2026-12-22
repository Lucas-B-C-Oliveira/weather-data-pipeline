import { connection } from "next/server";
import { env } from "@/lib/env";

/** Sends the browser to the API reference (Scalar), wherever the API is published. */
export async function GET() {
  // Read the address at request time, not at build time.
  await connection();
  return Response.redirect(new URL("/docs", env.API_PUBLIC_URL), 307);
}
