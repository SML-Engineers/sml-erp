import { fireEvent, screen, waitFor, within } from "@testing-library/react";

import type { CostingPage, DrawingAnalysis } from "../api/quotations";
import { mockApi, renderAt } from "../test-utils";
import QuotationCostingPage from "./QuotationCostingPage";

// Workshop quotations from drawings (owner, 24 Dec 2026).

const page: CostingPage = {
  quotation_id: 12,
  number: "QL26122401",
  revision: 0,
  division: "WS",
  currency: "LKR",
  exchange_rate: "1.000000",
  quote_date: "2026-12-24",
  can_edit: true,
  default_method: "machining",
  defaults: { overhead_pct: "15.00", margin_pct: "20.00", setup_rate: "1500.00" },
  materials: [],
  machines: [
    { id: 5, code: "C-LAT-01", name: "CNC lathe", rate: "3000.00" },
    { id: 6, code: "M-MIL-01", name: "Milling 1", rate: "2400.00" },
  ],
  labour_roles: [{ id: 8, code: "FIT", name: "Fitter", rate: "1000.00" }],
  drawing_analysis: true,
  lines: [
    {
      line_no: 1,
      description: "Shaft",
      drawing_no: "UL-1",
      quantity: "10.000",
      unit: "pcs",
      unit_price: "3000.00",
      is_tooling: false,
      costing: null,
      results: null,
    },
  ],
};

const done: DrawingAnalysis = {
  id: 3,
  line_no: 1,
  status: "done",
  error: "",
  files: ["UL-1.pdf"],
  skipped: [{ file: "UL-1.dwg", reason: "Claude cannot read DWG or DXF drawings." }],
  instructions: "",
  result: {
    summary: "Turn from bar, then mill two flats.",
    part: { description: "Stepped shaft", material: "EN8", overall_size: "dia 48 x 100", critical_features: "dia 25 h7" },
    operations: [
      { machine: { id: 5, code: "C-LAT-01", name: "CNC lathe" }, description: "Face and turn", setup_hours: "1.50", minutes: "14.000", reason: "" },
      { machine: { id: 6, code: "M-MIL-01", name: "Milling 1" }, description: "Mill flats", setup_hours: "0.50", minutes: "6.250", reason: "" },
    ],
    setup_hours: "2.00",
    labour: [{ role: { id: 8, code: "FIT", name: "Fitter" }, description: "Deburr", hours: "0.200", per_order: false }],
    materials: [
      { description: "EN8 EN8 steel bar", specification: "Round bar, 55 mm, 33 mm long per piece", quantity: "0.615", unit: "kg", unit_cost: "", reference_cost: "450.00", per_order: false, note: "Enter the price from the supplier's quotation for this enquiry. For reference, Costing rates has LKR 450.00 per kg for EN8 (not a supplier quotation for this enquiry)." },
      { description: "MS pin bar dia 4", specification: "Round bar", quantity: "0.004", unit: "kg", unit_cost: "", per_order: false, note: "No matching material in Costing rates: enter the unit cost." },
    ],
    labour_without_role: ["Weld the pin to the head: about 3 min per piece"],
    assumptions: ["Tolerances not shown are ±0.1 mm."],
    questions: ["Is heat treatment needed?"],
    warnings: [],
  },
  requested_by: "Sales",
  requested_at: "2026-12-24T17:43:00Z",
  finished_at: "2026-12-24T17:44:00Z",
  model: "claude-opus-5-6",
  input_tokens: 1200,
  output_tokens: 800,
};

test("Claude's proposal from the drawing goes into the form, to be checked and saved", async () => {
  const calls = mockApi({
    "GET /api/v1/quotations/12/costing/": { body: page },
    "GET /api/v1/quotations/12/costing/1/drawing-analysis/": { body: { configured: true, analysis: null } },
    "POST /api/v1/quotations/12/costing/1/drawing-analysis/": { body: { configured: true, analysis: done } },
    "PUT /api/v1/quotations/12/costing/1/": { body: page },
  });
  renderAt("/quotations/12/costing", <QuotationCostingPage />, "/quotations/:id/costing");
  const panel = await screen.findByRole("region", { name: "Suggest from drawing (Claude)" });
  expect(within(panel).getByText(/sent to Anthropic/)).toBeInTheDocument();
  fireEvent.change(within(panel).getByLabelText("Notes for Claude (optional)"), { target: { value: "Customer supplies the bar" } });
  fireEvent.click(within(panel).getByRole("button", { name: "Read the drawing" }));

  expect(await within(panel).findByText("Turn from bar, then mill two flats.")).toBeInTheDocument();
  expect(within(panel).getByText(/Not read: UL-1.dwg/)).toBeInTheDocument();
  // Sri Lanka time, not UTC.
  expect(within(panel).getByText(/Asked by Sales, 2026-12-24 23:13 · Model: Claude Opus 5.6/)).toBeInTheDocument();
  expect(within(panel).getByText("Is heat treatment needed?")).toBeInTheDocument();
  expect(within(panel).getByText(/C-LAT-01: Face and turn – setup 1.5 h, 14 min per piece/)).toBeInTheDocument();
  const [, asked] = calls.mock.calls.find(([url, init]) => url === "/api/v1/quotations/12/costing/1/drawing-analysis/" && init?.method === "POST")!;
  expect(JSON.parse(String(asked!.body))).toEqual({ instructions: "Customer supplies the bar", control: "any", sections: [] });

  fireEvent.click(within(panel).getByRole("button", { name: "Use these in the costing" }));
  expect(within(panel).getByText(/Check every figure/)).toBeInTheDocument();
  const form = screen.getByRole("form", { name: "Costing of line 1" });
  expect(within(form).getByLabelText("Minutes per piece, operation 2")).toHaveValue("6.250");
  expect(within(form).getByLabelText("Hours of labour 1")).toHaveValue("0.200");
  expect(within(form).getByLabelText("Setup hours (whole order)")).toHaveValue("2.00");
  // Material (owner, 25 Dec 2026): the maker enters this enquiry's supplier price; Costing
  // rates is only a reference.
  expect(within(form).getByLabelText("Unit cost of item 1")).toHaveValue("");
  expect(within(form).getByText(/EN8 EN8 steel bar: .*not a supplier quotation for this enquiry/)).toBeInTheDocument();
  expect(within(form).getByLabelText("Unit cost of item 2")).toHaveValue("");
  fireEvent.change(within(form).getByLabelText("Unit cost of item 1"), { target: { value: "465" } });
  expect(within(form).getByText(/MS pin bar dia 4: No matching material/)).toBeInTheDocument();
  // Work with no labour role is named next to Labour.
  const labour = within(form).getByRole("group", { name: "Labour of line 1" });
  expect(within(labour).getByText("Weld the pin to the head: about 3 min per piece")).toBeInTheDocument();
  fireEvent.change(within(form).getByLabelText("Unit cost of item 2"), { target: { value: "500" } });
  // The person can still change a figure before saving.
  fireEvent.change(within(form).getByLabelText("Minutes per piece, operation 1"), { target: { value: "16" } });
  fireEvent.click(within(form).getByRole("button", { name: "Save costing" }));
  await waitFor(() => expect(calls).toHaveBeenCalledWith("/api/v1/quotations/12/costing/1/", expect.objectContaining({ method: "PUT" })));
  const [, init] = calls.mock.calls.find(([url]) => url === "/api/v1/quotations/12/costing/1/")!;
  expect(JSON.parse(String(init!.body))).toMatchObject({
    operations: [
      { machine: 5, minutes: "16", description: "Face and turn" },
      { machine: 6, minutes: "6.250", description: "Mill flats" },
    ],
    labour: [{ role: 8, hours: "0.200", description: "Deburr", per_order: false }],
    setup_hours: "2.00",
    material_items: [
      { description: "EN8 EN8 steel bar", quantity: "0.615", unit: "kg", unit_cost: "465" },
      { description: "MS pin bar dia 4", quantity: "0.004", unit: "kg", unit_cost: "500" },
    ],
  });
});

test("without a Claude key the panel says so and asks nothing", async () => {
  mockApi({ "GET /api/v1/quotations/12/costing/": { body: { ...page, drawing_analysis: false } } });
  renderAt("/quotations/12/costing", <QuotationCostingPage />, "/quotations/:id/costing");
  const panel = await screen.findByRole("region", { name: "Suggest from drawing (Claude)" });
  expect(within(panel).getByText(/not set up on this server/)).toBeInTheDocument();
  expect(within(panel).queryByRole("button", { name: "Read the drawing" })).not.toBeInTheDocument();
});

test("the material list is loaded from Excel and labour is typed, then saved with the costing", async () => {
  const calls = mockApi({
    "GET /api/v1/quotations/12/costing/": { body: { ...page, drawing_analysis: false } },
    "POST /api/v1/quotations/12/costing/1/material-list/": {
      body: {
        line_no: 1,
        items: [
          { description: "MS round bar EN8", specification: "Dia 60", quantity: "1.500", unit: "kg", unit_cost: "450.00", per_order: false },
          { description: "Plate cutting", specification: "", quantity: "1.000", unit: "lot", unit_cost: "5000.00", per_order: true },
        ],
      },
    },
    "PUT /api/v1/quotations/12/costing/1/": { body: page },
  });
  renderAt("/quotations/12/costing", <QuotationCostingPage />, "/quotations/:id/costing");
  const form = await screen.findByRole("form", { name: "Costing of line 1" });
  const items = within(form).getByRole("group", { name: "Material items of line 1" });
  expect(within(items).getByRole("link", { name: "Download the Excel template" })).toHaveAttribute(
    "href",
    "/api/v1/quotations/costing/material-template/",
  );
  const file = new File(["xlsx"], "job-45.xlsx");
  const chooser = within(items).getByLabelText("Load from Excel");
  expect(chooser).toBeVisible();
  fireEvent.change(chooser, { target: { files: [file] } });
  expect(await within(items).findByText(/2 items loaded from job-45.xlsx/)).toBeInTheDocument();
  expect(within(items).getByLabelText("Unit cost of item 2")).toHaveValue("5000.00");

  const labour = within(form).getByRole("group", { name: "Labour of line 1" });
  fireEvent.click(within(labour).getByRole("button", { name: "Add labour" }));
  fireEvent.change(within(labour).getByLabelText("Labour 1"), { target: { value: "8" } });
  fireEvent.change(within(labour).getByLabelText("Hours of labour 1"), { target: { value: "1.5" } });
  fireEvent.click(within(form).getByRole("button", { name: "Save costing" }));

  await waitFor(() => expect(calls).toHaveBeenCalledWith("/api/v1/quotations/12/costing/1/", expect.objectContaining({ method: "PUT" })));
  const [, init] = calls.mock.calls.find(([url]) => url === "/api/v1/quotations/12/costing/1/")!;
  const sent = JSON.parse(String(init!.body));
  expect(sent.material_items).toHaveLength(2);
  expect(sent.material_items[1]).toMatchObject({ description: "Plate cutting", per_order: true });
  expect(sent.labour).toEqual([{ role: 8, hours: "1.5", description: "", per_order: false }]);
});

test("an item is priced from the supplier's quotation for this enquiry, as a total for the order", async () => {
  const withFile = { ...page, drawing_analysis: false, suppliers: ["Lanka Steel"], supplier_files: [] };
  const calls = mockApi({
    "GET /api/v1/quotations/12/costing/": { body: withFile },
    "POST /api/v1/quotations/12/files/": {
      status: 201,
      body: { files: [{ id: 31, line_no: null, file_name: "Q-882.pdf", content_type: "application/pdf", size: 900, uploaded_at: "", is_supplier_quote: true }] },
    },
    "PUT /api/v1/quotations/12/costing/1/": { body: page },
  });
  renderAt("/quotations/12/costing", <QuotationCostingPage />, "/quotations/:id/costing");
  const form = await screen.findByRole("form", { name: "Costing of line 1" });
  const items = within(form).getByRole("group", { name: "Material items of line 1" });
  fireEvent.click(within(items).getByRole("button", { name: "Add item" }));
  fireEvent.change(within(items).getByLabelText("Item 1"), { target: { value: "MS plate 10 mm" } });
  fireEvent.change(within(items).getByLabelText("Price basis of item 1"), { target: { value: "total" } });
  fireEvent.change(within(items).getByLabelText("Total for the order of item 1"), { target: { value: "18500" } });
  // A supplier not in the list yet is typed.
  fireEvent.change(within(items).getByLabelText("Supplier of item 1"), { target: { value: "Colombo Metals" } });
  fireEvent.change(within(items).getByLabelText("Supplier's quotation no."), { target: { value: "Q-882" } });
  fireEvent.change(within(items).getByLabelText("Attach the supplier's quotation for item 1"), {
    target: { files: [new File(["%PDF"], "Q-882.pdf")] },
  });
  await waitFor(() => expect(calls).toHaveBeenCalledWith("/api/v1/quotations/12/files/", expect.objectContaining({ method: "POST" })));
  const [, upload] = calls.mock.calls.find(([url]) => url === "/api/v1/quotations/12/files/")!;
  expect((upload!.body as FormData).get("supplier_quote")).toBe("true");
  fireEvent.click(within(form).getByRole("button", { name: "Save costing" }));
  await waitFor(() => expect(calls).toHaveBeenCalledWith("/api/v1/quotations/12/costing/1/", expect.objectContaining({ method: "PUT" })));
  const [, init] = calls.mock.calls.find(([url]) => url === "/api/v1/quotations/12/costing/1/")!;
  expect(JSON.parse(String(init!.body)).material_items[0]).toMatchObject({
    description: "MS plate 10 mm",
    price_basis: "total",
    unit_cost: "18500",
    supplier_name: "Colombo Metals",
    supplier_ref: "Q-882",
    supplier_file: 31,
  });
});

test("the costing and offer can be downloaded as Excel", async () => {
  mockApi({ "GET /api/v1/quotations/12/costing/": { body: { ...page, can_edit: false } } });
  renderAt("/quotations/12/costing", <QuotationCostingPage />, "/quotations/:id/costing");
  const link = await screen.findByRole("link", { name: "Download costing and offer (Excel)" });
  expect(link).toHaveAttribute("href", "/api/v1/quotations/12/costing/excel/");
});

test("after the draft, Claude's readings stay on the costing page, the earlier ones too", async () => {
  const first = { ...done, id: 40, instructions: "First try", requested_at: "2026-12-24T10:00:00Z", result: { ...done.result!, summary: "An older plan." } };
  mockApi({
    "GET /api/v1/quotations/12/costing/": { body: { ...page, can_edit: false } },
    "GET /api/v1/quotations/12/costing/1/drawing-analysis/": {
      body: { configured: true, analysis: done, earlier: [first], original: { id: 9, label: "QL26120901 Rev 0" } },
    },
  });
  renderAt("/quotations/12/costing", <QuotationCostingPage />, "/quotations/:id/costing");
  const saved = await screen.findByRole("region", { name: "Claude's readings of the drawing" });
  expect(within(saved).getByText("Turn from bar, then mill two flats.")).toBeInTheDocument();
  expect(within(saved).getByText("Earlier reading (1)")).toBeInTheDocument();
  expect(within(saved).getByText(/2026-12-24 15:30 · Sales · First try/)).toBeInTheDocument();
  expect(within(saved).getByText("An older plan.")).toBeInTheDocument();
  expect(within(saved).getByRole("link", { name: "quotation QL26120901 Rev 0" })).toHaveAttribute("href", "/quotations/9/costing");
  // Read-only: nothing can be asked or loaded into the costing.
  expect(within(saved).queryByRole("button")).toBeNull();
});

test("the maker chooses the machines for the job, and the reading shows the choice", async () => {
  const sections = [
    { id: 1, name: "CNC EDM", category: "cnc" },
    { id: 2, name: "CNC Milling", category: "cnc" },
    { id: 3, name: "Manual Lathe", category: "manual" },
    { id: 4, name: "Old Shaper", category: "" },
  ];
  const chosen = { ...done, machine_choice: { control: "cnc", sections: [sections[0]] } };
  const calls = mockApi({
    "GET /api/v1/quotations/12/costing/": { body: page },
    "GET /api/v1/quotations/12/costing/1/drawing-analysis/": { body: { configured: true, analysis: null, sections } },
    "POST /api/v1/quotations/12/costing/1/drawing-analysis/": { body: { configured: true, analysis: chosen, sections } },
  });
  renderAt("/quotations/12/costing", <QuotationCostingPage />, "/quotations/:id/costing");
  const panel = await screen.findByRole("region", { name: "Suggest from drawing (Claude)" });
  const machines = await within(panel).findByRole("group", { name: "Machines for this job" });
  // Not guessed: a section with no CNC or manual setting is named, with where to set it.
  expect(within(machines).getByText(/Not set as CNC or manual.*Old Shaper/)).toBeInTheDocument();
  expect(within(machines).getByRole("link", { name: "Set them in Settings, Factory" })).toHaveAttribute("href", "/settings/factory");
  fireEvent.change(within(machines).getByLabelText("Use"), { target: { value: "cnc" } });
  // Only CNC types are offered once CNC only is chosen.
  expect(within(machines).queryByLabelText("Manual Lathe")).not.toBeInTheDocument();
  fireEvent.click(within(machines).getByLabelText("CNC EDM"));
  fireEvent.click(within(panel).getByRole("button", { name: "Read the drawing" }));

  expect(await within(panel).findByText("Machines chosen: CNC machines only: CNC EDM")).toBeInTheDocument();
  const [, asked] = calls.mock.calls.find(([url, init]) => url === "/api/v1/quotations/12/costing/1/drawing-analysis/" && init?.method === "POST")!;
  expect(JSON.parse(String(asked!.body))).toEqual({ instructions: "", control: "cnc", sections: [1] });
});
