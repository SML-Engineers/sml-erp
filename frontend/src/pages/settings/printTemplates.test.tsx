import { fireEvent, screen, waitFor, within } from "@testing-library/react";

import type { LayoutBlock, TemplatePage } from "../../api/printTemplates";
import { mockApi, renderAt } from "../../test-utils";
import PrintTemplatesPage, { fit } from "./PrintTemplatesPage";

// jsdom has no PointerEvent: a MouseEvent carries the pointer's position just the same.
if (!("PointerEvent" in window))
  Object.assign(window, { PointerEvent: class extends MouseEvent {} });

const block = (
  key: string,
  x: number,
  y: number,
  w: number,
  h: number,
): LayoutBlock => ({ key, x, y, w, h, size: 9, align: "left" });

const STANDARD = {
  blocks: [
    block("letterhead", 0, 0, 182, 24),
    block("customer", 0, 27, 109, 32),
    block("lines", 0, 62, 182, 110),
    block("slogan", 0, 241, 182, 8),
  ],
};

const page = (extra: Partial<TemplatePage> = {}): TemplatePage => ({
  document: "delivery_note",
  label: "Delivery note",
  page: { width: 182, height: 269 },
  blocks: [
    {
      key: "letterhead",
      label: "Letterhead (logo, name, address)",
      may_hide: true,
    },
    {
      key: "customer",
      label: "Customer and delivery address",
      may_hide: false,
    },
    { key: "lines", label: "Items table", may_hide: false },
    { key: "slogan", label: "Slogan", may_hide: true },
  ],
  table: "lines",
  standard: STANDARD,
  layout: STANDARD,
  version: 2,
  history: [
    {
      version: 2,
      note: "Logo smaller",
      by: "Nimal Director",
      at: "2026-11-14T04:30:00Z",
    },
    { version: 1, note: "", by: "Admin", at: "2026-11-13T04:30:00Z" },
  ],
  can_edit: true,
  ...extra,
});

const LIST = {
  "GET /api/v1/print-templates/": {
    body: {
      documents: [
        { document: "delivery_note", label: "Delivery note", version: 2 },
      ],
      can_edit: true,
    },
  },
};
const URL_ = "/api/v1/print-templates/delivery_note/";

const sentLayout = (calls: ReturnType<typeof mockApi>) => {
  const [, init] = calls.mock.calls.find(
    ([url, i]) => url === URL_ && i?.method === "POST",
  )!;
  return JSON.parse(String(init!.body));
};

test("a block is kept inside the page and at its smallest size", () => {
  const size = { width: 182, height: 269 };
  expect(fit(block("x", 170, -3, 30, 2), size)).toMatchObject({
    x: 152,
    y: 0,
    w: 30,
    h: 4,
  });
  expect(fit(block("x", 10.4, 10.6, 300, 10), size)).toMatchObject({
    x: 0,
    y: 11,
    w: 182,
  });
});

test("the Director moves a block with the arrow keys and saves a new version with a note", async () => {
  const calls = mockApi({
    ...LIST,
    [`GET ${URL_}`]: { body: page() },
    [`POST ${URL_}`]: { body: page({ version: 3 }) },
  });
  renderAt("/settings/printed-documents", <PrintTemplatesPage />);
  const customer = await screen.findByRole("button", {
    name: "Customer and delivery address",
  });
  expect(
    screen.getByRole("heading", { name: "Delivery note · Version 2" }),
  ).toBeInTheDocument();
  const save = screen.getByRole("button", { name: "Save as new version" });
  expect(save).toBeDisabled();
  fireEvent.focus(customer);
  fireEvent.keyDown(customer, { key: "ArrowRight" });
  fireEvent.keyDown(customer, { key: "ArrowDown" });
  fireEvent.keyDown(customer, { key: "ArrowRight", shiftKey: true });
  const form = screen.getByRole("form", {
    name: "Customer and delivery address",
  });
  expect(within(form).getByLabelText("Left (mm)")).toHaveValue(1);
  expect(within(form).getByLabelText("Top (mm)")).toHaveValue(28);
  expect(within(form).getByLabelText("Width (mm)")).toHaveValue(110);
  // The customer block must stay: it has no "leave off" box.
  expect(
    within(form).queryByLabelText("Leave this off the document"),
  ).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("What changed (optional)"), {
    target: { value: "Address lower" },
  });
  fireEvent.click(save);
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith(
      URL_,
      expect.objectContaining({ method: "POST" }),
    ),
  );
  const body = sentLayout(calls);
  expect(body.note).toBe("Address lower");
  expect(
    body.layout.blocks.find((b: LayoutBlock) => b.key === "customer"),
  ).toMatchObject({ x: 1, y: 28, w: 110, h: 32 });
});

test("a block is dragged with the mouse or a finger, in millimetres of the page", async () => {
  const calls = mockApi({
    ...LIST,
    [`GET ${URL_}`]: { body: page() },
    [`POST ${URL_}`]: { body: page({ version: 3 }) },
  });
  renderAt("/settings/printed-documents", <PrintTemplatesPage />);
  const slogan = await screen.findByRole("button", { name: "Slogan" });
  const sheet = slogan.parentElement!;
  // Drawn 364 px wide: 2 px for each millimetre.
  sheet.getBoundingClientRect = () => ({
    width: 364,
    height: 538,
    left: 0,
    top: 0,
    right: 364,
    bottom: 538,
    x: 0,
    y: 0,
    toJSON: () => ({}),
  });
  fireEvent.pointerDown(slogan, { clientX: 100, clientY: 500, pointerId: 1 });
  fireEvent.pointerMove(sheet, { clientX: 100, clientY: 460, pointerId: 1 });
  fireEvent.pointerUp(sheet, { pointerId: 1 });
  expect(
    within(screen.getByRole("form", { name: "Slogan" })).getByLabelText(
      "Top (mm)",
    ),
  ).toHaveValue(221);
  fireEvent.click(screen.getByRole("button", { name: "Save as new version" }));
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith(
      URL_,
      expect.objectContaining({ method: "POST" }),
    ),
  );
  expect(
    sentLayout(calls).layout.blocks.find(
      (b: LayoutBlock) => b.key === "slogan",
    ),
  ).toMatchObject({ y: 221, x: 0 });
});

test("the Director leaves the slogan off and adds own text", async () => {
  const calls = mockApi({
    ...LIST,
    [`GET ${URL_}`]: { body: page() },
    [`POST ${URL_}`]: { body: page({ version: 3 }) },
  });
  renderAt("/settings/printed-documents", <PrintTemplatesPage />);
  fireEvent.focus(await screen.findByRole("button", { name: "Slogan" }));
  fireEvent.click(screen.getByLabelText("Leave this off the document"));
  fireEvent.click(screen.getByRole("button", { name: "Add a text block" }));
  const form = screen.getByRole("form", { name: "Your text" });
  fireEvent.change(within(form).getByLabelText("Text"), {
    target: { value: "Goods once sold are not returnable" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save as new version" }));
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith(
      URL_,
      expect.objectContaining({ method: "POST" }),
    ),
  );
  const blocks = sentLayout(calls).layout.blocks as LayoutBlock[];
  expect(blocks.find((b) => b.key === "slogan")?.hidden).toBe(true);
  expect(blocks.find((b) => b.key === "text-1")).toMatchObject({
    text: "Goods once sold are not returnable",
    w: 60,
    h: 10,
  });
});

test("an old version is brought back from the history", async () => {
  const calls = mockApi({
    ...LIST,
    [`GET ${URL_}`]: { body: page() },
    [`POST ${URL_}`]: { body: page({ version: 3 }) },
  });
  renderAt("/settings/printed-documents", <PrintTemplatesPage />);
  const history = await screen.findByRole("region", { name: "History" });
  const rows = within(history).getAllByRole("row");
  // The version in use has no button.
  expect(within(rows[1]).queryByRole("button")).not.toBeInTheDocument();
  fireEvent.click(within(rows[2]).getByRole("button", { name: "Bring back" }));
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith(
      URL_,
      expect.objectContaining({ method: "POST" }),
    ),
  );
  expect(sentLayout(calls)).toEqual({ restore: 1 });
});

test("the preview shows the server's reason when it cannot print", async () => {
  mockApi({
    ...LIST,
    [`GET ${URL_}`]: { body: page() },
    [`POST ${URL_}preview/`]: {
      status: 400,
      body: {
        detail:
          "Make a delivery note first: the preview prints the latest one.",
      },
    },
  });
  renderAt("/settings/printed-documents", <PrintTemplatesPage />);
  fireEvent.click(await screen.findByRole("button", { name: "Preview" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Make a delivery note first",
  );
});

test("other users see the layout and its history but cannot change it", async () => {
  mockApi({ ...LIST, [`GET ${URL_}`]: { body: page({ can_edit: false }) } });
  renderAt("/settings/printed-documents", <PrintTemplatesPage />);
  expect(
    await screen.findByText(
      /Only the Admin and the Director change the layout/,
    ),
  ).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Save as new version" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Preview" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Add a text block" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Bring back" }),
  ).not.toBeInTheDocument();
  fireEvent.focus(screen.getByRole("button", { name: "Slogan" }));
  expect(
    within(screen.getByRole("form", { name: "Slogan" })).getByLabelText(
      "Top (mm)",
    ),
  ).toBeDisabled();
});

const MAIN = {
  id: 1,
  name: "Main",
  is_default: true,
  archived: false,
  version: 2,
};
const EXPORT = {
  id: 7,
  name: "Export",
  is_default: false,
  archived: false,
  version: 1,
};
const named = (design = MAIN, extra: Partial<TemplatePage> = {}) =>
  page({ design, designs: [MAIN, EXPORT], ...extra });

test("the Director makes a new template from the default, and it opens for changes", async () => {
  const calls = mockApi({
    ...LIST,
    [`GET ${URL_}`]: { body: named() },
    [`POST ${URL_}designs/`]: {
      status: 201,
      body: named({ ...EXPORT, id: 8, name: "Export LKR" }, { version: 1 }),
    },
    [`GET ${URL_}?design=8`]: {
      body: named({ ...EXPORT, id: 8, name: "Export LKR" }, { version: 1 }),
    },
  });
  renderAt("/settings/printed-documents", <PrintTemplatesPage />);
  const templates = await screen.findByRole("region", { name: "Templates" });
  expect(
    within(templates).getByText(/default template: documents print with it/),
  ).toBeInTheDocument();
  // The default can be neither made default again nor deleted.
  expect(
    within(templates).queryByRole("button", { name: "Delete" }),
  ).not.toBeInTheDocument();
  fireEvent.click(
    within(templates).getByRole("button", {
      name: "New template from this one",
    }),
  );
  const form = within(templates).getByRole("form", {
    name: "New template from this one",
  });
  expect(within(form).getByLabelText("Template name")).toHaveValue(
    "Copy of Main",
  );
  fireEvent.change(within(form).getByLabelText("Template name"), {
    target: { value: "Export LKR" },
  });
  fireEvent.click(
    within(form).getByRole("button", { name: "Make the template" }),
  );
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith(
      `${URL_}designs/`,
      expect.objectContaining({ method: "POST" }),
    ),
  );
  const [, init] = calls.mock.calls.find(([url]) => url === `${URL_}designs/`)!;
  expect(JSON.parse(String(init!.body))).toEqual({
    name: "Export LKR",
    copy_from: 1,
  });
});

test("another template is made the default or deleted, and its changes are saved to it", async () => {
  const calls = mockApi({
    ...LIST,
    [`GET ${URL_}`]: { body: named() },
    [`GET ${URL_}?design=7`]: { body: named(EXPORT) },
    [`POST ${URL_}designs/7/`]: {
      body: named({ ...EXPORT, is_default: true }),
    },
    [`POST ${URL_}`]: { body: named(EXPORT, { version: 3 }) },
  });
  renderAt("/settings/printed-documents", <PrintTemplatesPage />);
  fireEvent.change(await screen.findByLabelText("Template"), {
    target: { value: "7" },
  });
  const templates = await screen.findByRole("region", { name: "Templates" });
  await within(templates).findByText(
    /can pick this template instead of the default/,
  );
  fireEvent.focus(screen.getByRole("button", { name: "Slogan" }));
  fireEvent.keyDown(screen.getByRole("button", { name: "Slogan" }), {
    key: "ArrowUp",
  });
  fireEvent.click(screen.getByRole("button", { name: "Save as new version" }));
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith(
      URL_,
      expect.objectContaining({ method: "POST" }),
    ),
  );
  expect(sentLayout(calls).design).toBe(7);
  fireEvent.click(
    within(templates).getByRole("button", { name: "Make default" }),
  );
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith(
      `${URL_}designs/7/`,
      expect.objectContaining({ method: "POST" }),
    ),
  );
  const [, init] = calls.mock.calls.find(
    ([url]) => url === `${URL_}designs/7/`,
  )!;
  expect(JSON.parse(String(init!.body))).toEqual({ action: "make_default" });
});

test("a deleted template can only be looked at or brought back", async () => {
  mockApi({
    ...LIST,
    [`GET ${URL_}`]: { body: named({ ...EXPORT, archived: true }) },
  });
  renderAt("/settings/printed-documents", <PrintTemplatesPage />);
  const templates = await screen.findByRole("region", { name: "Templates" });
  expect(
    within(templates).getByRole("button", { name: "Bring this template back" }),
  ).toBeInTheDocument();
  expect(
    within(templates).queryByRole("button", { name: "Rename" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Save as new version" }),
  ).not.toBeInTheDocument();
  fireEvent.focus(screen.getByRole("button", { name: "Slogan" }));
  expect(
    within(screen.getByRole("form", { name: "Slogan" })).getByLabelText(
      "Top (mm)",
    ),
  ).toBeDisabled();
});

test("each part shows what it prints, a part too small says so, and the table's height is chosen", async () => {
  const p = (text: string, size = 9) => ({
    t: "p",
    text,
    size,
    leading: size * 1.25,
    bold: false,
    align: "left",
    colour: null,
    before: 0,
    after: 0,
  });
  const contents = {
    sample: "Delivery note DN26122501",
    blocks: {
      letterhead: { items: [p("SML ENGINEERS", 15)], needed: 8 },
      customer: { items: [p("Unilever Sri Lanka")], needed: 40 },
      lines: {
        items: [
          {
            t: "table",
            cols: [20, 162],
            width: 182,
            rows: [
              [
                { items: [p("No.")], b: [0.6, 0, 0.6, 0.6] },
                { items: [p("Cap, PP, white")], b: [0.6, 0.6, 0.6, 0] },
              ],
            ],
          },
        ],
        needed: 12,
      },
      slogan: { items: [p("EXCELLENCE THROUGH EXPERTISE")], needed: 4 },
    },
  };
  const calls = mockApi({
    ...LIST,
    [`GET ${URL_}`]: { body: named() },
    [`POST ${URL_}contents/`]: { body: contents },
    [`POST ${URL_}`]: { body: named(MAIN, { version: 3 }) },
  });
  renderAt("/settings/printed-documents", <PrintTemplatesPage />);
  expect(await screen.findByText("Unilever Sri Lanka")).toBeInTheDocument();
  expect(screen.getByText("Cap, PP, white")).toBeInTheDocument();
  expect(
    screen.getByText(
      "Each part shows what it prints for Delivery note DN26122501.",
    ),
  ).toBeInTheDocument();
  expect(
    screen.getByText(/the parts below the table move up by 98 mm/),
  ).toBeInTheDocument();
  fireEvent.focus(
    screen.getByRole("button", { name: "Customer and delivery address" }),
  );
  expect(screen.getByRole("status")).toHaveTextContent("it needs 40 mm");
  fireEvent.click(
    screen.getByLabelText(
      "Keeps its height: the parts below stay where you put them",
    ),
  );
  fireEvent.click(screen.getByRole("button", { name: "Save as new version" }));
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith(
      URL_,
      expect.objectContaining({ method: "POST" }),
    ),
  );
  expect(sentLayout(calls).layout.table_height).toBe("fixed");
});

const looks = (extra: Partial<TemplatePage> = {}) =>
  named(MAIN, {
    fonts: ["helvetica", "times", "courier"],
    details: [
      { key: "address", label: "Address", standard: true },
      { key: "phone", label: "Telephone", standard: true },
      { key: "website", label: "Web site", standard: false },
    ],
    images: [{ id: 3, name: "ISO mark", width: 60, height: 30 }],
    ...extra,
  });

test("a part gets another font, bold and a colour; the letterhead's details and logo are chosen", async () => {
  const calls = mockApi({
    ...LIST,
    [`GET ${URL_}`]: { body: looks() },
    [`POST ${URL_}`]: { body: looks({ version: 3 }) },
  });
  renderAt("/settings/printed-documents", <PrintTemplatesPage />);
  fireEvent.focus(
    await screen.findByRole("button", {
      name: "Customer and delivery address",
    }),
  );
  const form = screen.getByRole("form", {
    name: "Customer and delivery address",
  });
  fireEvent.change(within(form).getByLabelText("Font"), {
    target: { value: "times" },
  });
  fireEvent.click(within(form).getByLabelText("Bold"));
  fireEvent.change(within(form).getByLabelText("Colour"), {
    target: { value: "#1f3a93" },
  });
  const letterhead = screen.getByRole("region", {
    name: "Logo and company details",
  });
  fireEvent.click(within(letterhead).getByLabelText("Telephone"));
  fireEvent.click(within(letterhead).getByLabelText("Web site"));
  fireEvent.click(within(letterhead).getByLabelText("Another picture"));
  fireEvent.click(screen.getByRole("button", { name: "Save as new version" }));
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith(
      URL_,
      expect.objectContaining({ method: "POST" }),
    ),
  );
  const { layout } = sentLayout(calls);
  expect(
    layout.blocks.find((b: LayoutBlock) => b.key === "customer"),
  ).toMatchObject({ font: "times", bold: true, colour: "#1f3a93" });
  expect(layout.details).toEqual({ phone: false, website: true });
  expect(layout.logo).toBe(3);
});

test("a tax invoice's required part cannot be set below the size the law needs", async () => {
  mockApi({
    ...LIST,
    [`GET ${URL_}`]: { body: looks({ min_sizes: { title: 12, "*": 7 } }) },
  });
  renderAt("/settings/printed-documents", <PrintTemplatesPage />);
  fireEvent.focus(
    await screen.findByRole("button", {
      name: "Customer and delivery address",
    }),
  );
  const form = screen.getByRole("form", {
    name: "Customer and delivery address",
  });
  expect(within(form).getByLabelText("Text size")).toHaveAttribute("min", "7");
  expect(
    within(form).getByText(/its text stays at size 7 or more/),
  ).toBeInTheDocument();
  fireEvent.focus(screen.getByRole("button", { name: "Slogan" }));
  expect(
    within(screen.getByRole("form", { name: "Slogan" })).getByLabelText(
      "Text size",
    ),
  ).toHaveAttribute("min", "6");
});

test("lines, boxes and pictures are added, and each change is undone and redone step by step", async () => {
  const calls = mockApi({
    ...LIST,
    [`GET ${URL_}`]: { body: looks() },
    [`POST ${URL_}`]: { body: looks({ version: 3 }) },
  });
  renderAt("/settings/printed-documents", <PrintTemplatesPage />);
  await screen.findByRole("button", { name: "Customer and delivery address" });
  const undo = screen.getByRole("button", { name: "Undo" });
  const redo = screen.getByRole("button", { name: "Redo" });
  expect(undo).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Add a line" }));
  const line = screen.getByRole("form", { name: "Line 1" });
  fireEvent.change(within(line).getByLabelText("Thickness (pt)"), {
    target: { value: "1.5" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Add a box" }));
  fireEvent.click(
    within(screen.getByRole("form", { name: "Box 1" })).getByLabelText(
      "Shade the inside",
    ),
  );
  fireEvent.click(screen.getByRole("button", { name: "Add a picture" }));
  fireEvent.click(screen.getByRole("button", { name: "Centre on the page" }));
  expect(
    within(screen.getByRole("form", { name: "Picture 1" })).getByLabelText(
      "Left (mm)",
    ),
  ).toHaveValue(76);
  // Two steps back: the picture is back at the left, then gone; one step forward brings it back.
  fireEvent.click(undo);
  expect(
    within(screen.getByRole("form", { name: "Picture 1" })).getByLabelText(
      "Left (mm)",
    ),
  ).toHaveValue(0);
  fireEvent.click(undo);
  expect(
    screen.queryByRole("button", { name: "Picture 1" }),
  ).not.toBeInTheDocument();
  fireEvent.click(redo);
  expect(screen.getByRole("button", { name: "Picture 1" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Save as new version" }));
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith(
      URL_,
      expect.objectContaining({ method: "POST" }),
    ),
  );
  const blocks = sentLayout(calls).layout.blocks as LayoutBlock[];
  expect(blocks.find((b) => b.key === "line-1")).toMatchObject({
    weight: 1.5,
    w: 60,
    h: 4,
  });
  expect(blocks.find((b) => b.key === "box-1")).toMatchObject({
    fill: "#f2f2f2",
  });
  expect(blocks.find((b) => b.key === "pic-1")).toMatchObject({
    image: 3,
    x: 0,
  });
});

test("the grid, snapping and zoom help place parts, and Ctrl+Z undoes a move", async () => {
  mockApi({ ...LIST, [`GET ${URL_}`]: { body: page() } });
  renderAt("/settings/printed-documents", <PrintTemplatesPage />);
  const slogan = await screen.findByRole("button", { name: "Slogan" });
  const sheet = slogan.parentElement!;
  sheet.getBoundingClientRect = () => ({
    width: 364,
    height: 538,
    left: 0,
    top: 0,
    right: 364,
    bottom: 538,
    x: 0,
    y: 0,
    toJSON: () => ({}),
  });
  fireEvent.click(screen.getByLabelText("Show grid (5 mm)"));
  expect(sheet).toHaveClass("has-grid");
  fireEvent.change(screen.getByLabelText("Snap to"), {
    target: { value: "5" },
  });
  fireEvent.pointerDown(slogan, { clientX: 100, clientY: 500, pointerId: 1 });
  fireEvent.pointerMove(sheet, { clientX: 105, clientY: 462, pointerId: 1 });
  fireEvent.pointerUp(sheet, { pointerId: 1 });
  const form = screen.getByRole("form", { name: "Slogan" });
  expect(within(form).getByLabelText("Top (mm)")).toHaveValue(220);
  expect(within(form).getByLabelText("Left (mm)")).toHaveValue(0);
  fireEvent.keyDown(sheet, { key: "z", ctrlKey: true });
  expect(within(form).getByLabelText("Top (mm)")).toHaveValue(241);
  expect(
    screen.getByRole("button", { name: "Save as new version" }),
  ).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
  expect(screen.getByText("125%")).toBeInTheDocument();
  expect(sheet.style.width).toBe("125%");
});

test("Ctrl+Z undoes one step wherever the focus is, and a number typed into a box is one step", async () => {
  mockApi({ ...LIST, [`GET ${URL_}`]: { body: page() } });
  renderAt("/settings/printed-documents", <PrintTemplatesPage />);
  const customer = await screen.findByRole("button", {
    name: "Customer and delivery address",
  });
  fireEvent.focus(customer);
  const form = screen.getByRole("form", {
    name: "Customer and delivery address",
  });
  const left = within(form).getByLabelText("Left (mm)");
  // Typed key by key: 1, 12 → one step.
  fireEvent.change(left, { target: { value: "1" } });
  fireEvent.change(left, { target: { value: "12" } });
  fireEvent.change(within(form).getByLabelText("Top (mm)"), {
    target: { value: "30" },
  });
  fireEvent.keyDown(customer, { key: "ArrowRight" });
  fireEvent.keyDown(customer, { key: "ArrowRight" });
  expect(left).toHaveValue(14);
  // The focus is on the page itself, as after a drag with the mouse.
  (document.activeElement as HTMLElement | null)?.blur();
  fireEvent.keyDown(document.body, { key: "z", ctrlKey: true });
  expect(left).toHaveValue(13);
  fireEvent.keyDown(document.body, { key: "z", ctrlKey: true });
  expect(left).toHaveValue(12);
  fireEvent.keyDown(left, { key: "z", ctrlKey: true }); // from inside a number box too
  expect(within(form).getByLabelText("Top (mm)")).toHaveValue(27);
  fireEvent.keyDown(document.body, { key: "z", ctrlKey: true });
  expect(left).toHaveValue(0);
  expect(screen.getByRole("button", { name: "Undo" })).toBeDisabled();
  fireEvent.keyDown(document.body, { key: "y", ctrlKey: true });
  expect(left).toHaveValue(12);
  fireEvent.keyDown(document.body, { key: "Z", ctrlKey: true, shiftKey: true });
  expect(within(form).getByLabelText("Top (mm)")).toHaveValue(30);
});

test("while typing words, Ctrl+Z is left to the text box", async () => {
  mockApi({ ...LIST, [`GET ${URL_}`]: { body: page() } });
  renderAt("/settings/printed-documents", <PrintTemplatesPage />);
  await screen.findByRole("button", { name: "Slogan" });
  fireEvent.click(screen.getByRole("button", { name: "Add a text block" }));
  const text = within(
    screen.getByRole("form", { name: "Your text" }),
  ).getByLabelText("Text");
  fireEvent.change(text, { target: { value: "Thank you" } });
  const press = new KeyboardEvent("keydown", {
    key: "z",
    ctrlKey: true,
    bubbles: true,
    cancelable: true,
  });
  text.dispatchEvent(press);
  expect(press.defaultPrevented).toBe(false);
  expect(text).toHaveValue("Thank you");
});

test("saving keeps the steps before it, so they can still be undone", async () => {
  mockApi({
    ...LIST,
    [`GET ${URL_}`]: { body: page() },
    [`POST ${URL_}`]: {
      body: page({
        version: 3,
        layout: {
          blocks: STANDARD.blocks.map((b) =>
            b.key === "slogan" ? { ...b, y: 230 } : b,
          ),
        },
      }),
    },
  });
  renderAt("/settings/printed-documents", <PrintTemplatesPage />);
  fireEvent.focus(await screen.findByRole("button", { name: "Slogan" }));
  fireEvent.change(
    within(screen.getByRole("form", { name: "Slogan" })).getByLabelText(
      "Top (mm)",
    ),
    { target: { value: "230" } },
  );
  fireEvent.click(screen.getByRole("button", { name: "Save as new version" }));
  await screen.findByRole("heading", { name: "Delivery note · Version 3" });
  const undo = screen.getByRole("button", { name: "Undo" });
  expect(undo).toBeEnabled();
  fireEvent.click(undo);
  fireEvent.focus(screen.getByRole("button", { name: "Slogan" }));
  expect(
    within(screen.getByRole("form", { name: "Slogan" })).getByLabelText(
      "Top (mm)",
    ),
  ).toHaveValue(241);
  expect(
    screen.getByRole("button", { name: "Save as new version" }),
  ).toBeEnabled();
});
