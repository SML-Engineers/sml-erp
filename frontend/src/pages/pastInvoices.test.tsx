import { fireEvent, screen, waitFor, within } from "@testing-library/react";

import type { PastDetail, PastList } from "../api/pastInvoices";
import { mockApi, renderAt } from "../test-utils";
import PastInvoicesPage from "./PastInvoicesPage";

const period = {
  start: "2026-04-01",
  end: "2027-03-31",
  is_open: true,
  opened_by: "Director",
  opened_at: "2026-12-27T00:00:00Z",
  closed_by: null,
  closed_at: null,
};

const list = (extra: Partial<PastList> = {}): PastList => ({
  period,
  can_enter: true,
  can_record: true,
  invoices: [],
  numbering: [],
  ...extra,
});

const customer = { id: 4, code: "C0004", name: "Lanka Tiles PLC" };
const vat = { id: 1, code: "VAT-SSCL", name: "VAT and SSCL", description: "", use: "sales", is_active: true, in_use: true, has_rate_today: true, components: [] };

const draft: PastDetail = {
  id: 9,
  number: "26APR_W1_01",
  status: "draft",
  invoice_date: "2026-04-15",
  division: "WS",
  customer: { id: 4, name: "Lanka Tiles PLC" },
  customer_po: "",
  currency: "LKR",
  total_amount: "139487.43",
  printed_total: "139487.43",
  created_by: "Accountant",
  supply_date: "2026-04-15",
  notes: "",
  subtotal: "115750.00",
  discount_total: "0.00",
  tax_total: "23737.43",
  total_lkr: "139487.43",
  lines: [],
  taxes: [],
  form_warning: "",
  journal_entry: null,
  issued_by: null,
  issued_at: null,
  can_edit: true,
  can_record: true,
};

const api = (extra: Parameters<typeof mockApi>[0] = {}) => ({
  "GET /api/v1/past-invoices/": { body: list() },
  "GET /api/v1/divisions/": { body: [{ id: 3, code: "WS", name: "Workshop", division_type: "production" }] },
  "GET /api/v1/customers/": { body: [customer] },
  "GET /api/v1/taxes/": { body: { components: [], codes: [vat] } },
  ...extra,
});

test("an invoice is typed as printed, recorded, and the form is ready for the next one", async () => {
  const calls = mockApi(
    api({
      "POST /api/v1/past-invoices/": { body: draft, status: 201 },
      "POST /api/v1/past-invoices/9/record/": { body: { ...draft, status: "issued" } },
    }),
  );
  renderAt("/past-invoices", <PastInvoicesPage />);
  const form = await screen.findByRole("form", { name: "Type a past invoice" });
  await within(form).findByRole("option", { name: "WS Workshop" });
  fireEvent.change(within(form).getByLabelText("Division"), { target: { value: "WS" } });
  fireEvent.change(within(form).getByLabelText("Date of invoice"), { target: { value: "2026-04-15" } });
  fireEvent.change(within(form).getByLabelText("Invoice no. as printed"), { target: { value: "26apr_w1_01" } });
  fireEvent.change(within(form).getByRole("combobox", { name: "Customer" }), { target: { value: "lanka" } });
  fireEvent.mouseDown(await within(form).findByRole("option", { name: "C0004 Lanka Tiles PLC" }));
  fireEvent.change(within(form).getByLabelText("Line 1 description"), { target: { value: "Drive shaft, EN8" } });
  fireEvent.change(within(form).getByLabelText("Line 1 quantity"), { target: { value: "50" } });
  fireEvent.change(within(form).getByLabelText("Line 1 rate"), { target: { value: "2315" } });
  await within(form).findByRole("option", { name: "VAT-SSCL" });
  fireEvent.change(within(form).getByLabelText("Line 1 tax code"), { target: { value: "VAT-SSCL" } });
  fireEvent.change(within(form).getByLabelText("Total printed on the invoice"), { target: { value: "139,487.43" } });
  fireEvent.click(within(form).getByRole("button", { name: "Save and record" }));

  expect(await within(form).findByText(/Recorded 26APR_W1_01/)).toBeInTheDocument();
  expect(calls).toHaveBeenCalledWith(
    "/api/v1/past-invoices/",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({
        division: "WS",
        customer: 4,
        number: "26APR_W1_01",
        invoice_date: "2026-04-15",
        customer_po: "",
        printed_total: "139,487.43",
        lines: [{ description: "Drive shaft, EN8", quantity: "50", rate: "2315", discount: "", tax_code: "VAT-SSCL", tooling: false }],
      }),
    }),
  );
  expect(calls).toHaveBeenCalledWith("/api/v1/past-invoices/9/record/", expect.objectContaining({ method: "POST" }));
  // Ready for the next: number and total empty, division, date and tax code kept.
  expect(within(form).getByLabelText("Invoice no. as printed")).toHaveValue("");
  expect(within(form).getByLabelText("Total printed on the invoice")).toHaveValue("");
  expect(within(form).getByLabelText("Division")).toHaveValue("WS");
  expect(within(form).getByLabelText("Date of invoice")).toHaveValue("2026-04-15");
  expect(within(form).getByLabelText("Line 1 tax code")).toHaveValue("VAT-SSCL");
});

test("a refused total stays on screen with the reason", async () => {
  mockApi(
    api({
      "POST /api/v1/past-invoices/": { body: draft, status: 201 },
      "POST /api/v1/past-invoices/9/record/": {
        status: 400,
        body: { detail: "The lines and taxes add up to 139,487.43, but the total printed on the invoice is 139,487.34." },
      },
    }),
  );
  renderAt("/past-invoices", <PastInvoicesPage />);
  const form = await screen.findByRole("form", { name: "Type a past invoice" });
  fireEvent.submit(form);
  expect(await within(form).findByRole("alert")).toHaveTextContent("printed on the invoice is 139,487.34");
});

test("missing running numbers are listed for each month", async () => {
  mockApi(
    api({
      "GET /api/v1/past-invoices/": {
        body: list({
          numbering: [
            { division: "WS", month: "2026-04", count: 2, total: "278974.86", first: 1, last: 4, missing: ["02", "03"], missing_count: 2, other: [] },
          ],
        }),
      },
    }),
  );
  renderAt("/past-invoices", <PastInvoicesPage />);
  const table = await screen.findByRole("table", { name: "Numbers recorded by month" });
  expect(within(table).getByText("02, 03")).toBeInTheDocument();
});

test("nothing can be typed before the Director opens the catch-up period", async () => {
  mockApi(api({ "GET /api/v1/past-invoices/": { body: list({ period: null }) } }));
  renderAt("/past-invoices", <PastInvoicesPage />);
  expect(await screen.findByText(/has not been opened yet/)).toBeInTheDocument();
  expect(screen.queryByRole("form", { name: "Type a past invoice" })).not.toBeInTheDocument();
});

test("without the right to issue invoices only a draft is saved", async () => {
  mockApi(api({ "GET /api/v1/past-invoices/": { body: list({ can_record: false }) } }));
  renderAt("/past-invoices", <PastInvoicesPage />);
  const form = await screen.findByRole("form", { name: "Type a past invoice" });
  await waitFor(() => expect(within(form).getByRole("button", { name: "Save as draft" })).toBeInTheDocument());
  expect(within(form).queryByRole("button", { name: "Save and record" })).not.toBeInTheDocument();
});
