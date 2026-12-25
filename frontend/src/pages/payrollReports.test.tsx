import { screen, within } from "@testing-library/react";

import { mockApi, renderAt } from "../test-utils";
import PayrollReportsPage from "./PayrollReportsPage";

const divisions = { "GET /api/v1/divisions/": { body: [{ id: 1, code: "WS", name: "Workshop" }] } };

test("the time summary shows hours by pay type for the month", async () => {
  mockApi({
    ...divisions,
    "GET /api/v1/payroll-reports/time-summary/?division=WS&month=2026-10": {
      body: {
        month: "2026-10",
        period: "October 2026 (21 Sep to 20 Oct)",
        division: "WS",
        divisions: ["WS"],
        confirmed: false,
        rows: [{ number: "E001", name: "Kamal Perera", section: "MIL", days_worked: 9, worked: "60.00", normal: "50.75", ot_working: "3.00", ot_sunday: "4.00", ot_holiday: "2.25", leave_days: "2.0", absent_days: 16, nopay: "2.25" }],
      },
    },
  });
  renderAt("/payroll-reports?division=WS&month=2026-10", <PayrollReportsPage />, "/payroll-reports");
  const table = await screen.findByRole("table", { name: "Time summary by pay type" });
  expect(within(table).getByText("Kamal Perera")).toBeInTheDocument();
  expect(within(table).getByText("4.00")).toBeInTheDocument();
  expect(screen.getByText(/Attendance for this month is not yet confirmed/)).toBeInTheDocument();
});

test("the employee list says what it leaves out", async () => {
  mockApi({ ...divisions, "GET /api/v1/employees/list/": { body: { rows: [{ number: "E001", name: "Kamal Perera", division: "WS", section: "MIL", designation: "Machinist", type: "Permanent", phone: "", email: "", join_date: "2024-01-15", leaving_date: null }] } } });
  renderAt("/payroll-reports?tab=people", <PayrollReportsPage />, "/payroll-reports");
  expect(await screen.findByRole("table", { name: "Employee list" })).toBeInTheDocument();
  expect(screen.getByText(/bank details are not in this list/)).toBeInTheDocument();
});

test("pay items show a column per month found", async () => {
  mockApi({
    ...divisions,
    "GET /api/v1/payroll-reports/pay-items/": {
      body: {
        from: "2026-01-01",
        to: "2026-12-01",
        months: ["2026-10"],
        rows: [
          { code: "BASIC", name: "Basic salary", kind: "earning", months: { "2026-10": "60000.00" }, total: "60000.00" },
          { code: "NET", name: "Net pay", kind: "total", months: { "2026-10": "67675.00" }, total: "67675.00" },
        ],
      },
    },
  });
  renderAt("/payroll-reports?tab=items", <PayrollReportsPage />, "/payroll-reports");
  const table = await screen.findByRole("table", { name: "Pay items by month" });
  expect(within(table).getByRole("columnheader", { name: "2026-10" })).toBeInTheDocument();
  expect(within(table).getByText("Basic salary")).toBeInTheDocument();
  expect(within(table).getByText("Earning")).toBeInTheDocument();
});

test("leave balances show each kind of leave for everyone", async () => {
  mockApi({
    ...divisions,
    "GET /api/v1/payroll-reports/leave-balances/?year=2025": {
      body: {
        year: 2025,
        kinds: [{ code: "ANNUAL", name: "Annual" }],
        rows: [{ number: "E001", name: "Kamal Perera", division: "WS", section: "", leave: { ANNUAL: { granted: "14.0", taken: "6.0", pending: "0.0", available: "8.0" } } }],
      },
    },
  });
  renderAt("/payroll-reports?tab=leave&year=2025", <PayrollReportsPage />, "/payroll-reports");
  const table = await screen.findByRole("table", { name: "Leave balances" });
  expect(within(table).getByRole("columnheader", { name: "Annual: left" })).toBeInTheDocument();
  expect(within(table).getByText("8.0")).toBeInTheDocument();
});
