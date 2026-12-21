import { MutationCache, type Mutation } from "@tanstack/react-query";

/*
 * A clear "Saved." after every Save button (retest 20-21 Dec 2026: "Save the invoice" and
 * "Save draft" showed nothing, so the clerk could not tell whether the work was kept).
 *
 * Rather than add a message to each of the many forms, the app watches which button started
 * a request to the server. When a request started by a Save button succeeds, a short
 * "Saved." message appears at the bottom of the screen. A button can opt out with
 * data-saved-toast="off" (e.g. one that already shows its own result).
 */

/** English "Save…" or "Make the draft…", or Sinhala "…සුරකින්න" ("save") at the start or end of the label. */
const SAVE_LABEL = /^\s*(save\b|make the draft\b)|සුරකින්න/i;

/** How long after a click a request still counts as started by that button. */
const CLICK_WINDOW_MS = 1500;

let lastButton: { element: HTMLElement; at: number } | null = null;
const startedBy = new WeakMap<Mutation<unknown, unknown, unknown>, HTMLElement>();
const listeners = new Set<(text: number) => void>();
let counter = 0;

function remember(element: Element | null | undefined) {
  const button = element?.closest?.("button, input[type=submit]");
  if (button instanceof HTMLElement) lastButton = { element: button, at: Date.now() };
}

/** Start watching clicks and form submits (also Enter in a form). Safe to call twice. */
let watching = false;
export function watchSaveButtons() {
  if (watching || typeof document === "undefined") return;
  watching = true;
  document.addEventListener("click", (e) => remember(e.target as Element), true);
  document.addEventListener("submit", (e) => remember((e as SubmitEvent).submitter), true);
}

export function isSaveButton(element: HTMLElement): boolean {
  if (element.dataset.savedToast === "off") return false;
  const label = element instanceof HTMLInputElement ? element.value : (element.textContent ?? "");
  return SAVE_LABEL.test(label);
}

/** Called by the toast to hear about each successful save. */
export function onSaved(listener: (id: number) => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** The query client's mutation cache, which reports successful saves. */
export function savedToastMutationCache() {
  watchSaveButtons();
  return new MutationCache({
    onMutate: (_variables, mutation) => {
      if (lastButton && Date.now() - lastButton.at <= CLICK_WINDOW_MS && isSaveButton(lastButton.element)) {
        startedBy.set(mutation, lastButton.element);
      }
      lastButton = null;
    },
    onSuccess: (_data, _variables, _context, mutation) => {
      if (!startedBy.has(mutation)) return;
      startedBy.delete(mutation);
      counter += 1;
      listeners.forEach((listener) => listener(counter));
    },
  });
}
