import { SiteHeader } from "@/components/site-header";

/** The frame of every page: header, content and the data credit. */
export function PageShell({ children }: { children: React.ReactNode }) {
  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-14 px-5 py-6 sm:px-8 sm:py-8">
      <SiteHeader />
      <main className="flex flex-col gap-14 pt-6 sm:pt-12">{children}</main>
      <footer className="border-t border-border pt-6 text-sm text-muted-foreground">
        Weather data by{" "}
        <a
          href="https://open-meteo.com"
          className="underline underline-offset-4 hover:text-foreground"
        >
          Open-Meteo
        </a>
        : weather model values, each valid at the start of a 15-minute interval.
      </footer>
    </div>
  );
}
