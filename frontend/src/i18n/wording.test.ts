import en from "./en.json";
import si from "./si.json";

/** Every text shown on screen, with its key. */
function texts(node: unknown, path = ""): [string, string][] {
  if (typeof node === "string") return [[path, node]];
  if (node && typeof node === "object") return Object.entries(node).flatMap(([k, v]) => texts(v, path ? `${path}.${k}` : k));
  return [];
}

// Testing T21 (20 Nov 2026): "from Phase 2, invoices set them off" — the project's phases are
// developer words, not something staff should read.
test("no text on screen talks about the project's phases", () => {
  const found = [...texts(en), ...texts(si)].filter(([, text]) => /\bPhase \d/i.test(text));
  expect(found).toEqual([]);
});

// Office pages in Sinhala, one area at a time (owner, 15 Nov 2026): a Sinhala text must belong
// to an English one and keep the same {{…}} blanks, or the screen shows a gap or "{{name}}".
test("every Sinhala text has its English text and the same blanks", () => {
  const english = new Map(texts(en));
  const blanks = (text: string) => [...text.matchAll(/{{\s*(\w+)\s*}}/g)].map((m) => m[1]).sort();
  const wrong = texts(si).filter(([key, text]) => !english.has(key) || blanks(text).join() !== blanks(english.get(key)!).join());
  expect(wrong).toEqual([]);
});

test("the purchase request and purchase order pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(po|prq|reorder)\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the goods receipt, QC and inspection plan pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(grn|qc|plans)\.|^pr\.(trail|acceptedRejected|unpaid|advance|paidBy|notPayable)/.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the supplier return pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^rtn\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the supplier invoice pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^si\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the payment, receipt and advance pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(payments|receipts|advances)\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the customer and quotation pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(customers|quotations)\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the quotation costing and costing rate pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(quoteCosting|costing)\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the proforma, sales order and delivery note pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(proformas|salesOrders|dn)\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the tax invoice, credit note and sales report pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(ti|cn|sa|salesReports)\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the stores pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(items|stock|stores|sw|os|pr)\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the payee, bank account, cheque, bank statement and reconciliation pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(payees|banking|cheques|bs|rec)\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the chart of accounts, tax, journal, period and month-end pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(chart|taxes|mj|rj|journal|periods|close)\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the fixed asset, revaluation and budget pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(fa|reval|budget)\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the customer and supplier balance, credit hold and petty cash pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(ar|ap|holds|petty)\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the financial report, tax report, cash planner, migration and parallel run pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(fr|tax|planner|mig|par|wip)\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the employee, pay and pay component pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(emp|pay|pc|pp)\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the attendance, overtime, work rule, leave, holiday and self-service pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(att|ot|wr|leave|hol|punch|lt|my|clock)\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the payroll, return, tax table, gratuity, advance and takeover pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(payroll|takeover|returns|taxTables|gratuity|credits)\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the administration pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter(
      (key) => /^(users|access|atc|review|audit|sentEmails|activity|security|resets|twoFactor|password)\./.test(key) && !sinhala.has(key),
    );
  expect(missing).toEqual([]);
});

test("the company, division, currency, limit, tax rate, numbering, voucher type, approval and email settings are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter(
      (key) =>
        /^(company|divisions|currencies|limits|taxRates|numbering|voucherTypes|matrix|reminders|documentEmail)\./.test(key) &&
        !sinhala.has(key),
    );
  expect(missing).toEqual([]);
});

test("the factory, shift, production setup and printed document settings are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(factory|shifts|prodSetup|printTemplates)\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the job order and production order pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(job|prodOrder|closeReport)\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

test("the BOM, routing, mould and mould maintenance pages are in Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => /^(bom|routing|mould|mouldMaint)\./.test(key) && !sinhala.has(key));
  expect(missing).toEqual([]);
});

// Office pages in Sinhala: with the production reports done, every screen text has its Sinhala.
test("every screen text has its Sinhala", () => {
  const sinhala = new Map(texts(si));
  const missing = texts(en)
    .map(([key]) => key)
    .filter((key) => !sinhala.has(key));
  expect(missing).toEqual([]);
});
