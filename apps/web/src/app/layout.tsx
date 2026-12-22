import type { Metadata, Viewport } from "next";
import { Bricolage_Grotesque, Geist } from "next/font/google";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { THEME_SCRIPT } from "@/lib/theme";
import "./globals.css";

const geist = Geist({ variable: "--font-geist", subsets: ["latin"] });
const bricolage = Bricolage_Grotesque({
  variable: "--font-bricolage",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Weather Pipeline",
  description: "The current weather of any city, collected from Open-Meteo and ranked.",
};

export const viewport: Viewport = {
  colorScheme: "dark light",
  themeColor: "#0c1020",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    // The theme script may add `light` to <html> before React hydrates: expected, not a mismatch.
    <html
      lang="en"
      className={`${geist.variable} ${bricolage.variable} antialiased`}
      suppressHydrationWarning
    >
      <head>
        {/* biome-ignore lint/security/noDangerouslySetInnerHtml: a constant, no user input */}
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      {/* Browser extensions (Grammarly, password managers) add attributes to <body>. */}
      <body className="min-h-dvh" suppressHydrationWarning>
        <TooltipProvider>{children}</TooltipProvider>
        <Toaster position="bottom-right" />
      </body>
    </html>
  );
}
