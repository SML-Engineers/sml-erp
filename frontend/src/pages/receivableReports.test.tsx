import { screen, within } from "@testing-library/react";

import { mockApi, renderAt } from "../test-utils";
import ReceivableReportsPage from "./ReceivableReportsPage";

const row = {
  invoice_id: 7,
  number: "26NOV_W1_01",
  invoice_date: "2026-11-10",
  due_date: "2026-12-10",
  customer_id: 3,
  customer: "Lanka Tiles PLC",
  phone: "011 222 3344",
  email: "ap@lankatiles.lk",
  division: "WS",
  currency: "LKR",
  total: "55000.00",
  open: "45000.00",
  open_lkr: "45000.00",
  days_overdue: 15,
  bucket: "d30",
  band: "1-30 days",
};

test("open invoices by age, with a chart of the age bands and the invoice linked", async () => {
  mockApi({ "GET /api/v1/receivables/open-invoices/?as_at=2026-12-25": { body: { rows: [row], as_at: "2026-12-25", total_lkr: "45000.00" } } });
  renderAt("/receivable-reports?as_at=2026-12-25", <ReceivableReportsPage />, "/receivable-reports");
  const table = await screen.findByRole("table", { name: "Open invoices by age" });
  expect(within(table).getByRole("link", { name: "26NOV_W1_01" })).toHaveAttribute("href", "/tax-invoices/7");
  expect(within(table).getByText("45,000.00", { selector: "td:last-child" })).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Amount in each age band" })).toBeInTheDocument();
});

test("collections ask for overdue invoices only and show how to reach the customer", async () => {
  mockApi({ "GET /api/v1/receivables/open-invoices/?as_at=2026-12-25&overdue=1": { body: { rows: [row], as_at: "2026-12-25", total_lkr: "45000.00" } } });
  renderAt("/receivable-reports?tab=collect&as_at=2026-12-25", <ReceivableReportsPage />, "/receivable-reports");
  const table = await screen.findByRole("table", { name: "Collections" });
  expect(within(table).getByText("011 222 3344")).toBeInTheDocument();
  expect(screen.getByText("Total: LKR 45,000.00")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Excel" }).getAttribute("href")).toContain("overdue=1&export=xlsx");
});

test("invoices with what was received against each", async () => {
  mockApi({
    "GET /api/v1/receivables/invoices-and-payments/?from=2026-12-01&to=2026-12-25": {
      body: {
        rows: [{ ...row, paid: "10000.00", taken: [{ kind: "receipt", what: "Receipt", number: "RC-1", date: "2026-12-20", amount: "10000.00" }] }],
      },
    },
  });
  renderAt("/receivable-reports?tab=paid&to=2026-12-25", <ReceivableReportsPage />, "/receivable-reports");
  const table = await screen.findByRole("table", { name: "Invoices and payments" });
  expect(within(table).getByText("2026-12-20 · Receipt RC-1 · 10,000.00")).toBeInTheDocument();
});

test("an empty report says so", async () => {
  mockApi({ "GET /api/v1/receivables/price-list/": { body: { rows: [] } } });
  renderAt("/receivable-reports?tab=prices", <ReceivableReportsPage />, "/receivable-reports");
  expect(await screen.findByText("Nothing found for these dates.")).toBeInTheDocument();
});
