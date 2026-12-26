import { fireEvent, screen, waitFor, within } from "@testing-library/react";

import type { CurrentUser } from "../api/auth";
import type { SalesOrderDetail } from "../api/salesOrders";
import { mockApi, renderAt, sampleUser } from "../test-utils";
import SalesOrderPage from "./SalesOrderPage";
import SalesOrdersPage from "./SalesOrdersPage";

const executive: CurrentUser = { ...sampleUser, access: { areas: { sales: ["enter", "view"] }, actions: [], divisions: "all" } };

const draft: SalesOrderDetail = {
  id: 50,
  number: "SO26103101",
  order_date: "2026-10-31",
  status: "draft",
  source: "quotation",
  division: "IM",
  customer: { id: 4, code: "C0004", name: "Unilever Sri Lanka" },
  customer_po: "",
  currency: "LKR",
  total_amount: "23500.00",
  total_lkr: "23500.00",
  next_delivery: null,
  created_by: "Sales",
  quotation: { id: 12, label: "QL26103101 Rev 0" },
  proforma: null,
  contact: null,
  po_date: null,
  exchange_rate: "1.000000",
  payment_terms: "30 days",
  incoterm: "EXW",
  delivery_address: "Grandpass, Colombo 14",
  notes: "",
  discount_pct: "0.00",
  discount_total: "0.00",
  subtotal: "23500.00",
  tax_total: "0.00",
  lines_total: "23500.00",
  taxes: [],
  before_vat: "23500.00",
  cancel_reason: "",
  confirmed_at: null,
  lines: [
    {
      line_no: 1,
      quotation_line: 31,
      description: "Cap, PP, white",
      drawing_no: "",
      quantity: "10000.000",
      unit: "pcs",
      unit_price: "2.35",
      tax_code: null,
      is_tooling: false,
      amount: "23500.00",
      discount: "0.00",
      tax_amount: "0.00",
      total: "23500.00",
      schedule: [{ due_date: "2026-10-31", quantity: "10000.000" }],
    },
  ],
  quotation_lines: [{ id: 31, line_no: 1, description: "Cap, PP, white", quantity: "10000.000" }],
  can_edit: true,
  can_approve: false,
  can_complete: false,
  can_cancel: true,
  approval: null,
  advances: [],
  proformas: [],
  can_make_proforma: false,
};

test("the creator splits a line into call-offs, adds the PO and confirms", async () => {
  const opened: SalesOrderDetail = { ...draft, status: "open", customer_po: "UL/PO/7781", can_edit: false, can_complete: true };
  const calls = mockApi({
    "GET /api/v1/sales-orders/50/": { body: draft },
    "PUT /api/v1/sales-orders/50/": (sent) => ({
      body: {
        ...draft,
        customer_po: "UL/PO/7781",
        lines: [{ ...draft.lines[0], schedule: (sent as { lines: { schedule: [] }[] }).lines[0].schedule }],
      },
    }),
    "POST /api/v1/sales-orders/50/confirm/": { body: opened },
  });
  renderAt("/sales-orders/50", <SalesOrderPage />, "/sales-orders/:id");
  const form = await screen.findByRole("form", { name: "Sales order details" });
  expect(screen.getByText(/records no sale/)).toBeInTheDocument();
  fireEvent.change(within(form).getByLabelText("Customer's PO no."), { target: { value: "UL/PO/7781" } });
  fireEvent.change(within(form).getByLabelText("Delivery 1 date, line 1"), { target: { value: "2026-11-07" } });
  fireEvent.change(within(form).getByLabelText("Delivery 1 quantity, line 1"), { target: { value: "4000" } });
  fireEvent.click(within(form).getByRole("button", { name: "Add a delivery" }));
  fireEvent.change(within(form).getByLabelText("Delivery 2 date, line 1"), { target: { value: "2026-11-21" } });
  fireEvent.change(within(form).getByLabelText("Delivery 2 quantity, line 1"), { target: { value: "6000" } });
  fireEvent.click(within(form).getByRole("button", { name: "Save draft" }));
  await waitFor(() => expect(calls).toHaveBeenCalledWith("/api/v1/sales-orders/50/", expect.objectContaining({ method: "PUT" })));
  const [, init] = calls.mock.calls.find(([url, i]) => url === "/api/v1/sales-orders/50/" && i?.method === "PUT")!;
  expect(JSON.parse(String(init!.body))).toMatchObject({
    customer_po: "UL/PO/7781",
    lines: [
      {
        quotation_line: 31,
        quantity: "10000.000",
        schedule: [
          { due_date: "2026-11-07", quantity: "4000" },
          { due_date: "2026-11-21", quantity: "6000" },
        ],
      },
    ],
  });
  expect(JSON.parse(String(init!.body)).lines[0]).not.toHaveProperty("unit_price");

  fireEvent.click(await screen.findByRole("button", { name: "Confirm the order" }));
  expect(await screen.findByRole("button", { name: "Mark completed" })).toBeInTheDocument();
  expect(screen.queryByRole("form", { name: "Sales order details" })).not.toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Sales order" })).toHaveTextContent("UL/PO/7781");
});

test("the Director approves a repeat order typed in", async () => {
  const waiting: SalesOrderDetail = {
    ...draft,
    source: "direct",
    quotation: null,
    quotation_lines: [],
    status: "awaiting_approval",
    can_edit: false,
    can_cancel: false,
    can_approve: true,
    customer_po: "UL/PO/8001",
    approval: {
      status: "pending",
      history: [{ action: "submit", action_label: "Submitted", by: "Sales", at: "2026-10-31T09:00:00", reason: "" }],
    },
  };
  const calls = mockApi({
    "GET /api/v1/sales-orders/50/": { body: waiting },
    "POST /api/v1/sales-orders/50/approve/": { body: { ...waiting, status: "open", can_approve: false } },
  });
  renderAt("/sales-orders/50", <SalesOrderPage />, "/sales-orders/:id");
  expect(await screen.findByText(/the Director approves its prices/)).toBeInTheDocument();
  // Owner, 16 Nov 2026: the approver sees that no quotation is linked.
  expect(screen.getByRole("note")).toHaveTextContent("Not linked to a quotation.");
  fireEvent.change(screen.getByLabelText("Comment or reason"), { target: { value: "Same as last time" } });
  fireEvent.click(screen.getByRole("button", { name: "Approve the order" }));
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith(
      "/api/v1/sales-orders/50/approve/",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ comment: "Same as last time" }) }),
    ),
  );
  expect(await screen.findByText(/^Open, to deliver ·/)).toBeInTheDocument();
});

test("the list links to each order; a repeat order is typed in from it", async () => {
  const calls = mockApi({
    "GET /api/v1/sales-orders/": { body: [{ ...draft, status: "open", customer_po: "UL/PO/7781", next_delivery: "2026-11-07" }] },
    "GET /api/v1/customers/": { body: [{ id: 4, code: "C0004", name: "Unilever Sri Lanka" }] },
    "GET /api/v1/divisions/": {
      body: [
        { id: 1, code: "HO", name: "Head Office", division_type: "shared" },
        { id: 2, code: "IM", name: "Moulding", division_type: "production" },
      ],
    },
    "POST /api/v1/sales-orders/": { status: 201, body: { ...draft, id: 51, source: "direct" } },
  });
  renderAt("/sales-orders", <SalesOrdersPage me={executive} />);
  const table = await screen.findByRole("table", { name: "Sales orders" });
  expect(within(table).getByRole("link", { name: "SO26103101" })).toHaveAttribute("href", "/sales-orders/50");
  expect(within(table).getByText("2026-11-07")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "New repeat order" }));
  const form = screen.getByRole("form", { name: "New repeat order" });
  fireEvent.change(within(form).getByRole("combobox", { name: "Customer" }), { target: { value: "unilever" } });
  fireEvent.mouseDown(await within(form).findByRole("option", { name: "C0004 Unilever Sri Lanka" }));
  const division = within(form).getByLabelText("Division");
  await waitFor(() => expect(within(division).getAllByRole("option")).toHaveLength(2)); // no Head Office
  fireEvent.change(division, { target: { value: "IM" } });
  fireEvent.change(within(form).getByLabelText("Description"), { target: { value: "Cap, PP, white" } });
  fireEvent.change(within(form).getByLabelText("Quantity"), { target: { value: "20000" } });
  fireEvent.change(within(form).getByLabelText("Unit price"), { target: { value: "2.30" } });
  fireEvent.change(within(form).getByLabelText("Delivery date"), { target: { value: "2026-11-10" } });
  fireEvent.click(within(form).getByRole("button", { name: "Make the draft order" }));
  await waitFor(() => expect(calls).toHaveBeenCalledWith("/api/v1/sales-orders/", expect.objectContaining({ method: "POST" })));
  const [, init] = calls.mock.calls.find(([url, i]) => url === "/api/v1/sales-orders/" && i?.method === "POST")!;
  expect(JSON.parse(String(init!.body))).toMatchObject({
    customer: 4,
    division: "IM",
    lines: [
      { description: "Cap, PP, white", quantity: "20000", unit_price: "2.30", schedule: [{ due_date: "2026-11-10", quantity: "20000" }] },
    ],
  });
});

// Owner, 16 Nov 2026: "mention who cancelled the sales order".
test("a cancelled order says who cancelled it and when", async () => {
  const cancelled = {
    ...draft,
    status: "cancelled",
    can_edit: false,
    can_cancel: false,
    cancel_reason: "wrong quantity",
    cancelled_by: "Dilini Wijesekara",
    cancelled_at: "2026-11-16T09:20:00Z",
  };
  mockApi({
    "GET /api/v1/sales-orders/": { body: [cancelled] },
    "GET /api/v1/sales-orders/50/": { body: cancelled },
  });
  renderAt("/sales-orders", <SalesOrdersPage me={executive} />);
  const table = await screen.findByRole("table", { name: "Sales orders" });
  expect(within(table).getByText("Cancelled by Dilini")).toBeInTheDocument();

  renderAt("/sales-orders/50", <SalesOrderPage />, "/sales-orders/:id");
  expect(await screen.findByText("Cancelled by Dilini Wijesekara on 2026-11-16 14:50: wrong quantity")).toBeInTheDocument();
});

test("an order cancelled before who was kept still gives the reason", async () => {
  const old = { ...draft, status: "cancelled", can_edit: false, can_cancel: false, cancel_reason: "wrong quantity", cancelled_by: null };
  mockApi({ "GET /api/v1/sales-orders/50/": { body: old } });
  renderAt("/sales-orders/50", <SalesOrderPage />, "/sales-orders/:id");
  expect(await screen.findByText("Cancelled: wrong quantity")).toBeInTheDocument();
});

// Owner, 16 Nov 2026: a repeat order can be linked to an earlier quotation, and the
// approver sees when that quotation had expired.
test("the Director sees an expired quotation linked to a repeat order", async () => {
  const waiting: SalesOrderDetail = {
    ...draft,
    source: "direct",
    quotation: { id: 12, label: "QL26080401 Rev 0", valid_until: "2026-09-03", expired: true },
    quotation_lines: [],
    status: "awaiting_approval",
    can_edit: false,
    can_cancel: false,
    can_approve: true,
  };
  mockApi({ "GET /api/v1/sales-orders/50/": { body: waiting } });
  renderAt("/sales-orders/50", <SalesOrderPage />, "/sales-orders/:id");
  const note = await screen.findByRole("note");
  expect(note).toHaveTextContent("Repeats quotation QL26080401 Rev 0 · Expired quotation linked (valid until 2026-09-03)");
  expect(note).toHaveClass("notice-warn");
  expect(within(note).getByRole("link", { name: "QL26080401 Rev 0" })).toHaveAttribute("href", "/quotations/12");
});

test("the creator links a repeat order to one of the customer's quotations", async () => {
  const typed: SalesOrderDetail = { ...draft, source: "direct", quotation: null, quotation_lines: [] };
  const calls = mockApi({
    "GET /api/v1/sales-orders/50/": { body: typed },
    "GET /api/v1/taxes/": { body: { components: [], codes: [] } },
    "GET /api/v1/quotations/?customer=4&status=sent%2Caccepted%2Clost%2Cexpired": {
      body: [
        {
          id: 12,
          number: "QL26080401",
          revision: 0,
          status: "expired",
          quote_date: "2026-08-04",
          valid_until: "2026-09-03",
          division: "IM",
          customer: draft.customer,
          enquiry_ref: "",
          currency: "LKR",
          total_amount: "23500.00",
          total_lkr: "23500.00",
          created_by: "Sales",
        },
      ],
    },
    "PUT /api/v1/sales-orders/50/": { body: typed },
  });
  renderAt("/sales-orders/50", <SalesOrderPage />, "/sales-orders/:id");
  const form = await screen.findByRole("form", { name: "Sales order details" });
  const choose = within(form).getByLabelText("Quotation it repeats");
  await within(choose).findByRole("option", { name: /QL26080401 Rev 0/ });
  fireEvent.change(choose, { target: { value: "12" } });
  fireEvent.click(within(form).getByRole("button", { name: "Save draft" }));
  await waitFor(() => expect(calls).toHaveBeenCalledWith("/api/v1/sales-orders/50/", expect.objectContaining({ method: "PUT" })));
  const [, init] = calls.mock.calls.find(([url, i]) => url === "/api/v1/sales-orders/50/" && i?.method === "PUT")!;
  expect(JSON.parse(String(init!.body))).toMatchObject({ linked_quotation: 12 });
});

// Owner, 16 Nov 2026: statuses that say who has it ("Waiting for Ruwan (Director)").
test("the list says whose draft it is and who it waits for", async () => {
  const row = (id: number, extra: Partial<SalesOrderDetail>) => ({
    ...draft,
    id,
    number: `SO2611180${id}`,
    created_by: "Dilini Wijesekara",
    ...extra,
  });
  mockApi({
    "GET /api/v1/sales-orders/": {
      body: [
        row(1, { status: "draft", people: null }),
        row(2, {
          status: "awaiting_approval",
          people: { waiting: { person: "Ruwan Jayasinghe", role: "Director" }, last: { action: "submit", by: "Dilini Wijesekara" } },
        }),
        row(3, { status: "draft", people: { waiting: null, last: { action: "return", by: "Ruwan Jayasinghe" } } }),
        row(4, { status: "open", people: { waiting: null, last: { action: "approve", by: "Ruwan Jayasinghe" } } }),
        row(5, { status: "delivered", people: null }),
      ],
    },
  });
  renderAt("/sales-orders", <SalesOrdersPage me={executive} />);
  const table = await screen.findByRole("table");
  for (const text of ["Draft of Dilini", "Waiting for Ruwan (Director)", "Returned by Ruwan", "Open, to deliver", "All delivered"])
    expect(within(table).getByText(text)).toBeInTheDocument();
});

test("asks before approving a sales order; No sends nothing (testing T49)", async () => {
  const waiting: SalesOrderDetail = { ...draft, status: "awaiting_approval", can_edit: false, can_cancel: false, can_approve: true };
  const calls = mockApi({ "GET /api/v1/sales-orders/50/": { body: waiting } });
  renderAt("/sales-orders/50", <SalesOrderPage />, "/sales-orders/:id", { ask: true });
  fireEvent.click(await screen.findByRole("button", { name: "Approve the order" }));
  const dialog = await screen.findByRole("alertdialog", { name: "Approve sales order SO26103101: LKR 23,500.00 from Unilever Sri Lanka?" });
  fireEvent.click(within(dialog).getByRole("button", { name: "No, go back" }));
  expect(calls).not.toHaveBeenCalledWith("/api/v1/sales-orders/50/approve/", expect.anything());
});

// Owner's retest, 14 Dec 2026: a late next delivery in red and "Due today", as on Open orders
// and deliveries (testing T20).
test("the list shows a late delivery in red and one due today", async () => {
  const row = (id: number, extra: Partial<SalesOrderDetail>) => ({ ...draft, id, number: `SO2612140${id}`, status: "open" as const, ...extra });
  mockApi({
    "GET /api/v1/sales-orders/": {
      body: [
        row(1, { next_delivery: "2026-12-11", next_delivery_overdue: true, next_delivery_today: false }),
        row(2, { next_delivery: "2026-12-14", next_delivery_overdue: false, next_delivery_today: true }),
        row(3, { next_delivery: "2026-12-24", next_delivery_overdue: false, next_delivery_today: false }),
      ],
    },
  });
  renderAt("/sales-orders", <SalesOrdersPage me={executive} />);
  const table = await screen.findByRole("table", { name: "Sales orders" });
  expect(within(table).getByText("2026-12-11 · Overdue")).toHaveClass("form-error");
  expect(within(table).getByText("2026-12-14 · Due today")).not.toHaveClass("form-error");
  expect(within(table).getByText("2026-12-24")).toBeInTheDocument();
  expect(within(table).queryByText(/2026-12-24 ·/)).not.toBeInTheDocument();
});

// Retest round 3 (owner): each line shows the production orders and jobs making it.
test("each line shows what is making it and how many are made", async () => {
  const open = {
    ...draft,
    status: "confirmed",
    can_edit: false,
    lines: [
      {
        ...draft.lines[0],
        production: [{ kind: "order" as const, id: 4, number: "MO26120004", status: "released", status_label: "Released", quantity: "10000", made: "9580" }],
      },
    ],
  };
  mockApi({ "GET /api/v1/sales-orders/50/": { body: open } });
  renderAt("/sales-orders/50", <SalesOrderPage />, "/sales-orders/:id");
  const lines = await screen.findByRole("table", { name: "Lines and delivery dates" });
  expect(within(lines).getByRole("link", { name: "MO26120004" })).toHaveAttribute("href", "/production-orders?order=4");
  expect(within(lines).getByText(/Released, 9,580 of 10,000 made/)).toBeInTheDocument();
});

test("a proforma for the whole order is made from a part-delivered order, asking before a second", async () => {
  const delivered = { ...draft, status: "partly_delivered" as const, can_edit: false, can_make_proforma: true, proformas: [{ id: 41, number: "PI261226-01", status: "issued" as const }] };
  const calls = mockApi({
    "GET /api/v1/sales-orders/50/": { body: delivered },
    "POST /api/v1/proformas/": { status: 201, body: { id: 42 } },
  });
  renderAt("/sales-orders/50", <SalesOrderPage />, "/sales-orders/:id");
  const panel = await screen.findByRole("region", { name: "Proforma invoices" });
  expect(within(panel).getByRole("link", { name: "PI261226-01" })).toHaveAttribute("href", "/proformas/41");
  expect(within(panel).getByText(/It is not a tax invoice/)).toBeInTheDocument();
  fireEvent.click(within(panel).getByRole("button", { name: "Make a proforma for the whole order" }));
  const ask = screen.getByRole("alertdialog");
  expect(ask).toHaveTextContent("PI261226-01 already exists for this sales order. Make another proforma?");
  fireEvent.click(within(ask).getByRole("button", { name: "Yes, make another proforma" }));
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("/api/v1/proformas/", expect.objectContaining({ method: "POST", body: JSON.stringify({ sales_order: 50, again: true }) })),
  );
});
