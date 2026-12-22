import { ThemeToggle } from "@/components/theme-toggle";
import { thermalColor } from "@/lib/thermal";

const MARK_STOPS = [-10, 5, 15, 25, 35];

export function SiteHeader() {
  return (
    <header className="flex items-center justify-between">
      <a href="/" className="flex items-center gap-2.5 font-display text-lg font-semibold">
        <span aria-hidden className="flex h-4 overflow-hidden rounded-[3px]">
          {MARK_STOPS.map((celsius) => (
            <span
              key={celsius}
              className="w-1.5"
              style={{ backgroundColor: thermalColor(celsius) }}
            />
          ))}
        </span>
        Weather Pipeline
      </a>
      <nav className="flex items-center gap-1 text-sm">
        <a
          href="/api-docs"
          className="rounded-lg px-3 py-2 text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
        >
          API reference
        </a>
        <ThemeToggle />
      </nav>
    </header>
  );
}
