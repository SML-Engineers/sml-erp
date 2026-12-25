import { fireEvent, render, screen } from "@testing-library/react";
import { readFileSync } from "node:fs";

import "../i18n";
import { applyTheme, shownTheme, startTheme } from "../lib/theme";
import ThemeSwitch from "./ThemeSwitch";

function deviceDark(dark: boolean) {
  window.matchMedia = ((query: string) => ({
    matches: dark && query.includes("dark"),
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  })) as unknown as typeof window.matchMedia;
}

afterEach(() => {
  window.localStorage.removeItem("sml-theme");
  delete document.documentElement.dataset.theme;
});

test("a person switches to dark screens, kept on the device", () => {
  deviceDark(false);
  startTheme();
  expect(document.documentElement.dataset.theme).toBe("light");
  render(<ThemeSwitch />);
  expect(screen.getByLabelText("Theme")).toHaveValue("system");
  fireEvent.change(screen.getByLabelText("Theme"), { target: { value: "dark" } });
  expect(document.documentElement.dataset.theme).toBe("dark");
  expect(window.localStorage.getItem("sml-theme")).toBe("dark");
  fireEvent.change(screen.getByLabelText("Theme"), { target: { value: "light" } });
  expect(document.documentElement.dataset.theme).toBe("light");
});

test("'Same as this device' follows the phone or computer's own setting", () => {
  deviceDark(true);
  expect(shownTheme("system")).toBe("dark");
  applyTheme("system");
  expect(document.documentElement.dataset.theme).toBe("dark");
  deviceDark(false);
  expect(shownTheme("system")).toBe("light");
});

test("a choice saved on the device is used when the ERP opens again", () => {
  deviceDark(false);
  window.localStorage.setItem("sml-theme", "dark");
  startTheme();
  expect(document.documentElement.dataset.theme).toBe("dark");
  window.localStorage.setItem("sml-theme", "nonsense");
  startTheme();
  expect(document.documentElement.dataset.theme).toBe("light");
});

const css = readFileSync(`${process.cwd()}/src/styles.css`, "utf8");

/** The --color-… names set in one block of the style sheet. */
function namesIn(selector: string): Set<string> {
  const at = css.indexOf(`${selector} {`);
  const block = css.slice(at, css.indexOf("}", at));
  return new Set([...block.matchAll(/(--[\w-]+):/g)].map((m) => m[1]).filter((n) => n.startsWith("--color") || n.startsWith("--shadow") || n.startsWith("--overlay")));
}

test("dark mode gives every screen colour a dark version", () => {
  const light = namesIn(":root");
  const dark = namesIn(':root[data-theme="dark"]');
  expect(light.size).toBeGreaterThan(20);
  expect([...light].filter((n) => !dark.has(n))).toEqual([]);
});

test("every colour used on screen comes from the colour list, so dark mode can change it", () => {
  // Kept fixed on purpose: strong fills under white text, and paper previews that stay white.
  const allowed = [".bar.pending", ".oee-bar > span", ".saved-toast", "button.danger", ".bell-count", ".preview", ".designer-page"];
  const plain = css.replace(/\/\*[\s\S]*?\*\//g, "");
  const fixed: string[] = [];
  for (const m of plain.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const selector = m[1].trim();
    if (selector.startsWith(":root")) continue;
    if (allowed.some((a) => selector.startsWith(a))) continue;
    for (const line of m[2].split(";")) {
      if (/#[0-9a-fA-F]{3,8}\b|rgba?\(/.test(line)) fixed.push(`${selector}: ${line.trim()}`);
    }
  }
  expect(fixed).toEqual([]);
});
