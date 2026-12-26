import { fireEvent, screen, waitFor, within } from "@testing-library/react";

import type { CustomersTab, CustomerTab, MoneyTab, PeopleTab, SnapshotOverview } from "../api/snapshot";
import { shortAmount } from "../components/charts/SnapshotCharts";
import { mockApi, renderAt } from "../test-utils";
import SnapshotPage from "./SnapshotPage";

const overview: SnapshotOverview = {
  today: "2026-12-25",
  tabs: ["money", "customers", "people"],
  company: true,
  divisions: [
    { code: "IM", name: "Injection moulding" },
    { code: "WS", name: "Workshop" },
  ],
};

const months = Array.from({ length: 12 }, (_, i) => {
  const month = `${i < 9 ? 2026 : 2027}-${String(((i + 3) % 12) + 1).padStart(2, "0")}`;
  return i < 9
    ? { month, from: `${month}-01`, to: `${month}-28`, income: "1000.00", costs: "700.00", profit: "300.00" }
    : { month, income: null, costs: null };
});

const money: MoneyTab = {
  today: "2026-12-25",
  division: null,
  year: { label: "2026-27", from: "2026-04-01", to: "2026-12-25" },
  headline: {
    profit_month: "300.00",
    month_from: "2026-12-01",
    income_year: "9000.00",
    costs_year: "6300.00",
    profit_year: "2700.00",
    profit_same_period_last_year: "-500.00",
    income_same_period_last_year: "12000.00",
    income_change_pct: "-25.0",
    margin_pct: "30.0",
  },
  trend: { label: "2026-27", last_year: false, months },
  years: [
    {
      label: "2025-26", from: "2025-04-01", to: "2026-03-31", same_to: "2025-12-25", current: false,
      income: "20000.00", costs: "15000.00", profit: "5000.00",
      income_same_period: "12000.00", costs_same_period: "12500.00", profit_same_period: "-500.00",
    },
    {
      label: "2026-27", from: "2026-04-01", to: "2026-12-25", same_to: "2026-12-25", current: true,
      income: "9000.00", costs: "6300.00", profit: "2700.00",
      income_same_period: "9000.00", costs_same_period: "6300.00", profit_same_period: "2700.00",
    },
  ],
  cost_groups: {
    from: "2026-04-01", to: "2026-12-25", total: "6300.00",
    groups: [
      { account_id: 61, name: "Cost of sales", amount: "5000.00" },
      { account_id: null, name: "Other costs", amount: "1300.00" },
    ],
  },
  balances: [
    { kind: "bank", label: "Main bank current", amount: "78600.00", account_id: 10 },
    { kind: "receivables", label: "Customers owe us", amount: "5000.00", account_id: null },
  ],
};

const customers: CustomersTab = {
  today: "2026-12-25",
  division: null,
  headline: {
    open_lkr: "5000.00", overdue_lkr: "1200.00", overdue_count: 1, customers_owing: 2,
    average_days: "41.5", average_late: "6.0", paid_lkr: "9000.00",
  },
  owing: [
    { customer_id: 7, code: "C-007", customer: "Sample Customer A", open_lkr: "3000.00", overdue_lkr: "1200.00", invoices: 2, oldest_due: "2026-12-10", days_overdue: 15 },
    { customer_id: 8, code: "C-008", customer: "Sample Customer B", open_lkr: "2000.00", overdue_lkr: "0.00", invoices: 1, oldest_due: "2027-01-10", days_overdue: -16 },
  ],
  aging: { current: "3800.00", d30: "1200.00", d60: "0.00", d90: "0.00", over90: "0.00" },
  invoices: { from: "2026-04-01", to: "2026-12-25", count: 4, billed_lkr: "14000.00", paid_lkr: "9000.00", unpaid_lkr: "5000.00" },
  to_act: [
    { label: "Receipts waiting for approval", count: 1, amount: "250.00", link: "/receipts" },
    { label: "Overdue invoices", count: 1, amount: "1200.00", link: "/receivables" },
  ],
  recent_receipts: [{ id: 3, number: "RC-3", customer: "Sample Customer A", date: "2026-12-20", method: "Bank transfer", amount_lkr: "9000.00", status: "Approved and posted" }],
  top: { from: "2026-04-01", to: "2026-12-25", total: "14000.00", rows: [{ customer_id: 7, code: "C-007", customer: "Sample Customer A", sales_lkr: "10000.00", same_period_last_year: "8000.00" }] },
};

const customer: CustomerTab = {
  today: "2026-12-25",
  customer: { id: 7, code: "C-007", name: "Sample Customer A", phone: "", email: "", terms_days: 30, credit_limit: "4000.00", active: true },
  since: "2016-11-02",
  open_lkr: "3000.00",
  overdue_lkr: "1200.00",
  advances_lkr: "0.00",
  headroom_lkr: "1000.00",
  days_to_pay: { average_days: null, average_late: null, paid_lkr: "0.00" },
  sales: {
    year_label: "2026-27", this_year: "10000.00", same_period_last_year: "8000.00",
    months: months.map((m) => ({ month: m.month, this_year: m.income, last_year: "500.00" })),
    years: [{ label: "2026-27", sales_lkr: "10000.00", current: true }],
  },
  recent_invoices: [{ id: 11, number: "W1-0011", date: "2026-11-10", due_date: "2026-12-10", total_lkr: "3000.00", open_lkr: "1200.00", overdue: true }],
  recent_receipts: [],
  best_products: [{ product: "DS-114", description: "Drive shaft", unit: "pcs", quantity: "20.000", amount: "10000.00" }],
  open_orders: { count: 0, total_lkr: "0.00", rows: [] },
};

const people: PeopleTab = {
  today: "2026-12-25",
  division: "WS",
  headline: { working: 12, joined_12m: 2, left_12m: 1, on_leave_today: 1 },
  by_type: [{ type: "permanent", label: "Permanent", count: 12 }],
  by_division: [{ division: "WS", count: 12 }],
  payroll: months.map((m) => ({ month: m.month, gross: null, cost: null, net: null, people: 0 })),
  on_leave: [{ employee: "E001", name: "A. Person", leave: "Annual", until: "2026-12-26", half_day: false }],
};

test("the snapshot shows only the tabs the person may open, and the money tab opens its reports", async () => {
  const calls = mockApi({
    "GET /api/v1/snapshot/": { body: overview },
    "GET /api/v1/snapshot/money/": { body: money },
    "GET /api/v1/snapshot/money/?division=WS": { body: { ...money, division: "WS" } },
    "GET /api/v1/snapshot/money/?year=last": { body: { ...money, trend: { ...money.trend, label: "2025-26", last_year: true } } },
  });
  renderAt("/snapshot", <SnapshotPage />, "/snapshot");
  const tabs = await screen.findAllByRole("tab");
  expect(tabs.map((t) => t.textContent)).toEqual(["Money", "Customers", "One customer", "People"]);
  expect(screen.queryByRole("tab", { name: "Suppliers" })).toBeNull();

  const month = await screen.findByRole("link", { name: /Profit this month/ });
  expect(month).toHaveAttribute("href", "/reports/financial?tab=pl&from=2026-12-01&to=2026-12-25");
  expect(screen.getByRole("link", { name: /Income this year/ })).toHaveTextContent("-25.0% against the same months last year");
  // A loss is marked, not only shown in a colour.
  expect(screen.getByRole("link", { name: /Profit 2026-27 so far/ })).toHaveTextContent("Same months last year: -500.00");
  // Months still to come are not drawn as nil.
  expect(screen.getByRole("img", { name: /December 2026: Income 1,000.00, Costs 700.00/ })).toBeInTheDocument();
  expect(screen.getByRole("img", { name: /March 2027: Income –, Costs –/ })).toBeInTheDocument();
  // Each cost group opens its ledger; "Other costs" is grey and has no link.
  expect(screen.getByRole("link", { name: "Cost of sales" })).toHaveAttribute(
    "href",
    "/reports/financial?tab=gl&account=61&from=2026-04-01&to=2026-12-25",
  );
  expect(screen.queryByRole("link", { name: "Other costs" })).toBeNull();
  expect(screen.getByRole("link", { name: "Customers owe us" })).toHaveAttribute("href", "/receivables");

  fireEvent.click(screen.getByRole("button", { name: "WS" }));
  await waitFor(() => expect(calls).toHaveBeenCalledWith("/api/v1/snapshot/money/?division=WS", expect.anything()));
  fireEvent.click(screen.getByRole("button", { name: "All" }));
  fireEvent.click(screen.getByRole("button", { name: "Last year" }));
  await waitFor(() => expect(calls).toHaveBeenCalledWith("/api/v1/snapshot/money/?year=last", expect.anything()));
  expect(await screen.findByRole("heading", { name: /Income and costs by month, 2025-26/ })).toBeInTheDocument();
});

test("the figures behind a chart are one click away", async () => {
  mockApi({
    "GET /api/v1/snapshot/": { body: overview },
    "GET /api/v1/snapshot/money/": { body: money },
  });
  renderAt("/snapshot", <SnapshotPage />, "/snapshot");
  const chart = await screen.findByRole("figure", { name: /Income and costs by month/ });
  fireEvent.click(within(chart).getByText("Show the figures"));
  const row = within(chart).getByRole("row", { name: /December 2026/ });
  expect(row).toHaveTextContent("1,000.00");
  expect(row).toHaveTextContent("700.00");
});

test("customers who owe money open their own tab", async () => {
  mockApi({
    "GET /api/v1/snapshot/": { body: overview },
    "GET /api/v1/snapshot/customers/": { body: customers },
    "GET /api/v1/snapshot/customer/?customer=7": { body: customer },
  });
  renderAt("/snapshot?tab=customers", <SnapshotPage />, "/snapshot");
  const owing = await screen.findByRole("heading", { name: "Customers who owe money" });
  const panel = owing.closest("section")!;
  expect(within(panel).getByText(/10\/12\/2026 · 15 days late/)).toHaveClass("danger-text");
  expect(within(panel).getAllByRole("link", { name: "Sample Customer A" })[0]).toHaveAttribute(
    "href",
    "/snapshot?tab=customer&customer=7",
  );
  expect(screen.getByRole("link", { name: /^Overdue LKR/ })).toHaveTextContent("1 overdue invoice");
  expect(screen.getByRole("link", { name: "Receipts waiting for approval" })).toHaveAttribute("href", "/receipts");
  expect(screen.getByRole("img", { name: /Paid 9,000.00, Unpaid 5,000.00/ })).toBeInTheDocument();
  // Round 10 retest: the invoiced total includes VAT and taxes, and was labelled "before tax".
  expect(screen.getByText("Invoiced this year, with VAT and taxes")).toBeInTheDocument();
});

test("one customer: picked from a list, with credit room left and recent invoices", async () => {
  mockApi({
    "GET /api/v1/snapshot/": { body: overview },
    "GET /api/v1/snapshot-customers/": { body: [{ id: 7, code: "C-007", name: "Sample Customer A" }] },
    "GET /api/v1/snapshot/customer/?customer=7": { body: customer },
  });
  renderAt("/snapshot?tab=customer", <SnapshotPage />, "/snapshot");
  fireEvent.click(await screen.findByRole("button", { name: "C-007 · Sample Customer A" }));
  expect(await screen.findByRole("heading", { name: /C-007 · Sample Customer A/ })).toBeInTheDocument();
  expect(screen.getByText("Room left: 1,000.00")).toBeInTheDocument();
  expect(screen.getByText("10 years as a customer")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "W1-0011" })).toHaveAttribute("href", "/tax-invoices/11");
  expect(screen.getByText("20 pcs")).toBeInTheDocument();
  // No division switch on one customer.
  expect(screen.queryByRole("group", { name: "Division" })).toBeNull();
});

test("people: headcount and who is on leave", async () => {
  mockApi({
    "GET /api/v1/snapshot/": { body: { ...overview, tabs: ["people"], company: false, divisions: [{ code: "WS", name: "Workshop" }] } },
    "GET /api/v1/snapshot/people/": { body: people },
  });
  renderAt("/snapshot", <SnapshotPage />, "/snapshot");
  expect(await screen.findByRole("link", { name: /People working/ })).toHaveTextContent("12");
  expect(screen.getByText(/E001/).closest("li")).toHaveTextContent("A. Person · Annual · until 26/12/2026");
  // One division only: no switch.
  expect(screen.queryByRole("group", { name: "Division" })).toBeNull();
});

test("someone with no tab is told so", async () => {
  mockApi({ "GET /api/v1/snapshot/": { body: { ...overview, tabs: [] } } });
  renderAt("/snapshot", <SnapshotPage />, "/snapshot");
  expect(await screen.findByText("There is nothing on the snapshot for your role.")).toBeInTheDocument();
});

test("axis figures are short", () => {
  expect(shortAmount(12_500_000)).toBe("12.5m");
  expect(shortAmount(840_000)).toBe("840k");
  expect(shortAmount(-2_000)).toBe("-2k");
  expect(shortAmount(0)).toBe("0");
});
