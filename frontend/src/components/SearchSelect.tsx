import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";

export interface SearchOption {
  value: string;
  label: string;
}

/** Entries drawn at once. The list scrolls; past this many, typing narrows it. */
const SHOWN = 200;

/** Every word typed must appear somewhere in the label ("elec" finds "6100 Electricity",
 * "6100" too), in any order, ignoring case. */
export function matches(label: string, text: string): boolean {
  const haystack = label.toLowerCase();
  return text
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .every((word) => haystack.includes(word));
}

/** A drop-down that can also be searched by typing any part of an entry (a long list such as
 * the chart of accounts or the payees). A click on the box or its ▾ opens the whole list
 * (owner, 26 Dec 2026: "a drop down for Find the payee, and the same everywhere"); typing
 * narrows it. Arrow keys and Enter work as in a normal list; Escape closes it. */
export default function SearchSelect(props: {
  label: string;
  options: SearchOption[];
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  disabled?: boolean;
  /** For a list the server searches (it sends back only the first matches): called with what is
   * typed, and the options given are shown as they are. */
  onSearch?: (text: string) => void;
  /** Read out with the list, when it differs from the box's title. */
  listLabel?: string;
  /** Only where the place already names the box (a table column, a short inline row): the title
   * is then read out but not shown. Everywhere else the title is shown above the box (T54). */
  hideLabel?: boolean;
}) {
  const { t } = useTranslation();
  const listId = useId();
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  // The entry last chosen here, for a server-searched list that no longer holds it.
  const [picked, setPicked] = useState<SearchOption | null>(null);
  const chosen = props.options.find((o) => o.value === props.value) ?? (picked?.value === props.value ? picked : undefined);
  const [open, setOpen] = useState(false);
  const [text, setText] = useState<string | null>(null); // null: not typing, show the chosen entry
  const [active, setActive] = useState(0);
  const found = text && !props.onSearch ? props.options.filter((o) => matches(o.label, text)) : props.options;
  const shown = found.slice(0, SHOWN);

  // Keep the entry the arrow keys are on in view when the list scrolls.
  useEffect(() => {
    if (!open) return;
    const row = listRef.current?.querySelectorAll<HTMLElement>('[role="option"]')[active];
    row?.scrollIntoView?.({ block: "nearest" });
  }, [open, active]);

  function openList() {
    if (props.disabled || open) return;
    // Opening the whole list: the entry chosen now is the one marked, else the first (T40).
    const at = shown.findIndex((o) => o.value === props.value);
    setActive(text === null && at >= 0 ? at : 0);
    setOpen(true);
  }

  function search(value: string | null) {
    setText(value);
    if (props.onSearch && value !== text) props.onSearch(value ?? "");
  }

  function close() {
    setOpen(false);
    search(null);
  }

  function pick(option: SearchOption | undefined) {
    if (option) {
      setPicked(option);
      props.onChange(option.value);
    }
    close();
  }

  function key(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (!open) return openList();
      setActive((i) => Math.min(i + 1, Math.max(shown.length - 1, 0)));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((i) => Math.max(i - 1, 0));
    } else if (event.key === "Enter" && open) {
      event.preventDefault(); // choosing an entry must not submit the form
      pick(shown[active]);
    } else if (event.key === "Escape") {
      close();
    }
  }

  const box = (
    <div className="search-select">
      <input
        ref={inputRef}
        id={inputId}
        role="combobox"
        aria-label={props.hideLabel ? props.label : undefined}
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        autoComplete="off"
        disabled={props.disabled}
        placeholder={props.placeholder ?? t("common.clickOrType")}
        value={text ?? chosen?.label ?? ""}
        onFocus={(e) => e.target.select()}
        onClick={openList}
        onChange={(e) => {
          search(e.target.value);
          setActive(0);
          setOpen(true);
        }}
        onKeyDown={key}
        onBlur={close} // leaving without choosing keeps the entry chosen before
      />
      <button
        type="button"
        className="search-select-arrow"
        tabIndex={-1}
        aria-label={t("common.showList", { name: props.label })}
        disabled={props.disabled}
        // mousedown, not click: the box keeps its focus, so the list stays open
        onMouseDown={(e) => {
          e.preventDefault();
          if (open) return close();
          inputRef.current?.focus();
          openList();
        }}
      >
        ▾
      </button>
      {open && (
        <ul ref={listRef} id={listId} role="listbox" aria-label={props.listLabel ?? props.label} className="search-select-list">
          {shown.map((o, i) => (
            <li
              key={o.value}
              role="option"
              aria-selected={i === active}
              className={i === active ? "active" : undefined}
              // mousedown, not click: it runs before the box loses focus and closes the list
              onMouseDown={(e) => {
                e.preventDefault();
                pick(o);
              }}
            >
              {o.label}
            </li>
          ))}
          {found.length === 0 && <li className="muted">{t("common.noMatches")}</li>}
          {found.length > SHOWN && (
            <li className="muted">{t("common.moreMatches", { count: String(found.length - SHOWN) })}</li>
          )}
        </ul>
      )}
    </div>
  );
  if (props.hideLabel) return box;
  return (
    <div className="search-select-field">
      <label htmlFor={inputId}>{props.label}</label>
      {box}
    </div>
  );
}
