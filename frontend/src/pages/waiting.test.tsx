import { screen, within } from "@testing-library/react";

import { mockApi, renderAt } from "../test-utils";
import WaitingPage from "./WaitingPage";

// Round 8 (owner, 22 Dec 2026): the Director's page listed vouchers only; journals, asset
// sales, budgets and stock adjustments waiting were only in the bell.
test("everything waiting for my approval is on one page, each with a link to approve it", async () => {
  mockApi({
    "GET /api/v1/approvals/waiting/items/": {
      body: {
        items: [
          {
            document_type: "voucher",
            document_id: 12,
            label: "Payment voucher",
            title: "Voucher WS2612001: Lanka Steel Traders",
            link: "/vouchers/12",
            amount: "50000.00",
            division: "WS",
            created_by: "Nimal",
            level: 3,
            waiting_since: "2026-12-20T09:00:00Z",
          },
          {
            document_type: "manual_journal",
            document_id: 31,
            label: "Manual journal",
            title: "Journal MJ2612220001: Insurance for December",
            link: "/journals/manual/31",
            amount: "30000.00",
            division: null,
            created_by: "Kumari",
            level: 2,
            waiting_since: "2026-12-22T20:00:00Z",
          },
        ],
        access: 1,
      },
    },
  });
  renderAt("/approvals", <WaitingPage />);
  const table = await screen.findByRole("table", { name: "Waiting for you" });
  expect(within(table).getByRole("link", { name: "Journal MJ2612220001: Insurance for December" })).toHaveAttribute(
    "href",
    "/journals/manual/31",
  );
  expect(within(table).getByRole("link", { name: "Voucher WS2612001: Lanka Steel Traders" })).toHaveAttribute(
    "href",
    "/vouchers/12",
  );
  expect(within(table).getByText("30,000.00")).toBeInTheDocument();
  // Round 10 retest: the date was cut from the UTC time, so 01:30 on 23 Dec in Sri Lanka
  // showed as 22 Dec.
  expect(within(table).getByText("2026-12-23")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "1 access request to confirm" })).toBeInTheDocument();
});
