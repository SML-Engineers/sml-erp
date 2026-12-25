import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";
import { useLocation, useNavigate } from "react-router";

import { MIN_SEARCH_LENGTH, searchEverything, searchKey, type SearchResult } from "../api/search";
import { formatDate } from "../lib/time";

const WAIT_MS = 250;

/** Waits until the person stops typing for a moment, so each key press is not a search. */
function useSettled(value: string): string {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(value), WAIT_MS);
    return () => window.clearTimeout(timer);
  }, [value]);
  return settled;
}

/** One search box for everything, in the top bar of every page (owner, 25 Dec 2026). Type a
 * name or number and see the matching customers, suppliers, items and documents, grouped by
 * kind; choose one to open it. Arrow keys and Enter work too, and "/" jumps to the box. Only
 * what the person may see is found: the server checks each kind's area and their divisions. */
export default function GlobalSearch() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const location = useLocation();
  const listId = useId();
  const box = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [moreOf, setMoreOf] = useState("");
  const query = useSettled(text.trim());
  const ready = query.length >= MIN_SEARCH_LENGTH;
  const found = useQuery({
    queryKey: [...searchKey, query, moreOf],
    queryFn: () => searchEverything(query, moreOf),
    enabled: open && ready,
    staleTime: 30_000,
  });
  const groups = ready ? (found.data?.groups ?? []) : [];
  const flat: SearchResult[] = groups.flatMap((g) => g.results);

  // A new text starts again at the top, with every kind.
  useEffect(() => {
    setActive(0);
    setMoreOf("");
  }, [query]);

  // Close after going to another page.
  useEffect(() => setOpen(false), [location.pathname, location.search]);

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      if (box.current && !box.current.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  // "/" anywhere outside a field jumps to the search box, as on many websites.
  useEffect(() => {
    const jump = (event: globalThis.KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const typing = target && (["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) || target.isContentEditable);
      if (event.key === "/" && !typing && !event.ctrlKey && !event.metaKey && !event.altKey) {
        event.preventDefault();
        input.current?.focus();
      }
    };
    document.addEventListener("keydown", jump);
    return () => document.removeEventListener("keydown", jump);
  }, []);

  function go(result: SearchResult) {
    setOpen(false);
    setText("");
    input.current?.blur();
    navigate(result.url);
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape") {
      setOpen(false);
      input.current?.blur();
      return;
    }
    if (!flat.length) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setOpen(true);
      setActive((i) => (i + 1) % flat.length);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((i) => (i - 1 + flat.length) % flat.length);
    } else if (event.key === "Enter") {
      event.preventDefault();
      go(flat[Math.min(active, flat.length - 1)]);
    }
  }

  const showPanel = open && text.trim().length > 0;
  let index = -1;
  return (
    <div className="global-search" ref={box} role="search">
      <input
        ref={input}
        type="search"
        className="global-search-input"
        value={text}
        placeholder={t("search.placeholder")}
        aria-label={t("search.label")}
        role="combobox"
        aria-expanded={showPanel}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={showPanel && flat.length ? `${listId}-${active}` : undefined}
        autoComplete="off"
        enterKeyHint="search"
        onChange={(e) => {
          setText(e.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={onKeyDown}
      />
      {showPanel && (
        <div className="global-search-panel" id={listId} role="listbox" aria-label={t("search.results")}>
          {!ready && <p className="muted">{t("search.tooShort", { n: MIN_SEARCH_LENGTH })}</p>}
          {ready && found.isPending && <p className="muted">{t("common.loading")}</p>}
          {ready && found.isError && <p className="error">{t("common.error")}</p>}
          {ready && found.isSuccess && groups.length === 0 && <p className="muted">{t("search.none", { text: query })}</p>}
          {groups.map((group) => (
            <section key={group.key} className="global-search-group" aria-label={t(`search.kinds.${group.key}`)}>
              <h3>{t(`search.kinds.${group.key}`)}</h3>
              <ul>
                {group.results.map((result) => {
                  index += 1;
                  const mine = index;
                  return (
                    <li key={result.url + result.id}>
                      <button
                        type="button"
                        id={`${listId}-${mine}`}
                        role="option"
                        aria-selected={mine === active}
                        className={`global-search-result ${mine === active ? "active" : ""}`}
                        onMouseEnter={() => setActive(mine)}
                        onClick={() => go(result)}
                      >
                        <span className="global-search-title">{result.title}</span>
                        {result.status && <span className="global-search-status">{result.status}</span>}
                        {(result.subtitle || result.date) && (
                          <span className="global-search-sub muted">
                            {[result.subtitle, result.date ? formatDate(result.date) : ""].filter(Boolean).join(" · ")}
                          </span>
                        )}
                      </button>
                    </li>
                  );
                })}
              </ul>
              {group.more && !moreOf && (
                <button type="button" className="link-button small" onClick={() => setMoreOf(group.key)}>
                  {t("search.more", { kind: t(`search.kinds.${group.key}`) })}
                </button>
              )}
            </section>
          ))}
          {moreOf && (
            <button type="button" className="link-button small" onClick={() => setMoreOf("")}>
              {t("search.allKinds")}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
