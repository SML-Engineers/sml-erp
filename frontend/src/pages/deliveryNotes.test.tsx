import { fireEvent, screen, waitFor, within } from "@testing-library/react";

import type { DNDetail, OrderForDelivery } from "../api/deliveryNotes";
import { mockApi, renderAt } from "../test-utils";
import DeliveryNotePage from "./DeliveryNotePage";
import DeliveryNotesPage from "./DeliveryNotesPage";

const caps = {
  id: 11,
  line_no: 1,
  description: "Cap, PP, white",
  drawing_no: "",
  unit: "pcs",
  ordered: "10000.000",
  delivered_before: "6000.000",
  to_deliver: "4000.000",
  quantity: null,
  item: "CAP-PP-W",
  cost: "0.00",
  schedule: [
    { due_date: "2026-11-03", quantity: "6000.000" },
    { due_date: "2026-12-03", quantity: "4000.000" },
  ],
};
const moulds = {
  ...caps,
  id: 12,
  line_no: 2,
  description: "Cap mould",
  ordered: "2.000",
  delivered_before: "0.000",
  to_deliver: "2.000",
  item: "",
  schedule: [],
};

const order: OrderForDelivery = {
  id: 3,
  number: "SO26110301",
  customer: "Unilever Sri Lanka",
  customer_po: "UL/PO/7781",
  delivery_address: "Grandpass, Colombo 14",
  lines: [caps, moulds],
};

const draft: DNDetail = {
  id: 8,
  number: "DN26110301",
  delivery_date: "2026-11-03",
  status: "draft",
  status_label: "Draft",
  order: { id: 3, number: "SO26110301", customer_po: "UL/PO/7781" },
  division: "IM",
  customer: { id: 1, name: "Unilever Sri Lanka" },
  vehicle_no: "LH-4521",
  created_by: "Sunil",
  driver: "",
  delivery_address: "Grandpass, Colombo 14",
  notes: "",
  issued_by: null,
  issued_at: null,
  received_by: "",
  received_on: null,
  signed_copy: null,
  cancel_reason: "",
  lines: [{ ...caps, quantity: "4000.000" }, moulds],
  can_edit: true,
  can_issue: true,
  can_receive: false,
  can_cancel: false,
};

test("the stores make a delivery note from the order's remaining quantities", async () => {
  const calls = mockApi({
    "GET /api/v1/delivery-notes/orders/?order=3": { body: order },
    "POST /api/v1/delivery-notes/": { status: 201, body: draft },
    "GET /api/v1/delivery-notes/8/": { body: draft },
  });
  renderAt("/delivery-notes/new?order=3", <DeliveryNotePage />, "/delivery-notes/:id");
  const form = await screen.findByRole("form", { name: "Delivery note details" });
  const table = within(form).getByRole("table", { name: "What is delivered" });
  expect(within(table).getByText("4,000")).toBeInTheDocument(); // still to deliver
  fireEvent.change(within(form).getByLabelText("Vehicle no."), { target: { value: "LH-4521" } });
  fireEvent.change(within(form).getByLabelText("Delivered now, line 1"), { target: { value: "4000" } });
  expect(within(form).getByLabelText("Part from stock, line 1")).toHaveValue("CAP-PP-W"); // from the production order
  fireEvent.change(within(form).getByLabelText("Part from stock, line 2"), { target: { value: "mld-cap" } });
  fireEvent.click(within(form).getByRole("button", { name: "Make the draft delivery note" }));
  await waitFor(() => expect(calls).toHaveBeenCalledWith("/api/v1/delivery-notes/", expect.objectContaining({ method: "POST" })));
  const [, init] = calls.mock.calls.find(([url, i]) => url === "/api/v1/delivery-notes/" && i?.method === "POST")!;
  expect(JSON.parse(String(init!.body))).toMatchObject({
    order: 3,
    vehicle_no: "LH-4521",
    delivery_address: "Grandpass, Colombo 14",
    lines: [
      { order_line: 11, quantity: "4000", item: "CAP-PP-W" },
      { order_line: 12, quantity: "", item: "mld-cap" },
    ],
  });
});

test("an issued note is printed, then the signed copy is recorded", async () => {
  const issued: DNDetail = {
    ...draft,
    status: "issued",
    status_label: "Issued",
    issued_by: "Sunil",
    lines: [{ ...caps, quantity: "4000.000", cost: "778.57" }, moulds],
    can_edit: false,
    can_receive: true,
    can_cancel: true,
  };
  const signed: DNDetail = {
    ...issued,
    status: "received",
    received_by: "N. Perera",
    received_on: "2026-11-03",
    signed_copy: "dn.pdf",
    can_receive: false,
  };
  let current = issued;
  const calls = mockApi({
    "GET /api/v1/delivery-notes/8/": () => ({ body: current }),
    "POST /api/v1/delivery-notes/8/received/": () => {
      current = signed;
      return { body: signed };
    },
  });
  renderAt("/delivery-notes/8", <DeliveryNotePage />, "/delivery-notes/:id");
  const lines = await screen.findByRole("table", { name: "What is delivered" });
  expect(within(lines).queryByText("Cap mould")).not.toBeInTheDocument(); // not on this note
  expect(within(lines).getByRole("row", { name: /Cap, PP, white/ })).toHaveTextContent("CAP-PP-W778.57"); // stock value taken out
  expect(screen.getByRole("link", { name: "Print for the customer to sign" })).toHaveAttribute("href", "/api/v1/delivery-notes/8/pdf/");
  // Retest Round 2: the row is titled "Issued by", never with a {{person}} placeholder.
  expect(screen.getByText("Issued by").nextElementSibling).toHaveTextContent("Sunil");
  expect(screen.queryByText(/\{\{person\}\}/)).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Received by (name)"), { target: { value: "N. Perera" } });
  fireEvent.click(screen.getByRole("button", { name: "Record the customer's signature" }));
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("/api/v1/delivery-notes/8/received/", expect.objectContaining({ method: "POST" })),
  );
  expect(await screen.findByRole("link", { name: "Signed copy" })).toBeInTheDocument();
});

// Owner, 16 Nov 2026: clear statuses in the list.
test("the list says who made, issued, signed or cancelled each note and if it is invoiced", async () => {
  const row = (id: number, extra: Partial<DNDetail>) => ({
    ...draft,
    id,
    number: `DN2611000${id}`,
    created_by: "Dilini Wijesekara",
    ...extra,
  });
  mockApi({
    "GET /api/v1/delivery-notes/": {
      body: [
        row(1, { status: "draft", number: "" }),
        row(2, { status: "issued", issued_by: "Kamal Silva" }),
        row(3, { status: "received", issued_by: "Kamal Silva", received_by: "Sunil Fernando" }),
        row(4, { status: "received", issued_by: "Kamal Silva", received_by: "N. Perera", invoiced: true }),
        row(5, { status: "cancelled", issued_by: "Kamal Silva", cancelled_by: "Kamal Silva" }),
      ],
    },
    "GET /api/v1/delivery-notes/orders/": { body: [] },
  });
  renderAt("/delivery-notes", <DeliveryNotesPage />);
  const table = await screen.findByRole("table");
  for (const text of [
    "Draft of Dilini",
    "Issued by Kamal, not signed yet",
    "Signed by Sunil Fernando",
    "Signed by N. Perera, invoiced",
    "Cancelled by Kamal",
  ])
    expect(within(table).getByText(text)).toBeInTheDocument();
});

// Owner, 7 Dec 2026: every delivery note number is accounted for.
test("deleted draft delivery notes are listed in their place, with who deleted them and when", async () => {
  const row = (n: string) => ({ ...draft, id: Number(n), number: `DN261120${n}`, delivery_date: "2026-11-20", status: "issued" as const });
  mockApi({
    "GET /api/v1/delivery-notes/": { body: [row("03"), row("01")] },
    "GET /api/v1/delivery-notes/deleted/": {
      body: [
        {
          number: "DN26112002",
          date: "2026-11-20",
          division: "IM",
          supplier: "Lanka Tiles",
          party: "Lanka Tiles",
          deleted_by: "Kamal Silva",
          deleted_at: "2026-11-20T04:11:00Z",
        },
      ],
    },
    "GET /api/v1/delivery-notes/orders/": { body: [] },
  });
  renderAt("/delivery-notes", <DeliveryNotesPage />);
  const table = await screen.findByRole("table");
  await within(table).findByText("Deleted draft – by Kamal Silva, 2026-11-20 09:41");
  expect(
    within(table)
      .getAllByText(/^DN2611200/)
      .map((cell) => cell.textContent),
  ).toEqual(["DN26112003", "DN26112002", "DN26112001"]);
  expect(within(table).getByText("Lanka Tiles")).toBeInTheDocument();
  expect(within(table).queryByRole("link", { name: "DN26112002" })).not.toBeInTheDocument();
});

test("asks before cancelling an issued delivery note (testing T49)", async () => {
  const issued: DNDetail = { ...draft, status: "issued", status_label: "Issued", can_edit: false, can_receive: false, can_cancel: true };
  const calls = mockApi({ "GET /api/v1/delivery-notes/8/": { body: issued } });
  renderAt("/delivery-notes/8", <DeliveryNotePage />, "/delivery-notes/:id", { ask: true });
  fireEvent.click(await screen.findByRole("button", { name: "Cancel the delivery note" }));
  const dialog = await screen.findByRole("alertdialog", { name: "Cancel delivery note DN26110301 (Unilever Sri Lanka)?" });
  fireEvent.click(within(dialog).getByRole("button", { name: "No, go back" }));
  expect(calls).not.toHaveBeenCalledWith("/api/v1/delivery-notes/8/cancel/", expect.anything());
});

// Retest Round 2 (15 Dec 2026): a cancelled note is not printed for the customer to sign.
test("a cancelled delivery note has no print button", async () => {
  const cancelled: DNDetail = {
    ...draft,
    status: "cancelled",
    status_label: "Cancelled",
    issued_by: "Sunil",
    cancel_reason: "Customer asked to wait",
    can_edit: false,
    can_receive: false,
    can_cancel: false,
  };
  mockApi({ "GET /api/v1/delivery-notes/8/": { body: cancelled } });
  renderAt("/delivery-notes/8", <DeliveryNotePage />, "/delivery-notes/:id");
  expect(await screen.findByText("Issued by")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Print for the customer to sign" })).not.toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Preview (draft)" })).not.toBeInTheDocument();
});

// Testing T14 (20 Nov 2026): the drawing revision decides what is made; it was missing.
test("a line shows its drawing with the revision", async () => {
  const shaft = { ...caps, description: "shaft", drawing_no: "dwg123456", drawing_rev: "01", quantity: "50.000" };
  mockApi({ "GET /api/v1/delivery-notes/8/": { body: { ...draft, lines: [shaft] } } });
  renderAt("/delivery-notes/8", <DeliveryNotePage />, "/delivery-notes/:id");
  expect(await screen.findByText("dwg123456 rev 01")).toBeInTheDocument();
});

test("Sales cannot issue a delivery note: the stores do when the goods leave (retest round 6)", async () => {
  mockApi({ "GET /api/v1/delivery-notes/8/": { body: { ...draft, can_issue: false } } });
  renderAt("/delivery-notes/8", <DeliveryNotePage />, "/delivery-notes/:id");
  expect(
    await screen.findByText("The stores issue the note when the goods leave: tell the stores person it is ready."),
  ).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Issue/ })).not.toBeInTheDocument();
});

// Sets (owner, 25 Dec 2026): part of a set may go first; the full set is invoiced early only
// when the customer agrees.
const ringSet = {
  ...moulds,
  id: 21,
  line_no: 1,
  description: "Spacer ring set",
  unit: "set",
  ordered: "2.000",
  quantity: "0.000",
  invoice_quantity: "0.000",
  note_line: 55,
  whole_set: null,
  can_invoice_whole_set: true,
  set_parts: [
    {
      id: 101,
      description: "Ring ID 100",
      drawing_no: "SR-100",
      drawing_rev: "",
      unit: "pcs",
      qty_per_set: "1.000",
      ordered: "2.000",
      delivered_before: "0.000",
      to_deliver: "0.000",
      quantity: "2.000",
      item: "",
      cost: "0.00",
    },
  ],
};

test("a set's parts are typed one by one on a new note", async () => {
  const calls = mockApi({
    "GET /api/v1/delivery-notes/orders/?order=3": { body: { ...order, lines: [{ ...ringSet, quantity: null, set_parts: [{ ...ringSet.set_parts[0], quantity: null, to_deliver: "2.000" }] }] } },
    "POST /api/v1/delivery-notes/": { status: 201, body: draft },
    "GET /api/v1/delivery-notes/8/": { body: draft },
  });
  renderAt("/delivery-notes/new?order=3", <DeliveryNotePage />, "/delivery-notes/:id");
  fireEvent.change(await screen.findByLabelText("Pieces now, line 1, Ring ID 100"), { target: { value: "2" } });
  fireEvent.click(screen.getByRole("button", { name: "Make the draft delivery note" }));
  await waitFor(() => expect(calls).toHaveBeenCalledWith("/api/v1/delivery-notes/", expect.objectContaining({ method: "POST" })));
  const [, init] = calls.mock.calls.find(([url, i]) => url === "/api/v1/delivery-notes/" && i?.method === "POST")!;
  expect(JSON.parse(String(init!.body)).lines[0].parts).toEqual([{ part: 101, quantity: "2", item: "" }]);
});

test("the full set is invoiced now when the customer agreed", async () => {
  const issued: DNDetail = { ...draft, status: "issued", status_label: "Issued", can_edit: false, can_issue: false, lines: [ringSet] };
  const calls = mockApi({
    "GET /api/v1/delivery-notes/8/": { body: issued },
    "POST /api/v1/delivery-notes/8/lines/55/whole-set/": { body: issued },
  });
  renderAt("/delivery-notes/8", <DeliveryNotePage />, "/delivery-notes/:id");
  const button = await screen.findByRole("button", { name: "Invoice the full set now" });
  expect(button).toBeDisabled();
  fireEvent.change(screen.getByLabelText("What the customer agreed"), { target: { value: "Agreed by phone" } });
  fireEvent.click(button);
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("/api/v1/delivery-notes/8/lines/55/whole-set/", expect.objectContaining({ method: "POST", body: JSON.stringify({ reason: "Agreed by phone" }) })),
  );
});
