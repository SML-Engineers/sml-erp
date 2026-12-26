import { fireEvent, screen, waitFor, within } from "@testing-library/react";

import type { Reconciliation } from "../api/reconciliation";
import { mockApi, renderAt } from "../test-utils";
import ReconciliationPage from "./ReconciliationPage";
import { factoryNow } from "../lib/time";

function lastMonthEnd(): string {
  // Retest round 6: in the first days of a month the last month is reconciled; after that,
  // the statement of this month is being worked on.
  const now = factoryNow();
  const end = new Date(now.getFullYear(), now.getDate() <= 10 ? now.getMonth() : now.getMonth() + 1, 0);
  return `${end.getFullYear()}-${String(end.getMonth() + 1).padStart(2, "0")}-${String(end.getDate()).padStart(2, "0")}`;
}

const rec: Reconciliation = {
  account: { id: 2, code: "COM-CUR", name: "Commercial Bank current" },
  period_end: lastMonthEnd(),
  locked_to: null,
  bank_balance: "18750.00",
  book_balance: "17250.00",
  unpresented_total: "-1500.00",
  not_in_books_total: "0.00",
  difference: "0.00",
  unpresented: [],
  lines: [
    {
      id: 7,
      date: "2026-10-08",
      description: "CHQ 000100",
      reference: "",
      money_out: "1000.00",
      money_in: "0.00",
      balance: "19000.00",
      match: null,
      suggestion: {
        entry: { id: 31, number: "JE-31" },
        date: "2026-10-06",
        narration: "Cheque 000100",
        source_type: "supplier_payment",
        source_id: "PY26100001",
        amount: "-1000.00",
        reference_found: true,
      },
      coding: null,
    },
  ],
  done: [],
};

test("the accountant accepts a suggested match", async () => {
  const calls = mockApi({
    "GET /api/v1/payments/accounts/": {
      body: [
        { id: 2, code: "COM-CUR", name: "Commercial Bank current", kind: "current", currency: "LKR", has_ledger: true, next_cheque: null },
      ],
    },
    [`GET /api/v1/reconciliation/?account=2&period_end=${lastMonthEnd()}`]: { body: rec },
    "GET /api/v1/bank-rules/": { body: [] },
    "GET /api/v1/chart-of-accounts/": { body: [] },
    "POST /api/v1/reconciliation/match/": { body: { ok: true } },
  });
  renderAt("/reconciliation", <ReconciliationPage />);
  await screen.findByRole("option", { name: "COM-CUR Commercial Bank current" });
  fireEvent.change(screen.getByLabelText("Bank account"), { target: { value: "2" } });
  const table = await screen.findByRole("table", { name: "Statement lines" });
  fireEvent.click(within(table).getByRole("button", { name: "Accept" }));
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith(
      "/api/v1/reconciliation/match/",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ line: 7, entry: 31 }) }),
    ),
  );
});

test("asks before finishing and locking the month; No sends nothing (testing T49)", async () => {
  const calls = mockApi({
    "GET /api/v1/payments/accounts/": {
      body: [
        { id: 2, code: "COM-CUR", name: "Commercial Bank current", kind: "current", currency: "LKR", has_ledger: true, next_cheque: null },
      ],
    },
    [`GET /api/v1/reconciliation/?account=2&period_end=${lastMonthEnd()}`]: { body: rec },
    "GET /api/v1/bank-rules/": { body: [] },
    "GET /api/v1/chart-of-accounts/": { body: [] },
  });
  renderAt("/reconciliation", <ReconciliationPage />, "/reconciliation", { ask: true });
  await screen.findByRole("option", { name: "COM-CUR Commercial Bank current" });
  fireEvent.change(screen.getByLabelText("Bank account"), { target: { value: "2" } });
  fireEvent.click(await screen.findByRole("button", { name: "Finish and lock the month" }));
  const dialog = await screen.findByRole("alertdialog", {
    name: `Finish the reconciliation to ${lastMonthEnd()}? The month is then locked.`,
  });
  fireEvent.click(within(dialog).getByRole("button", { name: "No, go back" }));
  expect(calls).not.toHaveBeenCalledWith("/api/v1/reconciliation/finish/", expect.anything());
});

// Retest 20-21 Dec 2026: the month could be locked with no statement imported.
test.each([
  [{ bank_balance: null, difference: null }, "Import the bank statement up to this date before finishing the month."],
  [{ difference: "120.00" }, "The difference must be nil before finishing the month; it is 120.00."],
  [{ not_in_books_total: "-250.00" }, "Match or post every statement line before finishing the month."],
])("the month cannot be finished until it is reconciled (%o)", async (change, why) => {
  mockApi({
    "GET /api/v1/payments/accounts/": {
      body: [
        { id: 2, code: "COM-CUR", name: "Commercial Bank current", kind: "current", currency: "LKR", has_ledger: true, next_cheque: null },
      ],
    },
    [`GET /api/v1/reconciliation/?account=2&period_end=${lastMonthEnd()}`]: { body: { ...rec, ...change } },
    "GET /api/v1/bank-rules/": { body: [] },
    "GET /api/v1/chart-of-accounts/": { body: [] },
  });
  renderAt("/reconciliation", <ReconciliationPage />);
  await screen.findByRole("option", { name: "COM-CUR Commercial Bank current" });
  fireEvent.change(screen.getByLabelText("Bank account"), { target: { value: "2" } });
  expect(await screen.findByText(why)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Finish and lock the month" })).toBeDisabled();
});

test("the reconciliation report downloads, earlier ones reopen, and later changes are flagged", async () => {
  const done = { period_end: "2026-09-30", bank_balance: "15000.00", done_by: "Accountant", done_at: "2026-10-04T11:00:00+05:30" };
  const later = { entry: { id: 50, number: "JE-50" }, date: "2026-09-29", narration: "Bank charge", posted_at: "2026-10-12T09:30:00+05:30", amount: "-250.00" };
  const calls = mockApi({
    "GET /api/v1/payments/accounts/": {
      body: [{ id: 2, code: "COM-CUR", name: "Commercial Bank current", kind: "current", currency: "LKR", has_ledger: true, next_cheque: null }],
    },
    [`GET /api/v1/reconciliation/?account=2&period_end=${lastMonthEnd()}`]: { body: { ...rec, done: [done] } },
    "GET /api/v1/reconciliation/?account=2&period_end=2026-09-30": { body: { ...rec, period_end: "2026-09-30", done: [done], changed_after: [later] } },
    "GET /api/v1/bank-rules/": { body: [] },
    "GET /api/v1/chart-of-accounts/": { body: [] },
  });
  renderAt("/reconciliation", <ReconciliationPage />);
  await screen.findByRole("option", { name: "COM-CUR Commercial Bank current" });
  fireEvent.change(screen.getByLabelText("Bank account"), { target: { value: "2" } });
  const previous = await screen.findByRole("table", { name: "Earlier reconciliations" });
  expect(within(previous).getByRole("link", { name: "PDF" }).getAttribute("href")).toContain("/reconciliation/?account=2&period_end=2026-09-30&export=pdf");
  fireEvent.click(within(previous).getByRole("button", { name: "2026-09-30" }));
  await waitFor(() => expect(calls).toHaveBeenCalledWith("/api/v1/reconciliation/?account=2&period_end=2026-09-30", expect.anything()));
  const flagged = await screen.findByRole("region", { name: "Changed after the month was reconciled" });
  expect(within(flagged).getByText(/JE-50/)).toBeInTheDocument();
});
