"use client";

import { MoonIcon, SunIcon } from "lucide-react";
import { applyTheme } from "@/lib/theme";

/**
 * Switches between the dark and light themes. Which icon and label show is decided by CSS from
 * the class on <html>, so the server and the browser render the same markup.
 */
export function ThemeToggle() {
  return (
    <button
      type="button"
      onClick={() =>
        applyTheme(document.documentElement.classList.contains("light") ? "dark" : "light")
      }
      className="rounded-lg p-2 text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
    >
      <SunIcon className="size-4 light:hidden" aria-hidden />
      <MoonIcon className="hidden size-4 light:block" aria-hidden />
      <span className="sr-only light:hidden">Switch to the light theme</span>
      <span className="hidden light:sr-only">Switch to the dark theme</span>
    </button>
  );
}
