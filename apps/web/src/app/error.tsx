"use client";

import { ErrorView } from "@/components/error-view";

/** A page that failed to render, inside the root layout. */
export default function ErrorPage({ retry }: { error: unknown; retry: () => void }) {
  return <ErrorView retry={retry} />;
}
