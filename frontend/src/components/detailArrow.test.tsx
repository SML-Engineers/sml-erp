import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import "../i18n";
import { mockApi, renderAt, sampleUser } from "../test-utils";
import DetailArrow, { WithArrow } from "./DetailArrow";

afterEach(() => vi.restoreAllMocks());

const accountant = {
  ...sampleUser,
  access: { areas: { sales: ["view" as const], accounting: ["view" as const] }, actions: [], divisions: "all" as const },
};

const customer = {
  kind: "customer",
  id: 7,
  code: "C0007",
  name: "Lanka Tiles PLC",
  is_active: true,
  phone: "011 2345678",
  email: "",
  address: "215 Nawala Road, Nugegoda",
  currency: "LKR",
  payment_terms_days: 30,
  credit_limit: "500000.00",
  vat_no: "",
  balance: { open: "54632.50", open_count: 1, overdue: "54632.50", overdue_count: 1, ledger: "54632.50" },
  open_orders: [
    { id: 3, number: "SO-WS-0003", date: "2026-12-01", status: "delivered", status_label: "Delivered", currency: "LKR", total: "136580.00", link: "/sales-orders/3" },
  ],
  page: "/customers/7/glance",
};

const invoices = {
  kind: "customer-balance",
  id: 7,
  code: "C0007",
  name: "Lanka Tiles PLC",
  total: "54632.50",
  rows: [
    {
      id: 11,
      number: "26NOV_W1_01",
      date: "2026-11-10",
      due_date: "2026-12-10",
      currency: "LKR",
      total: "54632.50",
      open: "54632.50",
      open_lkr: "54632.50",
      days_overdue: 15,
      link: "/tax-invoices/11",
    },
  ],
  page: "/receivables/7",
};

test("no arrow for someone who may not open the panel", () => {
  renderAt("/", <WithArrow kind="customer" id={7}>Lanka Tiles PLC</WithArrow>, "/", { me: { ...sampleUser } });
  expect(screen.getByText("Lanka Tiles PLC")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "More about Lanka Tiles PLC" })).not.toBeInTheDocument();
});

test("the arrow opens a panel over the page; its own arrow goes a step deeper and Back returns", async () => {
  mockApi({
    "GET /api/v1/details/customer/7/": { body: customer },
    "GET /api/v1/details/customer-balance/7/": { body: invoices },
  });
  renderAt(
    "/",
    <>
      <input aria-label="Typed on the page" defaultValue="kept" />
      <WithArrow kind="customer" id={7}>
        Lanka Tiles PLC
      </WithArrow>
    </>,
    "/",
    { me: accountant },
  );
  fireEvent.click(screen.getByRole("button", { name: "More about Lanka Tiles PLC" }));
  const panel = await screen.findByRole("dialog", { name: "Customer · C0007 Lanka Tiles PLC" });
  expect(panel).toHaveTextContent("LKR 54,632.50");
  expect(panel).toHaveTextContent("30 days");
  expect(screen.getByRole("link", { name: "SO-WS-0003" })).toHaveAttribute("href", "/sales-orders/3");
  expect(panel).toHaveTextContent("All delivered");

  fireEvent.click(screen.getByRole("button", { name: "Open invoices of Lanka Tiles PLC" }));
  await screen.findByRole("dialog", { name: "Open invoices · Lanka Tiles PLC" });
  expect(screen.getByRole("link", { name: "26NOV_W1_01" })).toHaveAttribute("href", "/tax-invoices/11");
  expect(screen.getByText("15 days overdue")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "← Back" }));
  await screen.findByRole("dialog", { name: "Customer · C0007 Lanka Tiles PLC" });

  fireEvent.keyDown(document, { key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  // What was typed on the page is still there.
  expect(screen.getByLabelText("Typed on the page")).toHaveValue("kept");
});

test("a refused panel says so", async () => {
  mockApi({ "GET /api/v1/details/customer/7/": { status: 403, body: { detail: "No." } } });
  renderAt("/", <DetailArrow kind="customer" id={7} label="Lanka Tiles PLC" />, "/", { me: accountant });
  fireEvent.click(screen.getByRole("button", { name: "More about Lanka Tiles PLC" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("You do not have access to these details.");
});

test("an item known only by its code is looked up by its code", async () => {
  const stores = { ...sampleUser, access: { areas: { stores: ["view" as const] }, actions: [], divisions: "all" as const } };
  mockApi({
    "GET /api/v1/details/item/code/PP-H%2FWHITE/": {
      body: {
        kind: "item",
        id: 4,
        code: "PP-H/WHITE",
        name: "PP homopolymer",
        is_active: true,
        description: "",
        category: "Raw material",
        unit: "kg",
        is_stock: true,
        stock: [{ store: "IM-MAIN", store_name: "Main store", kind: "main", division: "IM", quantity: "75", value: null }],
        stock_total: "75",
        sees_values: false,
        on_order: null,
        last_prices: null,
        page: "/stock?item=4",
      },
    },
  });
  renderAt("/", <WithArrow kind="item" code="PP-H/WHITE" label="PP homopolymer">PP-H/WHITE</WithArrow>, "/", { me: stores });
  fireEvent.click(screen.getByRole("button", { name: "More about item PP homopolymer" }));
  const panel = await screen.findByRole("dialog", { name: "Item · PP-H/WHITE PP homopolymer" });
  expect(panel).toHaveTextContent("75 kg");
  expect(panel).not.toHaveTextContent("Value (LKR)");
});

test("opening a document from the panel closes it", async () => {
  mockApi({ "GET /api/v1/details/customer/7/": { body: customer } });
  renderAt(
    "/",
    <>
      <WithArrow kind="customer" id={7}>
        Lanka Tiles PLC
      </WithArrow>
    </>,
    "/",
    { me: accountant },
  );
  fireEvent.click(screen.getByRole("button", { name: "More about Lanka Tiles PLC" }));
  fireEvent.click(await screen.findByRole("link", { name: "Open the customer at a glance" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
});
