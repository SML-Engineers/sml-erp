import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { beforeEach, describe, vi } from "vitest";

import type { CurrentUser } from "../api/auth";
import { mockApi, sampleUser } from "../test-utils";
import AppLayout from "./AppLayout";
import { visibleMenu } from "./menu";

beforeEach(() => window.localStorage.clear());

function renderLayout(user: CurrentUser, path = "/") {
  const client = new QueryClient();
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<AppLayout user={user} />}>
            <Route index element={<p>Dashboard content</p>} />
            <Route path="admin/users" element={<p>Users content</p>} />
          </Route>
          <Route path="/login" element={<p>Login page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const clerk: CurrentUser = {
  ...sampleUser,
  full_name: "Nimal Perera",
  access: {
    areas: { dashboard: ["view"], vouchers: ["enter", "view"] },
    actions: ["report_report_builder", "report_vouchers", "report_payables"],
    divisions: ["IM"],
  },
};
const ALL_REPORTS = ["report_builder", "report_packs", "financial", "accountant", "tax", "wip", "receivables", "order_profits", "snapshot"].map((k) => `report_${k}`);

const admin: CurrentUser = {
  ...sampleUser,
  full_name: "Admin",
  access: {
    areas: { users: ["enter", "manage", "view"], audit_logs: ["view"] },
    actions: [],
    divisions: "all",
  },
};

test("the menu shows only areas the user can view", () => {
  renderLayout(clerk);
  const menu = screen.getByRole("navigation", { name: "Main menu" });
  expect(within(menu).getByRole("link", { name: "Dashboard" })).toBeInTheDocument();
  expect(within(menu).queryByText("Administration")).not.toBeInTheDocument();
  expect(within(menu).queryByRole("link", { name: "Users" })).not.toBeInTheDocument();
  expect(within(menu).queryByRole("link", { name: "Audit log" })).not.toBeInTheDocument();
});

/** Pretends the screen is phone-sized (900 px or narrower) or a computer's. */
function screenWidth(phone: boolean) {
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query: string) =>
      ({ matches: phone, media: query, addEventListener: () => {}, removeEventListener: () => {} }) as unknown as MediaQueryList,
  );
}
if (typeof window.matchMedia !== "function") window.matchMedia = (() => ({ matches: false })) as unknown as typeof window.matchMedia;

const heading = (name: string) =>
  within(screen.getByRole("navigation", { name: "Main menu" })).getByRole("button", { name });

test("administrators see the administration pages", () => {
  renderLayout(admin);
  const menu = screen.getByRole("navigation", { name: "Main menu" });
  fireEvent.click(heading("Administration"));
  expect(within(menu).getByRole("link", { name: "Users" })).toBeInTheDocument();
  expect(within(menu).getByRole("link", { name: "Access review" })).toBeInTheDocument();
  expect(within(menu).getByRole("link", { name: "Audit log" })).toBeInTheDocument();
});

test("menu items lead to their pages", () => {
  renderLayout(admin);
  expect(screen.getByText("Dashboard content")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Open all" }));
  fireEvent.click(screen.getByRole("link", { name: "Users" }));
  expect(screen.getByText("Users content")).toBeInTheDocument();
});

test("on a phone the menu button opens and closes the menu", () => {
  screenWidth(true);
  renderLayout(clerk);
  const toggle = screen.getByRole("button", { name: "Show the menu" });
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  fireEvent.click(toggle);
  expect(toggle).toHaveAttribute("aria-expanded", "true");
  fireEvent.click(screen.getByRole("button", { name: "Close menu" }));
  expect(toggle).toHaveAttribute("aria-expanded", "false");
});

test("the user menu signs out", async () => {
  mockApi({ "POST /api/v1/auth/logout/": { body: { status: "signed_out" } } });
  renderLayout(clerk);
  fireEvent.click(screen.getByRole("button", { name: /Nimal Perera/ }));
  expect(screen.getByRole("menuitem", { name: "Change password" })).toHaveAttribute(
    "href",
    "/account/password",
  );
  fireEvent.click(screen.getByRole("menuitem", { name: "Sign out" }));
  expect(await screen.findByText("Login page")).toBeInTheDocument();
});

test("empty menu sections are left out", () => {
  expect(visibleMenu(clerk.access).map((s) => s.label)).toEqual(["menu.main", "menu.reports", "menu.vouchers"]);
});

test("the Reports menu holds only the reports the user's role allows, under their area", () => {
  // Owner, 25 Dec 2026: one Reports menu grouped by area, as in SAP's.
  const reports = (access: CurrentUser["access"]) => visibleMenu(access).find((s) => s.label === "menu.reports")?.items ?? [];
  expect(reports(clerk.access).map((i) => i.label)).toEqual(["rb.title", "voucherReports.title", "apr.title"]);
  const accountant = { areas: { financial_reports: ["view"], accounting: ["view"], dashboard: ["view"] }, actions: ALL_REPORTS, divisions: "all" } as CurrentUser["access"];
  const items = reports(accountant);
  expect(items.find((i) => i.label === "fr.title")?.group).toBe("menu.rg.financials");
  expect(items.find((i) => i.label === "rr.title")?.group).toBe("menu.rg.salesPurchasing");
  expect(items.map((i) => i.label)).not.toContain("prr.title");
  // Each report is in one place only, apart from the stock page, which Stores also works in.
  const all = visibleMenu({ ...accountant, areas: { ...accountant!.areas, stores: ["view"] } }).flatMap((s) => s.items.map((i) => i.path));
  expect(all.filter((p) => p === "/reports/financial")).toHaveLength(1);
  expect(all.filter((p) => p === "/stock")).toHaveLength(2);
});

test("each report needs its own right; with none there is no Reports menu", () => {
  // Owner, 25 Dec 2026: the Admin decides which reports each person sees, or none.
  const without = { ...clerk.access!, actions: ["report_vouchers"] };
  const labels = visibleMenu(without).flatMap((s) => s.items.map((i) => i.label));
  expect(labels).toContain("voucherReports.title");
  expect(labels).not.toContain("apr.title");
  expect(labels).not.toContain("rb.title");
  const none = { ...clerk.access!, actions: [] };
  expect(visibleMenu(none).map((s) => s.label)).toEqual(["menu.main", "menu.vouchers"]);
});

test("the Reports menu shows each area's heading once", () => {
  renderLayout({ ...clerk, access: { areas: { dashboard: ["view"], financial_reports: ["view"], accounting: ["view"] }, actions: ALL_REPORTS, divisions: "all" } });
  const menu = screen.getByRole("navigation", { name: "Main menu" });
  expect(within(menu).getByRole("heading", { name: "Reports" })).toBeInTheDocument();
  fireEvent.click(heading("Reports"));
  expect(within(menu).getAllByRole("heading", { name: "Financials" })).toHaveLength(1);
  expect(within(menu).getByRole("link", { name: "Financial reports" })).toHaveAttribute("href", "/reports/financial");
});

test("My pay and leave is only for people linked to an employee record", () => {
  // Owner, 12 Nov 2026.
  const items = (isEmployee: boolean) => visibleMenu(clerk.access, isEmployee).flatMap((s) => s.items.map((i) => i.label));
  expect(items(true)).toContain("my.title");
  expect(items(false)).not.toContain("my.title");
  expect(items(false)).toContain("menu.dashboard");
});

// Owner, 26 Dec 2026: "Can this menu (left menu) be made a collapsible one?"
describe("the collapsible menu", () => {
  const director: CurrentUser = {
    ...admin,
    email: "director@example.com",
    full_name: "Director",
    access: { areas: { users: ["enter", "manage", "view"], audit_logs: ["view"], vouchers: ["view", "approve"] }, actions: [], divisions: "all" },
  };
  const menu = () => screen.getByRole("navigation", { name: "Main menu" });

  test("at first only the main section and the section of the page shown are open", () => {
    renderLayout(director, "/admin/users");
    expect(heading("Main")).toHaveAttribute("aria-expanded", "true");
    expect(heading("Administration")).toHaveAttribute("aria-expanded", "true");
    expect(heading("Vouchers")).toHaveAttribute("aria-expanded", "false");
    expect(within(menu()).getByRole("link", { name: "Users" })).toBeInTheDocument();
    expect(within(menu()).queryByRole("link", { name: "Payment vouchers" })).not.toBeInTheDocument();
  });

  test("a heading opens and closes its section", () => {
    renderLayout(director);
    fireEvent.click(heading("Vouchers"));
    expect(heading("Vouchers")).toHaveAttribute("aria-expanded", "true");
    expect(within(menu()).getByRole("link", { name: "Payment vouchers" })).toBeInTheDocument();
    fireEvent.click(heading("Vouchers"));
    expect(within(menu()).queryByRole("link", { name: "Payment vouchers" })).not.toBeInTheDocument();
  });

  test("open all and close all; close all keeps the section of the page shown", () => {
    renderLayout(director, "/admin/users");
    fireEvent.click(screen.getByRole("button", { name: "Open all" }));
    for (const name of ["Main", "Vouchers", "Administration"]) expect(heading(name)).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(screen.getByRole("button", { name: "Close all" }));
    expect(heading("Main")).toHaveAttribute("aria-expanded", "false");
    expect(heading("Vouchers")).toHaveAttribute("aria-expanded", "false");
    expect(heading("Administration")).toHaveAttribute("aria-expanded", "true");
  });

  test("each person's choices are remembered, and do not change another person's menu", () => {
    const first = renderLayout(director, "/admin/users");
    fireEvent.click(heading("Vouchers"));
    fireEvent.click(heading("Main"));
    first.unmount();

    renderLayout(director, "/admin/users");
    expect(heading("Vouchers")).toHaveAttribute("aria-expanded", "true");
    expect(heading("Main")).toHaveAttribute("aria-expanded", "false");
    cleanup();

    renderLayout({ ...director, email: "clerk@example.com" }, "/admin/users");
    expect(heading("Vouchers")).toHaveAttribute("aria-expanded", "false");
    expect(heading("Main")).toHaveAttribute("aria-expanded", "true");
  });

  test("going to a page opens its section, even if the person had closed it", () => {
    renderLayout(director);
    fireEvent.click(heading("Administration"));
    const users = within(menu()).getByRole("link", { name: "Users" });
    fireEvent.click(heading("Main"));
    expect(heading("Main")).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(users);
    expect(screen.getByText("Users content")).toBeInTheDocument();
    fireEvent.click(heading("Administration"));
    expect(heading("Administration")).toHaveAttribute("aria-expanded", "false");
    // Back to the dashboard: its section, Main, opens again by itself.
    fireEvent.click(screen.getByRole("link", { name: "SML ERP" }));
    expect(heading("Main")).toHaveAttribute("aria-expanded", "true");
  });

  test("on a computer the menu button hides the whole menu, and it stays hidden", () => {
    screenWidth(false);
    const first = renderLayout(director);
    const toggle = screen.getByRole("button", { name: "Hide the menu" });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).toHaveAccessibleName("Show the menu");
    expect(first.container.querySelector(".app")).toHaveClass("menu-hidden");
    first.unmount();

    renderLayout(director);
    expect(screen.getByRole("button", { name: "Show the menu" })).toHaveAttribute("aria-expanded", "false");
  });
});
