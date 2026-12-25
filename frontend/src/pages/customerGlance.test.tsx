import { screen, within } from "@testing-library/react";

import type { CustomerGlance } from "../api/customerGlance";
import { mockApi, renderAt } from "../test-utils";
import CustomerGlancePage from "./CustomerGlancePage";

const glance: CustomerGlance = {
  today: "2026-12-25",
  customer: {
    id: 7,
    code: "C0007",
    name: "Lanka Tiles PLC",
    phone: "0112345678",
    email: "accounts@lankatiles.lk",
    currency: "LKR",
    terms_days: 30,
    credit_limit: "500000.00",
    active: true,
    main_contact: { name: "Nimali Fernando", phone: "0771234567", email: "" },
  },
  owed: {
    open_lkr: "54694.98",
    overdue_lkr: "54694.98",
    overdue_count: 1,
    oldest_days_overdue: 15,
    advances_lkr: "10000.00",
    owed_lkr: "44694.98",
    credit_limit: "500000.00",
    headroom_lkr: "455305.02",
    over_limit: false,
    days_to_pay: { average_days: "41.5", average_late: "11.5", paid_lkr: "120000.00" },
    buckets: [
      { key: "current", label: "Not yet due", amount_lkr: "0.00" },
      { key: "d30", label: "1-30 days", amount_lkr: "54694.98" },
      { key: "d60", label: "31-60 days", amount_lkr: "0.00" },
      { key: "d90", label: "61-90 days", amount_lkr: "0.00" },
      { key: "over90", label: "Over 90 days", amount_lkr: "0.00" },
    ],
    open_invoices: [
      { id: 3, number: "W1/2612/01", date: "2026-11-10", due_date: "2026-12-10", division: "WS", total_lkr: "54694.98", open_lkr: "54694.98", days_overdue: 15 },
    ],
  },
  open_orders: {
    count: 1,
    total_lkr: "115750.00",
    late_count: 1,
    rows: [
      { id: 4, number: "SO-WS-0004", date: "2026-11-01", customer_po: "PO 881", division: "WS", status: "Partly delivered", value_lkr: "115750.00", next_due: "2026-12-20", late: true },
    ],
    deliveries_due: [
      { order_id: 4, order: "SO-WS-0004", due_date: "2026-12-20", item: "Drive shaft, EN8", quantity: "30 pcs", status: "Overdue", overdue: true },
    ],
  },
  deliveries: {
    not_invoiced_lkr: "83542.46",
    not_invoiced_notes: 1,
    recent: [{ id: 9, number: "DN-WS-0009", date: "2026-12-01", order_id: 4, order: "SO-WS-0004", status: "Issued", invoiced: false }],
  },
  last_prices: [
    { product: "DS-114", description: "Drive shaft, EN8", unit: "pcs", unit_price: "2315.00", currency: "LKR", quantity: "20", date: "2026-11-10", invoice_id: 3, invoice: "W1/2612/01", times: 2 },
  ],
  quotations: [],
  recent_invoices: [{ id: 3, number: "W1/2612/01", date: "2026-11-10", due_date: "2026-12-10", total_lkr: "54694.98", open_lkr: "54694.98", overdue: true }],
  recent_receipts: null,
};

test("one customer's balance, orders, deliveries and last prices on one page", async () => {
  mockApi({ "GET /api/v1/customers/7/glance/": { body: glance } });
  renderAt("/customers/7/glance", <CustomerGlancePage />, "/customers/:id/glance");

  expect(await screen.findByRole("heading", { name: "C0007 Lanka Tiles PLC" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "0112345678" })).toHaveAttribute("href", "tel:0112345678");
  // The tiles: owed after advances, overdue, credit still free, open orders, not invoiced.
  const owed = screen.getByRole("link", { name: /Owed to us/ });
  expect(owed).toHaveTextContent("LKR 44,694.98");
  expect(owed).toHaveAttribute("href", "/receivables/7");
  expect(screen.getByRole("link", { name: /Overdue/ })).toHaveTextContent("1 invoice, 15 days late");
  expect(screen.getByRole("link", { name: /Credit still free/ })).toHaveTextContent("LKR 455,305.02");
  expect(screen.getByRole("link", { name: /Open orders/ })).toHaveTextContent("1 delivery late");
  expect(screen.getByRole("link", { name: /Days to pay/ })).toHaveTextContent("41.5 days11.5 days past the due date");
  expect(screen.getByRole("link", { name: /Delivered, not yet invoiced/ })).toHaveTextContent("LKR 83,542.46");

  const prices = screen.getByRole("table", { name: "Last price charged for each product" });
  expect(within(prices).getByText("LKR 2,315.00")).toBeInTheDocument();
  expect(within(prices).getByRole("link", { name: "W1/2612/01" })).toHaveAttribute("href", "/tax-invoices/3");
  expect(screen.getByText("No quotations waiting.")).toBeInTheDocument();
  // Receipts the person may not see are left out, not shown as empty.
  expect(screen.queryByText("Recent receipts")).not.toBeInTheDocument();
});

test("a person without the receivables rights sees no money tiles", async () => {
  mockApi({ "GET /api/v1/customers/7/glance/": { body: { ...glance, owed: null, recent_invoices: null, last_prices: null } } });
  renderAt("/customers/7/glance", <CustomerGlancePage />, "/customers/:id/glance");
  expect(await screen.findByRole("link", { name: /Open orders/ })).toBeInTheDocument();
  expect(screen.queryByText("Owed to us")).not.toBeInTheDocument();
  expect(screen.queryByText("Unpaid invoices")).not.toBeInTheDocument();
});
