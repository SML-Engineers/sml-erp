/** The side menu's open sections and whether it is hidden on a computer (owner, 26 Dec 2026:
 * "Can this menu be made a collapsible one?"). Kept on this device for each person, like the
 * language and the theme, so the Director's choices do not change the clerk's menu. */

export interface MenuState {
  /** Labels (translation keys) of the sections shown open. */
  open: string[];
  /** The whole menu is put away on a computer, giving the page the full width. */
  hidden: boolean;
}

const key = (person: string) => `sml-menu:${person}`;

/** The person's saved choices, or null when they have not opened or closed anything yet. */
export function storedMenuState(person: string): MenuState | null {
  try {
    const found = JSON.parse(window.localStorage.getItem(key(person)) ?? "null");
    if (!found || !Array.isArray(found.open)) return null;
    return { open: found.open.filter((label: unknown) => typeof label === "string"), hidden: found.hidden === true };
  } catch {
    return null;
  }
}

export function saveMenuState(person: string, state: MenuState): void {
  try {
    window.localStorage.setItem(key(person), JSON.stringify(state));
  } catch {
    // Private windows can refuse storage; the menu still works, it just forgets.
  }
}

/** Whether a menu link belongs to the page being shown (the same page or one under it). */
export function pathMatches(itemPath: string, pathname: string): boolean {
  if (itemPath === "/") return pathname === "/";
  return pathname === itemPath || pathname.startsWith(`${itemPath}/`);
}

/** The section holding the page being shown: the one with the closest (longest) matching link. */
export function activeSection(sections: { label: string; items: { path: string }[] }[], pathname: string): string | null {
  let best: { label: string; length: number } | null = null;
  for (const section of sections) {
    for (const item of section.items) {
      if (pathMatches(item.path, pathname) && (!best || item.path.length > best.length)) {
        best = { label: section.label, length: item.path.length };
      }
    }
  }
  return best?.label ?? null;
}
