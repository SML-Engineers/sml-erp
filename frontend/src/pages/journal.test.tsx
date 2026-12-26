import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";

import type { CurrentUser } from "../api/auth";
import type { JournalDetail, JournalSummary } from "../api/journal";
import { mockApi, renderAt, sampleUser } from "../test-utils";
import JournalPage from "./JournalPage";
import PeriodsPage from "./PeriodsPage";

const accountant: CurrentUser = {
  ...sampleUser,
  access: { areas: { accounting: ["enter", "manage", "view"] }, actions: [], divisions: "all" },
};

const director: CurrentUser = {
  ...sampleUser,
  access: { areas: { accounting: ["view"] }, actions: ["close_period"], divisions: "all" },
};

const entry: JournalSummary = {
  id: 7,
  number: "JV26100001",
  entry_date: "2026-10-21",
  source_type: "manual",
  source_id: "",
  narration: "Machine repair, CNC lathe",
  amount: "115750.00",
  posted_by: "Nimal",
  posted_at: "2026-10-21T10:00:00Z",
  reversal_of: null,
  reversed_by: null,
};

const detail: JournalDetail = {
  ...entry,
  lines: [
    {
      line_no: 1,
      account: { id: 4, number: "6210", name: "Machine repairs" },
      division: "WS",
      supplier: null,
      description: "",
      debit: "115750.00",
      credit: "0.00",
    },
    {
      line_no: 2,
      account: { id: 1, number: "1010", name: "Cash on hand" },
      division: null,
      supplier: null,
      description: "",
      debit: "0.00",
      credit: "115750.00",
    },
  ],
};

const journalApi = (extra: Parameters<typeof mockApi>[0] = {}) => ({
  "GET /api/v1/journal/": { body: [entry] },
  "GET /api/v1/journal/7/": { body: detail },
  ...extra,
});

test("an entry's lines are shown and the accountant asks the Director to reverse it", async () => {
  const calls = mockApi(
    journalApi({
      "POST /api/v1/journal/7/reverse/": {
        status: 201,
        body: { manual_journal: { id: 31, number: "MJ2610210001", status: "awaiting_approval" } },
      },
    }),
  );
  const scrolled = vi.fn();
  Element.prototype.scrollIntoView = scrolled;
  renderAt("/journal", <JournalPage me={accountant} />);

  fireEvent.click(await screen.findByRole("button", { name: "JV26100001" }));
  const panel = await screen.findByRole("region", { name: "JV26100001 · 2026-10-21" });
  // Round 8: the details open below the whole list, so they are brought into view.
  await waitFor(() => expect(scrolled).toHaveBeenCalled());
  const lines = within(panel).getByRole("table", { name: "Lines" });
  expect(within(lines).getAllByText("115,750.00")).toHaveLength(4); // two lines and both totals
  const reverse = within(panel).getByRole("form", { name: "Reverse entry" });
  fireEvent.change(within(reverse).getByLabelText("Reason"), { target: { value: "entered twice" } });
  fireEvent.click(within(reverse).getByRole("button", { name: "Reverse entry" }));
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith(
      "/api/v1/journal/7/reverse/",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ reason: "entered twice" }) }),
    ),
  );
  expect(await within(panel).findByText(/waiting for the Director as journal/)).toBeInTheDocument();
  expect(within(panel).getByRole("link", { name: "MJ2610210001" })).toHaveAttribute("href", "/journals/manual/31");
  expect(within(panel).queryByRole("form", { name: "Reverse entry" })).not.toBeInTheDocument();
});

// Round 8, problem 1: a document's entry is corrected on the document, not reversed here.
test("an entry made by a document says why it is not reversed here", async () => {
  const refused = "JV26100001 was posted by a document (tax invoice 26DEC_M1_01). Correct that document instead.";
  mockApi(journalApi({ "GET /api/v1/journal/7/": { body: { ...detail, reverse_refused: refused } } }));
  renderAt("/journal", <JournalPage me={accountant} />);

  fireEvent.click(await screen.findByRole("button", { name: "JV26100001" }));
  const panel = await screen.findByRole("region", { name: "JV26100001 · 2026-10-21" });
  expect(within(panel).getByText(refused)).toBeInTheDocument();
  expect(within(panel).queryByRole("form", { name: "Reverse entry" })).not.toBeInTheDocument();
});

test("the Director views entries but cannot reverse them; a reversed entry says so", async () => {
  const reversed = { ...detail, reversed_by: { id: 8, number: "JV26100002" } };
  mockApi(journalApi({ "GET /api/v1/journal/7/": { body: reversed } }));
  renderAt("/journal", <JournalPage me={director} />);

  fireEvent.click(await screen.findByRole("button", { name: "JV26100001" }));
  const panel = await screen.findByRole("region", { name: "JV26100001 · 2026-10-21" });
  expect(within(panel).getByText("Reversed by JV26100002")).toBeInTheDocument();
  expect(within(panel).queryByRole("form", { name: "Reverse entry" })).not.toBeInTheDocument();
});

// Testing T33 (21 Nov 2026): the Source column showed program words such as "goods_receipt".
test("the source of each entry is in plain words, also for one with no wording of its own yet", async () => {
  const grn = { ...entry, id: 9, number: "JV26100003", source_type: "goods_receipt", source_id: "GRN26112107" };
  const other = { ...entry, id: 10, number: "JV26100004", source_type: "inter_division_tool_hire", source_id: "X1" };
  mockApi(
    journalApi({
      "GET /api/v1/journal/": { body: [grn, other, entry] },
      "GET /api/v1/journal/9/": { body: { ...detail, ...grn } },
    }),
  );
  renderAt("/journal", <JournalPage me={accountant} />);

  const table = await screen.findByRole("table", { name: "Journal" });
  expect(within(table).getByText("Goods receipt (GRN)")).toBeInTheDocument();
  expect(within(table).getByText("Inter division tool hire")).toBeInTheDocument();
  expect(within(table).getByText("Entered by hand")).toBeInTheDocument();
  expect(within(table).queryByText(/_/)).not.toBeInTheDocument();
  fireEvent.click(within(table).getByRole("button", { name: "JV26100003" }));
  const panel = await screen.findByRole("region", { name: "JV26100003 · 2026-10-21" });
  expect(within(panel).getByText(/Goods receipt \(GRN\) GRN26112107/)).toBeInTheDocument();
});

// Testing T39: a "posted as JV…" link opens that entry on the journal page.
test("a link to one entry's number opens that entry", async () => {
  mockApi(journalApi({ "GET /api/v1/journal/?q=JV26100001": { body: [entry] } }));
  renderAt("/journal?q=JV26100001", <JournalPage me={accountant} />, "/journal");
  expect(await screen.findByRole("region", { name: "JV26100001 · 2026-10-21" })).toBeInTheDocument();
});

const year = new Date().getFullYear();
const months = {
  year,
  months: [
    { month: "2001-01", is_closed: false, changed_by: null, changed_at: null, entries: 12 },
    { month: "2001-02", is_closed: true, changed_by: "Director", changed_at: "2001-03-02T00:00:00Z", entries: 3 },
  ],
};

test("the Director closes an ended month and reopens a closed one with a reason", async () => {
  const calls = mockApi({
    [`GET /api/v1/accounting-periods/?year=${year}`]: { body: months },
    "GET /api/v1/catch-up/": { body: { period: null } },
    "POST /api/v1/accounting-periods/2001-02/reopen/": { body: months },
  });
  renderAt("/accounting-periods", <PeriodsPage me={director} />);

  expect(await screen.findByRole("button", { name: "Close 2001-01" })).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "late supplier invoice" } });
  fireEvent.click(screen.getByRole("button", { name: "Reopen 2001-02" }));
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith(
      "/api/v1/accounting-periods/2001-02/reopen/",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ reason: "late supplier invoice" }) }),
    ),
  );
});

test("the Accountant sees the periods but cannot close them", async () => {
  mockApi({ [`GET /api/v1/accounting-periods/?year=${year}`]: { body: months },
    "GET /api/v1/catch-up/": { body: { period: null } } });
  renderAt("/accounting-periods", <PeriodsPage me={accountant} />);

  const table = await screen.findByRole("table", { name: "Accounting periods" });
  expect(within(table).getByText("Closed")).toBeInTheDocument();
  expect(within(table).queryByRole("button")).not.toBeInTheDocument();
});

test("asks before reversing an entry and before closing a month; No sends nothing (testing T49)", async () => {
  const calls = mockApi({ ...journalApi(), [`GET /api/v1/accounting-periods/?year=${year}`]: { body: months },
    "GET /api/v1/catch-up/": { body: { period: null } } });
  renderAt("/journal", <JournalPage me={accountant} />, "/journal", { ask: true });
  fireEvent.click(await screen.findByRole("button", { name: "JV26100001" }));
  const reverse = await screen.findByRole("form", { name: "Reverse entry" });
  fireEvent.change(within(reverse).getByLabelText("Reason"), { target: { value: "entered twice" } });
  fireEvent.click(within(reverse).getByRole("button", { name: "Reverse entry" }));
  const dialog = await screen.findByRole("alertdialog", {
    name: "Ask to reverse entry JV26100001? A journal with the opposite amounts goes to the Director, and is posted once approved.",
  });
  fireEvent.click(within(dialog).getByRole("button", { name: "No, go back" }));
  expect(calls).not.toHaveBeenCalledWith("/api/v1/journal/7/reverse/", expect.anything());
  cleanup();

  renderAt("/accounting-periods", <PeriodsPage me={director} />, "/accounting-periods", { ask: true });
  fireEvent.click(await screen.findByRole("button", { name: "Close 2001-01" }));
  const closing = await screen.findByRole("alertdialog", { name: /^Close 2001-01\? Nothing more can be posted/ });
  fireEvent.click(within(closing).getByRole("button", { name: "No, go back" }));
  expect(calls).not.toHaveBeenCalledWith("/api/v1/accounting-periods/2001-01/close/", expect.anything());
});
