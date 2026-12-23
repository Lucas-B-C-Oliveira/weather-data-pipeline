"use client";

import { ErrorView } from "@/components/error-view";
import "./globals.css";

/**
 * A failure in the root layout itself. It replaces that layout, so it brings its own <html>,
 * <body> and styles (node_modules/next/dist/docs/app/api-reference/file-conventions/error.md,
 * "Global Error"); it follows the system's colour scheme.
 */
export default function GlobalError({ retry }: { error: unknown; retry: () => void }) {
  return (
    <html lang="en">
      <body className="min-h-dvh antialiased">
        <title>Weather Pipeline: out of reach</title>
        <ErrorView retry={retry} />
      </body>
    </html>
  );
}
