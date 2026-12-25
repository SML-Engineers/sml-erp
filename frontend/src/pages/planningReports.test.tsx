import { screen, within } from "@testing-library/react";

import { mockApi, renderAt } from "../test-utils";
import PlanningReportsPage from "./PlanningReportsPage";

const divisions = { "GET /api/v1/divisions/": { body: [{ id: 1, code: "IM", name: "Moulding" }] } };

test("stock against requirements marks a shortage and links the orders", async () => {
  mockApi({
    ...divisions,
    "GET /api/v1/stock-requirements/": {
      body: [
        { division: "IM", code: "PP-H", name: "PP homopolymer", unit: "kg", on_hand: "60", coming: "0", needed: "94.5", balance: "-34.5", short: true, orders: [{ order: "PO-IM-0001", id: 1, needed: "47.25" }] },
      ],
    },
  });
  renderAt("/planning-reports", <PlanningReportsPage />, "/planning-reports");
  const table = await screen.findByRole("table", { name: "Stock against requirements" });
  expect(within(table).getByText("PP-H PP homopolymer")).toBeInTheDocument();
  expect(within(table).getByRole("link", { name: "PO-IM-0001" })).toHaveAttribute("href", "/production-orders?order=1");
  expect(within(table).getByText("-34.5")).toBeInTheDocument();
});

test("capacity load shows each machine's day as a percentage", async () => {
  mockApi({
    ...divisions,
    "GET /api/v1/production-plan/capacity/?days=14": {
      body: {
        first: "2026-12-25",
        days: ["2026-12-25", "2026-12-26"],
        rows: [
          {
            machine: "IMM-250",
            name: "Haitian 250 t",
            planned: 340,
            available: 480,
            load: "71",
            days: [
              { day: "2026-12-25", planned: 240, available: 480, load: "50" },
              { day: "2026-12-26", planned: 100, available: 0, load: "over" },
            ],
          },
        ],
      },
    },
  });
  renderAt("/planning-reports?tab=load", <PlanningReportsPage />, "/planning-reports");
  const table = await screen.findByRole("table", { name: "Capacity load" });
  expect(within(table).getByText("50%")).toBeInTheDocument();
  expect(within(table).getByText("!")).toBeInTheDocument();
  expect(within(table).getByText("71%")).toBeInTheDocument();
});
