import { fireEvent, screen, waitFor, within } from "@testing-library/react";

import type { Builder, ReportResult } from "../api/reportBuilder";
import { mockApi, renderAt } from "../test-utils";
import ReportBuilderPage from "./ReportBuilderPage";

const builder: Builder = {
  sources: [
    {
      key: "journal_lines",
      label: "Journal lines (the ledger)",
      fields: [
        { key: "account", label: "Account", kind: "text" },
        { key: "division", label: "Division", kind: "text" },
        { key: "debit", label: "Debit", kind: "money" },
        { key: "date", label: "Date", kind: "date" },
      ],
    },
  ],
  ops: {
    text: { equals: "iexact", contains: "icontains", not: "iexact" },
    date: { from: "gte", in: "range", upto: "lte" },
    money: { from: "gte" },
    number: { from: "gte" },
  },
  presets: [],
  saved: [],
  roles: [{ code: "director", name: "Director" }],
  max_rows: 5000,
  relative: [
    { key: "this_month", label: "This month" },
    { key: "last_month", label: "Last month" },
  ],
  people: [
    { id: 7, name: "Nimal Director" },
    { id: 8, name: "Kamala Accountant" },
  ],
};
const result: ReportResult = {
  columns: [
    { key: "account", label: "Account", kind: "text" },
    { key: "debit", label: "Debit", kind: "money" },
  ],
  rows: [
    { kind: "line", cells: { account: "Repairs", debit: "400.00" } },
    { kind: "total", cells: { account: "Total", debit: "400.00" } },
  ],
  count: 1,
  truncated: false,
};

test("choose a source and columns, put them in order and run", async () => {
  const wanted = {
    source: "journal_lines",
    columns: ["debit", "account"],
    filters: [],
    group_by: null,
    sort: [],
    period: "",
    measure: null,
  };
  const calls = mockApi({
    "GET /api/v1/report-builder/": { body: builder },
    [`GET /api/v1/report-builder/run/?d=${encodeURIComponent(JSON.stringify(wanted))}`]: { body: result },
  });
  renderAt("/report-builder", <ReportBuilderPage />);
  fireEvent.change(await screen.findByLabelText("Data source"), { target: { value: "journal_lines" } });
  fireEvent.click(screen.getByRole("checkbox", { name: "Account" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "Debit" }));
  fireEvent.click(screen.getByRole("button", { name: "Move Debit up" }));
  fireEvent.click(screen.getByRole("button", { name: "Run" }));
  const table = await screen.findByRole("table", { name: "Result" });
  expect(within(table).getByText("Repairs")).toBeInTheDocument();
  expect(within(table).getAllByText("400.00")).toHaveLength(2);
  await waitFor(() => expect(calls).toHaveBeenCalledTimes(2));
});

test("counts show with thousands separators, and each tick box sits with its column's name", async () => {
  // Owner's testing (12 Nov 2026): "3960" for 3,960 good pieces; tick boxes a line above their names.
  const counting: Builder = {
    ...builder,
    sources: [
      {
        key: "moulding_runs",
        label: "Moulding runs",
        fields: [
          { key: "machine", label: "Machine", kind: "text" },
          { key: "good", label: "Good pieces", kind: "number" },
        ],
      },
    ],
  };
  const wanted = {
    source: "moulding_runs",
    columns: ["machine", "good"],
    filters: [],
    group_by: null,
    sort: [],
    period: "",
    measure: null,
  };
  mockApi({
    "GET /api/v1/report-builder/": { body: counting },
    [`GET /api/v1/report-builder/run/?d=${encodeURIComponent(JSON.stringify(wanted))}`]: {
      body: {
        columns: [
          { key: "machine", label: "Machine", kind: "text" },
          { key: "good", label: "Good pieces", kind: "number" },
        ],
        rows: [{ kind: "line", cells: { machine: "IMM-250", good: "3960" } }],
        count: 1,
        truncated: false,
      },
    },
  });
  renderAt("/report-builder", <ReportBuilderPage />);
  fireEvent.change(await screen.findByLabelText("Data source"), { target: { value: "moulding_runs" } });
  const machine = screen.getByRole("checkbox", { name: "Machine" });
  expect(machine.closest("label")).toHaveClass("check");
  fireEvent.click(machine);
  fireEvent.click(screen.getByRole("checkbox", { name: "Good pieces" }));
  fireEvent.click(screen.getByRole("button", { name: "Run" }));
  const table = await screen.findByRole("table", { name: "Result" });
  expect(within(table).getByText("3,960")).toBeInTheDocument();
  expect(within(table).queryByText("3960")).not.toBeInTheDocument();
});

test("a date filter can be a moving period, and totals only is sent with the report", async () => {
  const wanted = {
    source: "journal_lines",
    columns: ["account", "debit"],
    filters: [{ field: "date", op: "in", value: "last_month" }],
    group_by: null,
    sort: [],
    period: "",
    measure: null,
    summary: true,
  };
  const calls = mockApi({
    "GET /api/v1/report-builder/": { body: builder },
    [`GET /api/v1/report-builder/run/?d=${encodeURIComponent(JSON.stringify(wanted))}`]: { body: result },
  });
  renderAt("/report-builder", <ReportBuilderPage />);
  fireEvent.change(await screen.findByLabelText("Data source"), { target: { value: "journal_lines" } });
  fireEvent.click(screen.getByRole("checkbox", { name: "Account" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "Debit" }));
  fireEvent.click(screen.getByRole("button", { name: "Add a filter" }));
  fireEvent.change(screen.getByLabelText("Filter on"), { target: { value: "date" } });
  fireEvent.change(screen.getByLabelText("Condition"), { target: { value: "in" } });
  const period = screen.getByLabelText("Value");
  expect(period.tagName).toBe("SELECT");
  expect(period).toHaveValue("this_month");
  fireEvent.change(period, { target: { value: "last_month" } });
  fireEvent.click(screen.getByRole("checkbox", { name: /Totals only/ }));
  fireEvent.click(screen.getByRole("button", { name: "Run" }));
  await screen.findByRole("table", { name: "Result" });
  await waitFor(() => expect(calls).toHaveBeenCalledTimes(2));
});

test("the owner has a saved report emailed by itself every month", async () => {
  const saved: Builder = {
    ...builder,
    saved: [
      {
        id: 3,
        name: "Costs",
        definition: { source: "journal_lines", columns: ["account", "debit"] },
        owner: "Kamala Accountant",
        mine: true,
        shared_role: null,
        shared_role_name: null,
        updated_at: "2026-12-25T00:00:00Z",
        schedule: null,
      },
    ],
  };
  const calls = mockApi({
    "GET /api/v1/report-builder/": { body: saved },
    "PUT /api/v1/report-builder/saved/3/schedule/": {
      body: {
        frequency: "monthly",
        weekday: null,
        day_of_month: 1,
        recipients: [7],
        recipient_names: ["Nimal Director"],
        is_active: true,
        description: "Every month on day 1",
        last_sent_on: null,
        last_result: "",
      },
    },
  });
  renderAt("/report-builder", <ReportBuilderPage />);
  fireEvent.click(await screen.findByRole("button", { name: "Costs" }));
  const form = screen.getByRole("group", { name: "Email it by itself" });
  const save = within(form).getByRole("button", { name: "Save the emailing" });
  expect(save).toBeDisabled();
  fireEvent.click(within(form).getByRole("checkbox", { name: "Nimal Director" }));
  fireEvent.click(save);
  expect(await within(form).findByText("Saved: Every month on day 1.")).toBeInTheDocument();
  const put = calls.mock.calls.find(([url, init]) => String(url).includes("/schedule/") && init?.method === "PUT");
  expect(JSON.parse(String(put?.[1]?.body))).toEqual({ frequency: "monthly", weekday: null, day_of_month: 1, recipients: [7], is_active: true });
});

// Round 10: with the mailbox not set up nothing was sent, and the page did not say so.
test("the emailing says so when the ERP's mailbox is not set up", async () => {
  const saved: Builder = {
    ...builder,
    mailbox_ready: false,
    saved: [
      {
        id: 3,
        name: "Costs",
        definition: { source: "journal_lines", columns: ["account", "debit"] },
        owner: "Kamala Accountant",
        mine: true,
        shared_role: null,
        shared_role_name: null,
        updated_at: "2026-12-25T00:00:00Z",
        schedule: null,
      },
    ],
  };
  mockApi({ "GET /api/v1/report-builder/": { body: saved } });
  renderAt("/report-builder", <ReportBuilderPage />);
  fireEvent.click(await screen.findByRole("button", { name: "Costs" }));
  const form = screen.getByRole("group", { name: "Email it by itself" });
  expect(within(form).getByText(/Nothing will be emailed yet: the ERP's mailbox for reports is not set up/)).toBeInTheDocument();
});

test("no mailbox warning once the mailbox is set up", async () => {
  const saved: Builder = {
    ...builder,
    mailbox_ready: true,
    saved: [
      {
        id: 3,
        name: "Costs",
        definition: { source: "journal_lines", columns: ["account", "debit"] },
        owner: "Kamala Accountant",
        mine: true,
        shared_role: null,
        shared_role_name: null,
        updated_at: "2026-12-25T00:00:00Z",
        schedule: null,
      },
    ],
  };
  mockApi({ "GET /api/v1/report-builder/": { body: saved } });
  renderAt("/report-builder", <ReportBuilderPage />);
  fireEvent.click(await screen.findByRole("button", { name: "Costs" }));
  const form = screen.getByRole("group", { name: "Email it by itself" });
  expect(within(form).queryByText(/Nothing will be emailed yet/)).not.toBeInTheDocument();
});
