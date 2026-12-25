import { fireEvent, screen, waitFor, within } from "@testing-library/react";

import { mockApi, renderAt } from "../test-utils";
import StockAvailabilityPage from "./StockAvailabilityPage";

const figures = {
  in_stock: "2000",
  waiting_qc: "0",
  rejected: "0",
  on_order: "0",
  requested: "0",
  being_made: "7000",
  coming: "7000",
  for_production: "0",
  for_sales: "10000",
  promised: "10000",
  free_now: "-8000",
  free: "-1000",
};
const cap = { id: 7, code: "CAP-28", name: "Cap 28 mm", unit: "pcs", category: "finished" };
const events = [
  { date: "2026-12-25", kind: "stock", quantity: "2000", document: "", link: "", note: "", balance: "2000" },
  { date: "2027-01-08", kind: "sales", quantity: "-6000", document: "SO26122501", link: "/sales-orders/3", note: "Unilever Sri Lanka", balance: "-4000" },
  { date: "2027-01-08", kind: "production", quantity: "6000", document: "MO2612001", link: "/production-orders/4", note: "", balance: "2000" },
];
const detail = (promise: object | null) => ({
  body: { item: cap, division: "IM", today: "2026-12-25", figures, events, promise },
});

test("stock free to promise lists each item's figures and shows when a quantity is free", async () => {
  const calls = mockApi({
    "GET /api/v1/stock-availability/": { body: { rows: [{ item: cap, division: "IM", ...figures }] } },
    "GET /api/v1/stock-availability/7/IM/": detail(null),
    "GET /api/v1/stock-availability/7/IM/?quantity=1500": detail({ quantity: "1500", possible: true, date: "2027-01-08" }),
    "GET /api/v1/stock-availability/7/IM/?quantity=9000": detail({ quantity: "9000", possible: false, date: null }),
  });
  renderAt("/stock-to-promise", <StockAvailabilityPage />);
  const table = await screen.findByRole("table", { name: "Stock free to promise" });
  expect(within(table).getByRole("columnheader", { name: /Free with what is coming/ })).toBeInTheDocument();
  // Short quantities stand out.
  expect(within(table).getByText("-8,000")).toHaveClass("qty-short");
  expect(within(table).getByText("2,000")).not.toHaveClass("qty-short");

  fireEvent.click(within(table).getByRole("button", { name: /CAP-28/ }));
  const panel = await screen.findByRole("region", { name: "Item in detail" });
  const dated = await within(panel).findByRole("table", { name: "What comes in and goes out" });
  expect(within(dated).getByRole("link", { name: "SO26122501" })).toHaveAttribute("href", "/sales-orders/3");
  expect(within(dated).getByText("Sales order delivery")).toBeInTheDocument();
  expect(within(panel).getByText("Promised to sales")).toBeInTheDocument();

  fireEvent.change(within(panel).getByLabelText("Can we promise"), { target: { value: "1500" } });
  fireEvent.click(within(panel).getByRole("button", { name: "Check" }));
  expect(await within(panel).findByRole("status")).toHaveTextContent("1,500 pcs is free from 2027-01-08");

  fireEvent.change(within(panel).getByLabelText("Can we promise"), { target: { value: "9000" } });
  fireEvent.click(within(panel).getByRole("button", { name: "Check" }));
  await waitFor(() => expect(within(panel).getByRole("status")).toHaveTextContent("Not enough"));
  expect(calls).toHaveBeenCalledWith("/api/v1/stock-availability/7/IM/?quantity=9000", expect.anything());
});

test("only the short items, asked of the server", async () => {
  const calls = mockApi({
    "GET /api/v1/stock-availability/": { body: { rows: [] } },
    "GET /api/v1/stock-availability/?short=1": { body: { rows: [] } },
  });
  renderAt("/stock-to-promise", <StockAvailabilityPage />);
  await screen.findByText("Nothing in stock, promised or coming.");
  fireEvent.click(screen.getByLabelText("Only items that are short"));
  await screen.findByText("Nothing is short.");
  expect(calls).toHaveBeenCalledWith("/api/v1/stock-availability/?short=1", expect.anything());
});
