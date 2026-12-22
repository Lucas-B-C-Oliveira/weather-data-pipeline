import "server-only";
import { z } from "zod";

const schema = z.object({
  /** Where the server reaches the API. In Docker, the `api` service. */
  API_URL: z.url().default("http://localhost:8000"),
  /** Where a browser reaches the API, for links to its documentation. */
  API_PUBLIC_URL: z.url().default("http://localhost:8000"),
});

export const env = schema.parse(process.env);
