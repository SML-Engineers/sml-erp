import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, NavLink, Outlet, useLocation, useNavigate, useOutletContext } from "react-router";

import { signOut, type CurrentUser } from "../api/auth";
import GlobalSearch from "../components/GlobalSearch";
import LanguageSwitch from "../components/LanguageSwitch";
import NotificationBell from "../components/NotificationBell";
import ThemeSwitch from "../components/ThemeSwitch";
import TopBarNotice from "../components/TopBarNotice";
import { activeSection, saveMenuState, storedMenuState, type MenuState } from "../lib/menuState";
import { forgetDevice } from "../lib/offline";
import { pageAllowed, visibleMenu } from "./menu";

/** Pages inside the layout read the signed-in user from here. */
export function useMe(): CurrentUser {
  return useOutletContext<CurrentUser>();
}

export default function AppLayout({ user }: { user: CurrentUser }) {
  const { t } = useTranslation();
  const location = useLocation();
  const [menuOpen, setMenuOpen] = useState(false);
  const sections = visibleMenu(user.access, user.is_employee !== false);
  const current = activeSection(sections, location.pathname);
  const phone = usePhoneWidth();

  // Owner, 26 Dec 2026: each section heading opens and closes its section, and the whole menu
  // can be put away on a computer. Remembered for each person on this device. The first time,
  // only the main section and the section of the page being shown are open.
  const [menu, setMenu] = useState<MenuState>(
    () => storedMenuState(user.email) ?? { open: [sections[0]?.label, current].filter((l): l is string => !!l), hidden: false },
  );
  const changeMenu = (next: MenuState) => {
    setMenu(next);
    saveMenuState(user.email, next);
  };
  const toggleSection = (label: string) =>
    changeMenu({ ...menu, open: menu.open.includes(label) ? menu.open.filter((l) => l !== label) : [...menu.open, label] });

  // On a phone the menu covers the page; close it after choosing a page.
  useEffect(() => setMenuOpen(false), [location.pathname]);

  // The section of the page being shown is always open, so the person can see where they are.
  useEffect(() => {
    if (current && !menu.open.includes(current)) changeMenu({ ...menu, open: [...menu.open, current] });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current]);

  const menuShown = phone ? menuOpen : !menu.hidden;

  return (
    <div className={`app ${menuOpen ? "menu-open" : ""} ${menu.hidden ? "menu-hidden" : ""}`}>
      <header className="topbar">
        <button
          type="button"
          className="icon-button menu-toggle"
          aria-label={menuShown ? t("layout.hideMenu") : t("layout.showMenu")}
          title={menuShown ? t("layout.hideMenu") : t("layout.showMenu")}
          aria-expanded={menuShown}
          aria-controls="side-menu"
          onClick={() => (phone ? setMenuOpen((open) => !open) : changeMenu({ ...menu, hidden: !menu.hidden }))}
        >
          <span aria-hidden="true">☰</span>
        </button>
        <Link to="/" className="brand">
          {t("app.name")}
        </Link>
        <GlobalSearch />
        <TopBarNotice place="bar" />
        <div className="topbar-right">
          <NotificationBell />
          <UserMenu user={user} />
        </div>
      </header>

      <nav id="side-menu" className="sidebar" aria-label={t("layout.mainMenu")}>
        <div className="sidebar-user">
          <strong>{t("layout.welcome", { name: user.full_name })}</strong>
          <LanguageSwitch />
          <ThemeSwitch />
          <p className="muted small">{t("layout.timeNote")}</p>
        </div>
        <div className="menu-all">
          <button type="button" className="link-button" onClick={() => changeMenu({ ...menu, open: sections.map((s) => s.label) })}>
            {t("layout.openAll")}
          </button>
          <button
            type="button"
            className="link-button"
            onClick={() => changeMenu({ ...menu, open: current ? [current] : [] })}
          >
            {t("layout.closeAll")}
          </button>
        </div>
        {sections.map((section, n) => {
          const open = menu.open.includes(section.label);
          const listId = `menu-section-${n}`;
          return (
            <div key={section.label} className={`menu-section ${open ? "" : "closed"}`}>
              <h2>
                <button
                  type="button"
                  className="menu-heading"
                  aria-expanded={open}
                  aria-controls={listId}
                  onClick={() => toggleSection(section.label)}
                >
                  <span>{t(section.label)}</span>
                  <span className="menu-chevron" aria-hidden="true">
                    ▾
                  </span>
                </button>
              </h2>
              <ul id={listId} hidden={!open}>
                {section.items.map((item, i) => (
                  <li key={item.path}>
                    {item.group && item.group !== section.items[i - 1]?.group && <h3 className="menu-group">{t(item.group)}</h3>}
                    <NavLink to={item.path} end={item.path === "/"}>
                      {t(item.label)}
                    </NavLink>
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </nav>
      {menuOpen && (
        <button
          type="button"
          className="scrim"
          aria-label={t("layout.closeMenu")}
          onClick={() => setMenuOpen(false)}
        />
      )}

      <div className="content">
        <TopBarNotice place="page" />
        {pageAllowed(location.pathname, user.access) ? (
          <Outlet context={user} />
        ) : (
          <main className="page">
            <h1>{t("noAccess.title")}</h1>
            <p>{t("noAccess.help")}</p>
            <p>
              <Link to="/">{t("noAccess.home")}</Link>
            </p>
          </main>
        )}
      </div>
    </div>
  );
}

/** True at phone and small-tablet widths, where the menu slides in over the page. */
function usePhoneWidth(): boolean {
  const query = "(max-width: 900px)";
  const supported = typeof window !== "undefined" && typeof window.matchMedia === "function";
  const [phone, setPhone] = useState(() => supported && window.matchMedia(query).matches);
  useEffect(() => {
    if (!supported) return;
    const list = window.matchMedia(query);
    const change = () => setPhone(list.matches);
    list.addEventListener?.("change", change);
    return () => list.removeEventListener?.("change", change);
  }, [supported]);
  return phone;
}

function UserMenu({ user }: { user: CurrentUser }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      if (box.current && !box.current.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  async function handleSignOut() {
    await signOut().catch(() => undefined);
    forgetDevice(); // P3-21: the sign-in and report copies kept for offline use go too
    queryClient.clear();
    navigate("/login", { replace: true });
  }

  return (
    <div className="user-menu" ref={box}>
      <button
        type="button"
        className="user-button"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="avatar" aria-hidden="true">
          {user.full_name.slice(0, 1).toUpperCase()}
        </span>
        <span className="user-name">{user.full_name}</span>
      </button>
      {open && (
        <div className="user-dropdown" role="menu">
          <p className="muted">{user.email}</p>
          <Link role="menuitem" to="/account/password" onClick={() => setOpen(false)}>
            {t("layout.changePassword")}
          </Link>
          <Link role="menuitem" to="/account/notifications" onClick={() => setOpen(false)}>
            {t("bell.settingsTitle")}
          </Link>
          <button type="button" role="menuitem" className="link-button" onClick={handleSignOut}>
            {t("home.signOut")}
          </button>
        </div>
      )}
    </div>
  );
}
