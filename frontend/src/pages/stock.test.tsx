import { fireEvent, screen, waitFor, within } from "@testing-library/react";

import { mockApi, renderAt } from "../test-utils";
import StockPage from "./StockPage";

const row = (store: string, kind: "main" | "rejected", quantity: string, value: string, cost: string | null) => ({
  item: { id: 5, code: "PP-H-WHITE", name: "PP homopolymer", unit: "kg" },
  store: { id: store === "IM-MAIN" ? 1 : 2, code: store, kind, division: "IM" },
  lot_no: null,
  quantity,
  value,
  average_cost: cost,
});

test("stock on hand shows quantity and value per store, and an item's movements", async () => {
  const calls = mockApi({
    "GET /api/v1/stock/": {
      body: {
        sees_values: true,
        total_value: "31500.00",
        rows: [row("IM-MAIN", "main", "75.000", "31500.00", "420.0000"), row("IM-REJ", "rejected", "25.000", "0.00", null)],
      },
    },
    "GET /api/v1/stock/movements/?item=5": {
      body: [
        {
          id: 1,
          date: "2026-11-01",
          kind: "accepted",
          item: { id: 5, code: "PP-H-WHITE", unit: "kg" },
          store: "IM-MAIN",
          lot_no: "GRN26110101-1-001",
          quantity: "25.000",
          value: "10500.00",
          grn: { id: 4, number: "GRN26110101" },
          journal: "JE26110001",
          by: "QC",
        },
        {
          id: 2,
          date: "2026-11-10",
          kind: "issued",
          kind_label: "Issued from stores",
          item: { id: 5, code: "PP-H-WHITE", unit: "kg" },
          store: "IM-MAIN",
          lot_no: "GRN26110101-1-001",
          quantity: "-22.000",
          value: "-9240.00",
          grn: null,
          issue: { number: "SI26110001", to: "IM · Moulding" },
          journal: "JV26110008",
          by: "Stores",
        },
        {
          id: 3,
          date: "2026-11-12",
          kind: "some_new_kind",
          kind_label: "A new kind of movement",
          item: { id: 5, code: "PP-H-WHITE", unit: "kg" },
          store: "IM-MAIN",
          lot_no: "L1",
          quantity: "1.000",
          value: "0.00",
          grn: null,
          journal: null,
          by: "Stores",
        },
      ],
    },
  });
  renderAt("/stock", <StockPage />);
  const table = await screen.findByRole("table", { name: "Stock on hand" });
  expect(within(table).getAllByText("75 kg").length).toBeGreaterThan(0);
  expect(within(table).getAllByText("31,500.00").length).toBeGreaterThan(0);
  expect(within(table).getAllByText("IM-REJ · rejected").length).toBeGreaterThan(0);
  expect(screen.getByText("Total value: LKR 31,500.00")).toBeInTheDocument();
  fireEvent.click(within(table).getAllByRole("button", { name: /PP-H-WHITE/ })[0]);
  await waitFor(() => expect(calls).toHaveBeenCalledWith("/api/v1/stock/movements/?item=5", expect.anything()));
  const moves = await screen.findByRole("table", { name: "Movements" });
  expect(within(moves).getByText("Accepted by QC")).toBeInTheDocument();
  expect(within(moves).getByRole("link", { name: "GRN26110101" })).toHaveAttribute("href", "/goods-receipts/4");
  // Testing T33 (21 Nov 2026): every movement has a name, and an issue shows where it went.
  expect(within(moves).getByText("Issued from stores")).toBeInTheDocument();
  expect(within(moves).getByRole("link", { name: "SI26110001 → IM · Moulding" })).toHaveAttribute("href", "/stores-work?tab=issues");
  expect(within(moves).getByText("A new kind of movement")).toBeInTheDocument();
  expect(within(moves).queryByText(/stock\.movementKinds/)).not.toBeInTheDocument();
});

test("someone who may not see costs sees quantities but no values", async () => {
  // Owner, 12 Nov 2026: the Planner should not see average cost or total value.
  mockApi({
    "GET /api/v1/stock/": {
      body: {
        sees_values: false,
        total_value: null,
        rows: [{ ...row("IM-MAIN", "main", "75.000", "", null), value: null }],
      },
    },
  });
  renderAt("/stock", <StockPage />);
  const table = await screen.findByRole("table", { name: "Stock on hand" });
  expect(within(table).getAllByText("75 kg").length).toBeGreaterThan(0);
  expect(within(table).queryByRole("columnheader", { name: /Average cost/ })).not.toBeInTheDocument();
  expect(within(table).queryByRole("columnheader", { name: /^Value/ })).not.toBeInTheDocument();
  expect(screen.queryByText(/Total value/)).not.toBeInTheDocument();
});

test("inventory status shows on hand and on order, grouped by the last supplier on request", async () => {
  const status = {
    code: "PP-H-WHITE",
    name: "PP homopolymer",
    unit: "kg",
    on_hand: "100",
    on_order: "50",
    available: "150",
    supplier: "SDD Polymer",
    last_price: "LKR 430.00",
    value: "42000.00",
  };
  const calls = mockApi({
    "GET /api/v1/stock/": { body: { sees_values: true, total_value: "42000.00", rows: [] } },
    "GET /api/v1/stock/status/": { body: { rows: [status], sees_values: true, suppliers: [] } },
    "GET /api/v1/stock/status/?by=supplier": { body: { rows: [status], sees_values: true, suppliers: [] } },
  });
  renderAt("/stock", <StockPage />);
  const table = await screen.findByRole("table", { name: "Inventory status" });
  expect(within(table).getByText("150")).toBeInTheDocument();
  expect(within(table).getByText("42,000.00")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("checkbox", { name: "Group by last supplier" }));
  await waitFor(() => expect(calls).toHaveBeenCalledWith("/api/v1/stock/status/?by=supplier", expect.anything()));
});
