/** Light or dark screens. Each person chooses on their own device (like the language), so a
 * supervisor's phone can stay dark while the office computer stays light. "system" follows
 * the device's own setting. Printed documents are PDFs made on the server and stay white. */
export const THEMES = ["system", "light", "dark"] as const;
export type Theme = (typeof THEMES)[number];

const KEY = "sml-theme";

export function storedTheme(): Theme {
  try {
    const found = window.localStorage.getItem(KEY);
    return THEMES.includes(found as Theme) ? (found as Theme) : "system";
  } catch {
    return "system";
  }
}

function deviceIsDark(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-color-scheme: dark)").matches;
}

/** The colours actually shown for a choice: "system" becomes light or dark. */
export function shownTheme(theme: Theme): "light" | "dark" {
  if (theme === "system") return deviceIsDark() ? "dark" : "light";
  return theme;
}

export function applyTheme(theme: Theme): void {
  document.documentElement.dataset.theme = shownTheme(theme);
}

export function chooseTheme(theme: Theme): void {
  try {
    window.localStorage.setItem(KEY, theme);
  } catch {
    // Private browsing: the choice lasts until the page is closed.
  }
  applyTheme(theme);
}

/** Set the colours before the first screen is drawn, and follow the device if it changes
 * between light and dark (e.g. at sunset) while "system" is chosen. */
export function startTheme(): void {
  applyTheme(storedTheme());
  if (typeof window.matchMedia !== "function") return;
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", () => {
    if (storedTheme() === "system") applyTheme("system");
  });
}
