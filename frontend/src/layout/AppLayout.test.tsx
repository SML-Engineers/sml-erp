import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";

import type { CurrentUser } from "../api/auth";
import { mockApi, sampleUser } from "../test-utils";
import AppLayout from "./AppLayout";
import { visibleMenu } from "./menu";

function renderLayout(user: CurrentUser) {
  const client = new QueryClient();
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/"]}>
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

test("administrators see the administration pages", () => {
  renderLayout(admin);
  const menu = screen.getByRole("navigation", { name: "Main menu" });
  expect(within(menu).getByRole("link", { name: "Users" })).toBeInTheDocument();
  expect(within(menu).getByRole("link", { name: "Access review" })).toBeInTheDocument();
  expect(within(menu).getByRole("link", { name: "Audit log" })).toBeInTheDocument();
});

test("menu items lead to their pages", () => {
  renderLayout(admin);
  expect(screen.getByText("Dashboard content")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("link", { name: "Users" }));
  expect(screen.getByText("Users content")).toBeInTheDocument();
});

test("on a phone the menu button opens and closes the menu", () => {
  renderLayout(clerk);
  const toggle = screen.getByRole("button", { name: "Menu" });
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
