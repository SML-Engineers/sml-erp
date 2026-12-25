import { screen, within } from "@testing-library/react";

import { mockApi, renderAt } from "../test-utils";
import PayableReportsPage from "./PayableReportsPage";

const bill = {
  kind: "voucher",
  document: "PV-WS-2612-0001",
  link: "/vouchers/4",
  reference: "INV-7",
  supplier: "Lanka Steel (Pvt) Ltd",
  division: "WS",
  date: "2026-12-01",
  due_date: "2026-12-31",
  total: "1000.00",
  open: "600.00",
  days_overdue: 0,
  bucket: "current",
  band: "Not yet due",
};

test("bills owed by age link to their document and add up", async () => {
  mockApi({ "GET /api/v1/payables/open-bills/?as_at=2026-12-25": { body: { as_at: "2026-12-25", rows: [bill], total: "600.00" } } });
  renderAt("/payable-reports?as_at=2026-12-25", <PayableReportsPage />, "/payable-reports");
  const table = await screen.findByRole("table", { name: "Bills owed by age" });
  expect(within(table).getByRole("link", { name: "PV-WS-2612-0001" })).toHaveAttribute("href", "/vouchers/4");
  expect(screen.getByText("Total: LKR 600.00")).toBeInTheDocument();
});

test("bills with the payments applied", async () => {
  mockApi({
    "GET /api/v1/payables/bills-and-payments/?from=2026-12-01&to=2026-12-25": {
      body: { rows: [{ ...bill, paid: "400.00", applied: [{ what: "Payment", number: "SP-1", date: "2026-12-05", amount: "400.00" }] }] },
    },
  });
  renderAt("/payable-reports?tab=paid&to=2026-12-25", <PayableReportsPage />, "/payable-reports");
  const table = await screen.findByRole("table", { name: "Bills and payments" });
  expect(within(table).getByText("2026-12-05 · Payment SP-1 · 400.00")).toBeInTheDocument();
});

test("the supplier contact list can include inactive suppliers", async () => {
  mockApi({
    "GET /api/v1/payees/contacts/?include_inactive=1": {
      body: { rows: [{ code: "S0001", name: "Lanka Steel (Pvt) Ltd", contact_person: "Nimal", contact_phone: "077 123 4567", phone: "", email: "", address: "", terms: 30 }] },
    },
  });
  renderAt("/payable-reports?tab=suppliers&include_inactive=1", <PayableReportsPage />, "/payable-reports");
  const table = await screen.findByRole("table", { name: "Supplier contacts" });
  expect(within(table).getByText("077 123 4567")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "PDF" }).getAttribute("href")).toContain("include_inactive=1&export=pdf");
});
