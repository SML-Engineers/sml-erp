import { fireEvent, screen, within } from "@testing-library/react";

import type { MapNode, RelationshipMap } from "../api/relationshipMap";
import { BOX_W, layout } from "../lib/mapLayout";
import { mockApi, renderAt } from "../test-utils";
import RelationshipMapPage from "./RelationshipMapPage";

function node(over: Partial<MapNode> & Pick<MapNode, "id" | "kind" | "lane" | "stage">): MapNode {
  return {
    kind_label: over.kind,
    pk: Number(over.id.split(":")[1]),
    start: false,
    number: "",
    date: "2026-12-20",
    amount: null,
    currency: "",
    status: "",
    status_label: "",
    party: "",
    detail: "",
    url: "",
    ...over,
  } as MapNode;
}

const tree: RelationshipMap = {
  view: "tree",
  start: "tax_invoice:7",
  title: "Tax invoice 26DEC_W1_0001",
  nodes: [
    node({ id: "quotation:1", kind: "quotation", lane: "sales", stage: 0, number: "QL2612001 Rev 0", amount: "139487.43", currency: "LKR", url: "/quotations/1" }),
    node({ id: "sales_order:2", kind: "sales_order", lane: "sales", stage: 2, number: "SO2612001", url: "/sales-orders/2", party: "Lanka Tiles PLC" }),
    node({ id: "job_order:3", kind: "job_order", lane: "production", stage: 3, number: "JOWS-0001", detail: "SH-100 × 50", url: "/job-orders?job=3" }),
    node({ id: "delivery_note:4", kind: "delivery_note", lane: "sales", stage: 4, number: "DN2612001", url: "/delivery-notes/4" }),
    node({
      id: "tax_invoice:7",
      kind: "tax_invoice",
      lane: "sales",
      stage: 5,
      start: true,
      number: "26DEC_W1_0001",
      amount: "139487.43",
      currency: "LKR",
      status: "issued",
      status_label: "Issued",
      url: "/tax-invoices/7",
    }),
  ],
  edges: [
    { from: "quotation:1", to: "sales_order:2", kind: "flow" },
    { from: "sales_order:2", to: "job_order:3", kind: "flow" },
    { from: "sales_order:2", to: "delivery_note:4", kind: "flow" },
    { from: "delivery_note:4", to: "tax_invoice:7", kind: "flow" },
  ],
  hidden: 2,
  cut: false,
};

test("the map shows every linked document, each opening its page", async () => {
  mockApi({ "GET /api/v1/relationship-map/tax_invoice/7/?view=tree": { body: tree } });
  renderAt("/relationship-map/tax_invoice/7", <RelationshipMapPage />, "/relationship-map/:kind/:id");
  expect(await screen.findByRole("heading", { name: "Relationship map: Tax invoice 26DEC_W1_0001" })).toBeInTheDocument();
  const map = screen.getByRole("region", { name: "Relationship map" });
  expect(within(map).getByRole("link", { name: /SO2612001/ })).toHaveAttribute("href", "/sales-orders/2");
  expect(within(map).getByRole("link", { name: /JOWS-0001/ })).toHaveAttribute("href", "/job-orders?job=3");
  // The document the map was opened from is marked, and is not a link to itself.
  const start = map.querySelector("[aria-current='true']") as HTMLElement;
  expect(start).toHaveTextContent("26DEC_W1_0001");
  expect(start).toHaveTextContent("LKR 139,487.43");
  expect(within(start).queryByRole("link")).toBeNull();
  expect(screen.getByText("2 linked documents are not shown because you do not have access to them.")).toBeInTheDocument();
  expect(map.querySelectorAll("path.map-line")).toHaveLength(4);
  const list = screen.getByRole("region", { name: "All documents on the map" });
  expect(within(list).getAllByRole("row")).toHaveLength(6);
  expect(screen.getByRole("link", { name: "← Back to the document" })).toHaveAttribute("href", "/tax-invoices/7");
});

test("map from here redraws the map around another document", async () => {
  mockApi({
    "GET /api/v1/relationship-map/tax_invoice/7/?view=tree": { body: tree },
    "GET /api/v1/relationship-map/sales_order/2/?view=tree": {
      body: { ...tree, start: "sales_order:2", title: "", nodes: tree.nodes.map((n) => ({ ...n, start: n.id === "sales_order:2" })) },
    },
  });
  renderAt("/relationship-map/tax_invoice/7", <RelationshipMapPage />, "/relationship-map/:kind/:id");
  fireEvent.click(await screen.findByRole("button", { name: "Map from here: Sales order SO2612001" }));
  expect(await screen.findByRole("heading", { name: "Relationship map: Sales order SO2612001" })).toBeInTheDocument();
});

test("posting details and related items are other views of the same document", async () => {
  mockApi({
    "GET /api/v1/relationship-map/tax_invoice/7/?view=tree": { body: tree },
    "GET /api/v1/relationship-map/tax_invoice/7/?view=posting": {
      body: {
        ...tree,
        view: "posting",
        hidden: 0,
        nodes: [
          tree.nodes[4],
          node({ id: "journal_entry:9", kind: "journal_entry", lane: "sales", stage: 1, number: "JV26120009", amount: "139487.43", currency: "LKR", url: "/journal?q=JV26120009" }),
        ],
        edges: [{ from: "tax_invoice:7", to: "journal_entry:9", kind: "flow" }],
      },
    },
  });
  renderAt("/relationship-map/tax_invoice/7", <RelationshipMapPage />, "/relationship-map/:kind/:id");
  fireEvent.change(await screen.findByLabelText("Show"), { target: { value: "posting" } });
  const map = await screen.findByRole("region", { name: "Relationship map" });
  expect(await within(map).findByRole("link", { name: /JV26120009/ })).toHaveAttribute("href", "/journal?q=JV26120009");
  expect(screen.queryByText(/not shown because/)).toBeNull();
});

test("a document the person cannot open says so", async () => {
  mockApi({ "GET /api/v1/relationship-map/voucher/5/?view=tree": { status: 404, body: { detail: "Not found." } } });
  renderAt("/relationship-map/voucher/5", <RelationshipMapPage />, "/relationship-map/:kind/:id");
  expect(await screen.findByRole("alert")).toHaveTextContent("There is no such document, or you do not have access to it.");
});

test("the layout puts stages left to right and lanes top to bottom", () => {
  const placed = layout(tree.nodes, tree.edges);
  const at = new Map(placed.boxes.map((b) => [b.node.id, b]));
  const x = (id: string) => at.get(id)!.x;
  const y = (id: string) => at.get(id)!.y;
  // Empty stages (1) are closed up: quotation, order, job, note, invoice in five columns.
  expect([x("quotation:1"), x("sales_order:2"), x("job_order:3"), x("delivery_note:4"), x("tax_invoice:7")]).toEqual(
    [0, 1, 2, 3, 4].map((c) => 24 + c * (BOX_W + 56)),
  );
  expect(y("job_order:3")).toBeGreaterThan(y("sales_order:2"));
  expect(placed.lines).toHaveLength(4);
  expect(placed.width).toBe(24 * 2 + 5 * BOX_W + 4 * 56);
});
