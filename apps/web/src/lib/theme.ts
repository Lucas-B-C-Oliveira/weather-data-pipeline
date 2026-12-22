/**
 * Light or dark. Dark is the default; a reader's choice is kept in localStorage and applied by
 * `THEME_SCRIPT` before the first paint, so the page never flashes the wrong theme. Only the light
 * theme adds a class (`.light` on <html>): the dark one is the plain stylesheet.
 */
export type Theme = "dark" | "light";

export const THEME_KEY = "theme";

/** Runs inline in <head>, before anything is painted. */
export const THEME_SCRIPT = `try{if(localStorage.getItem("${THEME_KEY}")==="light")document.documentElement.classList.add("light")}catch(e){}`;

export function applyTheme(theme: Theme): void {
  document.documentElement.classList.toggle("light", theme === "light");
  try {
    localStorage.setItem(THEME_KEY, theme);
  } catch {
    // Private mode or storage disabled: the theme still applies to this page.
  }
}
