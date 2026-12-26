import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { listDivisions } from "../api/admin";
import { ApiError } from "../api/client";
import { listCustomers } from "../api/customers";
import {
  createPast,
  deletePast,
  getPast,
  listPast,
  pastKey,
  recordPast,
  updatePast,
  type PastChange,
  type PastDetail,
  type PastLine,
} from "../api/pastInvoices";
import { getTaxes, taxesKey } from "../api/taxes";
import DataTable from "../components/DataTable";
import SearchSelect from "../components/SearchSelect";
import { formatDecimal } from "../lib/decimal";
import { offeredTaxCodes } from "../lib/taxCodes";

const blankLine = (taxCode = ""): PastLine => ({ description: "", quantity: "", rate: "", discount: "", tax_code: taxCode, tooling: false });

interface Form {
  division: string;
  customer: string;
  number: string;
  invoice_date: string;
  customer_po: string;
  printed_total: string;
  lines: PastLine[];
}

function errorText(error: unknown, fallback: string): string {
  return error instanceof ApiError && error.detail ? error.detail : fallback;
}

/** Past invoices (catch-up, P2-30): tax invoices issued in QuickBooks before go-live, typed in
 * with their number and date as printed. Built to be typed quickly: after one is recorded the
 * form keeps the division, date and tax code, and the cursor goes back to the number. */
export default function PastInvoicesPage() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [month, setMonth] = useState("");
  const list = useQuery({ queryKey: [...pastKey, month], queryFn: () => listPast(month) });
  const divisions = useQuery({ queryKey: ["divisions", "mine"], queryFn: listDivisions });
  const customers = useQuery({ queryKey: ["customers", "", false], queryFn: () => listCustomers("", false) });
  const taxes = useQuery({ queryKey: taxesKey, queryFn: getTaxes });
  const codes = offeredTaxCodes(taxes.data?.codes, "sales");

  const [editing, setEditing] = useState<PastDetail | null>(null);
  const [form, setForm] = useState<Form>({
    division: "",
    customer: "",
    number: "",
    invoice_date: "",
    customer_po: "",
    printed_total: "",
    lines: [blankLine("VAT-SSCL")],
  });
  const [confirmForm, setConfirmForm] = useState(false);
  const [done, setDone] = useState("");
  const numberRef = useRef<HTMLInputElement>(null);

  const period = list.data?.period;
  const open = !!period?.is_open;

  function change(): PastChange {
    return {
      division: form.division,
      customer: Number(form.customer),
      number: form.number,
      invoice_date: form.invoice_date,
      customer_po: form.customer_po,
      printed_total: form.printed_total,
      lines: form.lines
        .filter((l) => l.description.trim() || l.quantity || l.rate)
        .map((l) => ({ ...l, tax_code: l.tax_code || null })),
    };
  }

  function refresh() {
    void queryClient.invalidateQueries({ queryKey: pastKey });
  }

  function startNext(recorded: PastDetail) {
    setDone(t("past.recorded", { number: recorded.number, total: formatDecimal(recorded.total_amount) }));
    setEditing(null);
    setConfirmForm(false);
    setForm((now) => ({
      ...now,
      customer: "",
      number: "",
      customer_po: "",
      printed_total: "",
      lines: [blankLine(now.lines[0]?.tax_code ?? "")],
    }));
    numberRef.current?.focus();
  }

  const save = useMutation({
    mutationFn: async (andRecord: boolean) => {
      const saved = editing ? await updatePast(editing.id, change()) : await createPast(change());
      setEditing(saved);
      if (!andRecord) return { saved, recorded: null };
      return { saved, recorded: await recordPast(saved.id, confirmForm) };
    },
    onSuccess: ({ saved, recorded }) => {
      refresh();
      if (recorded) startNext(recorded);
      else setDone(t("past.draftSaved", { total: formatDecimal(saved.total_amount) }));
    },
    onError: () => {
      setDone("");
      refresh();
    },
  });

  const remove = useMutation({
    mutationFn: (id: number) => deletePast(id),
    onSuccess: () => {
      refresh();
      setEditing(null);
      setDone("");
    },
  });

  async function openDraft(id: number) {
    const d = await getPast(id);
    setEditing(d);
    setConfirmForm(false);
    setDone("");
    setForm({
      division: d.division,
      customer: String(d.customer.id),
      number: d.number,
      invoice_date: d.invoice_date,
      customer_po: d.customer_po,
      printed_total: d.printed_total ?? "",
      lines: d.lines.map((l) => ({
        description: l.description,
        quantity: l.quantity,
        rate: l.rate,
        discount: l.discount === "0.00" ? "" : l.discount,
        tax_code: l.tax_code ?? "",
        tooling: l.tooling,
      })),
    });
    numberRef.current?.focus();
  }

  function setLine(index: number, patch: Partial<PastLine>) {
    setForm((now) => ({ ...now, lines: now.lines.map((l, i) => (i === index ? { ...l, ...patch } : l)) }));
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate(!!list.data?.can_record);
  }

  const warning = editing?.form_warning ?? "";
  const drafts = (list.data?.invoices ?? []).filter((i) => i.status === "draft");
  const recorded = (list.data?.invoices ?? []).filter((i) => i.status === "issued");

  return (
    <main className="page">
      <h1>{t("past.title")}</h1>
      <p className="muted">{t("past.help")}</p>
      {list.data && !period && <p className="notice">{t("past.notOpened")}</p>}
      {period && (
        <p className={open ? "muted" : "notice"}>
          {open
            ? t("past.periodOpen", { start: period.start, end: period.end })
            : t("past.periodClosed", { start: period.start, end: period.end })}
        </p>
      )}

      {open && list.data?.can_enter && (
        <form className="panel form-grid" aria-label={t("past.form")} onSubmit={submit}>
          <h2 className="wide">{editing ? t("past.editDraft") : t("past.new")}</h2>
          <label>
            {t("vouchers.division")}
            <select value={form.division} required onChange={(e) => setForm({ ...form, division: e.target.value })}>
              <option value="">—</option>
              {(divisions.data ?? []).map((d) => (
                <option key={d.code} value={d.code}>
                  {d.code} {d.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("ti.invoiceDate")}
            <input
              type="date"
              required
              min={period?.start}
              max={period?.end}
              value={form.invoice_date}
              onChange={(e) => setForm({ ...form, invoice_date: e.target.value })}
            />
          </label>
          <label>
            {t("past.number")}
            <input
              ref={numberRef}
              required
              className="mono"
              placeholder="26APR_W1_01"
              value={form.number}
              onChange={(e) => {
                setConfirmForm(false);
                setForm({ ...form, number: e.target.value.toUpperCase() });
              }}
            />
          </label>
          <div className="wide">
            <SearchSelect
              label={t("quotations.customer")}
              options={(customers.data ?? []).map((c) => ({ value: String(c.id), label: `${c.code} ${c.name}` }))}
              value={form.customer}
              onChange={(value) => setForm({ ...form, customer: value })}
            />
          </div>
          <label>
            {t("dn.customerPo")}
            <input value={form.customer_po} onChange={(e) => setForm({ ...form, customer_po: e.target.value })} />
          </label>

          <div className="wide table-wrap">
            <table aria-label={t("ti.lines")}>
              <thead>
                <tr>
                  <th>{t("past.description")}</th>
                  <th className="num">{t("ti.qty")}</th>
                  <th className="num">{t("ti.rate")}</th>
                  <th className="num">{t("ti.discount")}</th>
                  <th>{t("past.taxCode")}</th>
                  <th>{t("past.tooling")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {form.lines.map((line, i) => (
                  <tr key={i}>
                    <td>
                      <input
                        aria-label={t("past.descriptionOf", { n: i + 1 })}
                        value={line.description}
                        onChange={(e) => setLine(i, { description: e.target.value })}
                      />
                    </td>
                    <td className="num">
                      <input
                        aria-label={t("past.qtyOf", { n: i + 1 })}
                        inputMode="decimal"
                        value={line.quantity}
                        onChange={(e) => setLine(i, { quantity: e.target.value })}
                      />
                    </td>
                    <td className="num">
                      <input
                        aria-label={t("past.rateOf", { n: i + 1 })}
                        inputMode="decimal"
                        value={line.rate}
                        onChange={(e) => setLine(i, { rate: e.target.value })}
                      />
                    </td>
                    <td className="num">
                      <input
                        aria-label={t("past.discountOf", { n: i + 1 })}
                        inputMode="decimal"
                        value={line.discount ?? ""}
                        onChange={(e) => setLine(i, { discount: e.target.value })}
                      />
                    </td>
                    <td>
                      <select
                        aria-label={t("past.taxCodeOf", { n: i + 1 })}
                        value={line.tax_code ?? ""}
                        onChange={(e) => setLine(i, { tax_code: e.target.value })}
                      >
                        <option value="">{t("ti.noTax")}</option>
                        {codes.map((c) => (
                          <option key={c.code} value={c.code}>
                            {c.code}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      <input
                        type="checkbox"
                        aria-label={t("past.toolingOf", { n: i + 1 })}
                        checked={line.tooling}
                        onChange={(e) => setLine(i, { tooling: e.target.checked })}
                      />
                    </td>
                    <td>
                      {form.lines.length > 1 && (
                        <button
                          type="button"
                          className="small secondary"
                          onClick={() => setForm({ ...form, lines: form.lines.filter((_, j) => j !== i) })}
                        >
                          {t("past.removeLine")}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <button
              type="button"
              className="secondary"
              onClick={() => setForm({ ...form, lines: [...form.lines, blankLine(form.lines.at(-1)?.tax_code ?? "")] })}
            >
              {t("past.addLine")}
            </button>
          </div>

          <label>
            {t("past.printedTotal")}
            <input
              required
              inputMode="decimal"
              value={form.printed_total}
              onChange={(e) => setForm({ ...form, printed_total: e.target.value })}
            />
          </label>
          {editing && (
            <p className="wide muted" aria-live="polite">
              {t("past.worksOut", {
                subtotal: formatDecimal(editing.subtotal),
                tax: formatDecimal(editing.tax_total),
                total: formatDecimal(editing.total_amount),
              })}
            </p>
          )}
          {warning && (
            <div className="wide notice" role="status">
              <p>{warning}</p>
              <label>
                <input type="checkbox" checked={confirmForm} onChange={(e) => setConfirmForm(e.target.checked)} />{" "}
                {t("past.formConfirmed")}
              </label>
            </div>
          )}
          <div className="wide toolbar">
            {list.data?.can_record && (
              <button type="submit" disabled={save.isPending}>
                {t("past.saveAndRecord")}
              </button>
            )}
            <button
              type={list.data?.can_record ? "button" : "submit"}
              className={list.data?.can_record ? "secondary" : undefined}
              disabled={save.isPending}
              onClick={list.data?.can_record ? () => save.mutate(false) : undefined}
            >
              {t("past.saveDraft")}
            </button>
            {editing?.status === "draft" && (
              <button type="button" className="secondary" disabled={remove.isPending} onClick={() => remove.mutate(editing.id)}>
                {t("ti.delete")}
              </button>
            )}
          </div>
          {!list.data?.can_record && <p className="wide muted">{t("past.recordRight")}</p>}
          {done && (
            <p className="wide notice" role="status">
              {done}
            </p>
          )}
          {(save.error || remove.error) && (
            <p className="wide form-error" role="alert">
              {errorText(save.error ?? remove.error, t("common.error"))}
            </p>
          )}
        </form>
      )}

      {drafts.length > 0 && (
        <section className="panel" aria-label={t("past.drafts")}>
          <h2>{t("past.drafts")}</h2>
          <ul>
            {drafts.map((d) => (
              <li key={d.id}>
                <button type="button" className="link" onClick={() => void openDraft(d.id)}>
                  {d.number}
                </button>{" "}
                {d.invoice_date} · {d.customer.name} · {formatDecimal(d.total_amount)}
              </li>
            ))}
          </ul>
        </section>
      )}

      {list.data && list.data.numbering.length > 0 && (
        <section className="panel" aria-label={t("past.byMonth")}>
          <h2>{t("past.byMonth")}</h2>
          <p className="muted">{t("past.byMonthHelp")}</p>
          <DataTable
            label={t("past.byMonth")}
            rows={list.data.numbering}
            rowKey={(r) => `${r.month}-${r.division}`}
            emptyText=""
            columns={[
              { id: "month", header: t("periods.month"), value: (r) => r.month },
              { id: "division", header: t("vouchers.division"), value: (r) => r.division },
              { id: "count", header: t("past.count"), value: (r) => String(r.count) },
              { id: "total", header: t("ti.total"), value: (r) => r.total, cell: (r) => formatDecimal(r.total) },
              {
                id: "range",
                header: t("past.range"),
                value: (r) => (r.first === null ? "" : `${r.first}–${r.last}`),
              },
              {
                id: "missing",
                header: t("past.missing"),
                value: (r) =>
                  r.missing_count === 0
                    ? t("past.noneMissing")
                    : r.missing.join(", ") + (r.missing_count > r.missing.length ? " …" : ""),
              },
              { id: "other", header: t("past.otherForm"), value: (r) => r.other.join(", ") },
            ]}
          />
        </section>
      )}

      <div className="toolbar">
        <label>
          {t("periods.month")}
          <input type="month" value={month} onChange={(e) => setMonth(e.target.value)} />
        </label>
      </div>
      {list.data && (
        <DataTable
          label={t("past.recordedList")}
          rows={recorded}
          rowKey={(r) => r.id}
          emptyText={t("past.none")}
          columns={[
            {
              id: "number",
              header: t("ti.number"),
              value: (r) => r.number,
              cell: (r) => (
                <Link to={`/tax-invoices/${r.id}`} className="mono">
                  {r.number}
                </Link>
              ),
            },
            { id: "date", header: t("ti.invoiceDate"), value: (r) => r.invoice_date },
            { id: "customer", header: t("dn.customer"), value: (r) => r.customer.name },
            { id: "division", header: t("vouchers.division"), value: (r) => r.division },
            { id: "total", header: t("ti.total"), value: (r) => r.total_amount, cell: (r) => formatDecimal(r.total_amount) },
            { id: "by", header: t("past.enteredBy"), value: (r) => r.created_by },
          ]}
        />
      )}
      {list.error && (
        <p className="form-error" role="alert">
          {errorText(list.error, t("common.error"))}
        </p>
      )}
    </main>
  );
}
