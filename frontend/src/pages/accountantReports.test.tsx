import { fireEvent, screen, waitFor, within } from "@testing-library/react";

import type { ExchangeGains, PackPage, PnlColumns } from "../api/accountantReports";
import { mockApi, renderAt } from "../test-utils";
import AccountantReportsPage from "./AccountantReportsPage";
import ReportPacksPage from "./ReportPacksPage";

const divisions = { "GET /api/v1/divisions/": { body: [{ id: 1, code: "WS", name: "Workshop" }] } };
const range = "from=2026-10-01&to=2026-11-30";

const cols: PnlColumns = {
  from: "2026-10-01",
  to: "2026-11-30",
  how: "month",
  columns: [
    { key: "c0", label: "Oct 2026", from: "2026-10-01", to: "2026-10-31" },
    { key: "c1", label: "Nov 2026", from: "2026-11-01", to: "2026-11-30" },
    { key: "total", label: "Total", from: "2026-10-01", to: "2026-11-30" },
  ],
  rows: [
    { kind: "account", label: "4010 Sales", type: "Income", c0: "500.00", c1: "1000.00", total: "1500.00", c0_pct: "100.0", c1_pct: "100.0", total_pct: "100.0" },
    { kind: "subtotal", label: "Total income", type: "Income", c0: "500.00", c1: "1000.00", total: "1500.00", c0_pct: "100.0", c1_pct: "100.0", total_pct: "100.0" },
    { kind: "total", label: "Profit (loss)", type: "", c0: "-200.00", c1: "300.00", total: "100.00", c0_pct: "-40.0", c1_pct: "30.0", total_pct: "6.7" },
  ],
};

test("profit and loss by month with % of income and a chart of the profit", async () => {
  const calls = mockApi({
    ...divisions,
    [`GET /api/v1/reports/profit-and-loss/columns/?${range}&columns=month`]: { body: cols },
    [`GET /api/v1/reports/profit-and-loss/columns/?${range}&columns=month&percent=1`]: { body: cols },
  });
  renderAt(`/reports/accountant?${range}`, <AccountantReportsPage />, "/reports/accountant");
  const table = await screen.findByRole("table", { name: "Profit and loss in columns" });
  expect(within(table).getByRole("columnheader", { name: "Nov 2026" })).toBeInTheDocument();
  expect(within(table).getByText("Profit (loss)")).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Profit (loss) in each column" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("checkbox", { name: "Show % of income" }));
  await waitFor(() => expect(within(screen.getByRole("table", { name: "Profit and loss in columns" })).getByText("30.0%")).toBeInTheDocument());
  expect(calls).toHaveBeenCalledWith(`/api/v1/reports/profit-and-loss/columns/?${range}&columns=month&percent=1`, expect.anything());
  expect(screen.getByRole("link", { name: "PDF" }).getAttribute("href")).toContain("columns=month&percent=1&export=pdf");
});

test("entries posted into closed months link to their journal entry", async () => {
  mockApi({
    ...divisions,
    [`GET /api/v1/reports/closed-month-exceptions/?${range}`]: {
      body: {
        from: "2026-10-01",
        to: "2026-11-30",
        rows: [
          {
            entry: { id: 9, number: "JV26100009" },
            entry_date: "2026-10-30",
            narration: "Late supplier invoice",
            source_type: "supplier_invoice",
            posted_by: "Accountant",
            posted_at: "2026-11-05T10:15:00+05:30",
            first_closed: "2026-11-02T09:00:00+05:30",
            amount: "250.00",
          },
        ],
      },
    },
  });
  renderAt(`/reports/accountant?tab=closed&${range}`, <AccountantReportsPage />, "/reports/accountant");
  const table = await screen.findByRole("table", { name: "Entries in closed months" });
  expect(within(table).getByRole("link", { name: "JV26100009" })).toHaveAttribute("href", "/journal?entry=9&q=JV26100009");
  expect(within(table).getByText("2026-11-02 09:00")).toBeInTheDocument();
});

test("nothing found is said plainly", async () => {
  mockApi({ ...divisions, [`GET /api/v1/reports/vat-exceptions/?${range}`]: { body: { from: "2026-10-01", to: "2026-11-30", rows: [] } } });
  renderAt(`/reports/accountant?tab=vat&${range}`, <AccountantReportsPage />, "/reports/accountant");
  expect(await screen.findByText("Nothing found for these dates.")).toBeInTheDocument();
});

test("exchange gains are split into realised and unrealised", async () => {
  const fx: ExchangeGains = {
    from: "2026-10-01",
    to: "2026-11-30",
    sections: [
      { key: "realised", title: "Realised", rows: [{ date: "2026-11-10", entry: { id: 3, number: "JV3" }, narration: "Paid USD bill", party: "Acme", division: "WS", amount: "1000.00" }], total: "1000.00" },
      { key: "unrealised", title: "Unrealised", rows: [], total: "500.00" },
    ],
    total: "1500.00",
  };
  mockApi({ ...divisions, [`GET /api/v1/reports/exchange-gains/?${range}`]: { body: fx } });
  renderAt(`/reports/accountant?tab=fx&${range}`, <AccountantReportsPage />, "/reports/accountant");
  const table = await screen.findByRole("table", { name: "Exchange gains and losses" });
  expect(within(table).getByText("Total realised")).toBeInTheDocument();
  const foot = within(table).getAllByRole("row").at(-1)!;
  expect(within(foot).getByText("1,500.00")).toBeInTheDocument();
});

const packPage: PackPage = {
  packs: [],
  reports: [
    { key: "trial_balance", label: "Trial balance", options: { compare: ["", "month", "year"] } },
    { key: "profit_and_loss", label: "Profit and loss", options: {} },
  ],
  periods: [
    { key: "last_month", label: "Last month" },
    { key: "this_month", label: "This month" },
  ],
  people: [{ id: 5, name: "Director" }],
};

test("a report pack is made with its reports, period, note and people", async () => {
  let sent: unknown = null;
  mockApi({
    "GET /api/v1/report-packs/": { body: packPage },
    "POST /api/v1/report-packs/": (body) => {
      sent = body;
      return { status: 201, body: { id: 1 } };
    },
  });
  renderAt("/report-packs", <ReportPacksPage />);
  fireEvent.click(await screen.findByRole("button", { name: "New report pack" }));
  const save = screen.getByRole("button", { name: "Save report pack" });
  expect(save).toBeDisabled();
  fireEvent.change(screen.getByRole("textbox", { name: "Name" }), { target: { value: "Month end" } });
  fireEvent.click(screen.getByRole("checkbox", { name: "Trial balance" }));
  fireEvent.change(screen.getByRole("combobox", { name: "Trial balance: Compare with" }), { target: { value: "year" } });
  fireEvent.click(screen.getByRole("checkbox", { name: "Profit and loss" }));
  fireEvent.change(screen.getByRole("textbox", { name: "Note to put at the top of the email" }), { target: { value: "Quiet month" } });
  fireEvent.click(screen.getByRole("checkbox", { name: "Director" }));
  fireEvent.click(save);
  await waitFor(() => expect(sent).not.toBeNull());
  expect(sent).toMatchObject({
    name: "Month end",
    items: [
      { report: "trial_balance", options: { compare: "year" } },
      { report: "profit_and_loss", options: {} },
    ],
    period: "last_month",
    format: "pdf",
    note: "Quiet month",
    frequency: "monthly",
    day_of_month: 1,
    weekday: null,
    recipients: [5],
  });
});

test("fixed asset balances end with class and overall totals", async () => {
  const money = { cost_start: "0.00", additions: "1200000.00", disposals: "0.00", cost_end: "1200000.00", dep_start: "0.00", charge: "12000.00", dep_disposed: "0.00", dep_end: "12000.00", book_end: "1188000.00" };
  mockApi({
    ...divisions,
    [`GET /api/v1/fixed-assets/balances/?${range}`]: {
      body: { rows: [{ code: "FA0001", name: "CNC lathe", class: "Plant", division: "WS", ...money }], classes: [{ class: "Plant", ...money }], totals: money },
    },
  });
  renderAt(`/reports/accountant?tab=fa&${range}`, <AccountantReportsPage />, "/reports/accountant");
  const table = await screen.findByRole("table", { name: "Fixed asset balances" });
  expect(within(table).getByText("CNC lathe")).toBeInTheDocument();
  expect(within(table).getByText("Total Plant")).toBeInTheDocument();
  expect(within(table).getAllByText("1,188,000.00")).toHaveLength(3);
});
