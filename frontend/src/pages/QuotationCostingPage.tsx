import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";

import { ApiError } from "../api/client";
import LastPaidNote from "../components/LastPaidNote";
import {
  applyCostingPrice,
  askDrawingAnalysis,
  type MachineChoice,
  type MachineControl,
  type MachineSection,
  costingWorkbookUrl,
  getCosting,
  getDrawingAnalysis,
  materialTemplateUrl,
  readMaterialList,
  quotationFileUrl,
  uploadQuotationFile,
  quotationsKey,
  removeLineCosting,
  saveLineCosting,
  TOOLING_MODES,
  type CostingExtra,
  type CostingInput,
  type CostingMethod,
  type CostingLine,
  type CostingMaterialItem,
  type CostingPage,
  type CostingResult,
  type DrawingAnalysis,
  type DrawingAnalysisState,
  type DrawingProposal,
  type PackingPer,
  type ToolingMode,
} from "../api/quotations";
import { formatDecimal, formatQuantity } from "../lib/decimal";
import { formatDateTime } from "../lib/time";
import { codeAndName } from "../lib/words";
import FileInput from "../components/FileInput";

// Owner, 25 Dec 2026: what "Use this price" may round off to.
const ROUND_STEPS = ["1", "5", "10", "50", "100"];

/** The sizes asked for each form of stock; other forms are weighed. */
const SIZES: Record<string, string[]> = {
  round_bar: ["diameter"],
  hex_bar: ["acrossFlats"],
  flat_bar: ["width", "thickness"],
  plate: ["width", "thickness"],
  tube: ["outside", "inside"],
};

/** A stored "0.00" shown as an empty box, so the default reads as "nothing entered". */
const nonZero = (value: string | null | undefined) => (value && Number(value) !== 0 ? value : "");

function ErrorLine({ error }: { error: unknown }) {
  const { t } = useTranslation();
  if (!error) return null;
  return (
    <p className="form-error" role="alert">
      {error instanceof ApiError && error.detail ? error.detail : t("common.error")}
    </p>
  );
}

/** Machining costing of a quotation's lines (spec 5.1). Internal: never sent to the customer. */
export default function QuotationCostingPage() {
  const { t } = useTranslation();
  const { id } = useParams();
  const costing = useQuery({ queryKey: [...quotationsKey, "costing", id], queryFn: () => getCosting(Number(id)) });
  const data = costing.data;

  return (
    <main className="page">
      <p>
        <Link to={`/quotations/${id}`}>{t("quoteCosting.back")}</Link>
      </p>
      <h1>
        {t("quoteCosting.title")}
        {data && ` ${data.number}${data.revision ? ` Rev ${data.revision}` : ""}`}
      </h1>
      <p className="notice">{t("quoteCosting.internalOnly")}</p>
      {data && (
        <p className="muted">
          {t("quoteCosting.ratesOf", { date: data.quote_date })}
          {data.defaults &&
            ` ${t("quoteCosting.divisionDefaults", {
              division: data.division,
              overhead: data.defaults.overhead_pct,
              margin: data.defaults.margin_pct,
              setup: formatDecimal(data.defaults.setup_rate),
            })}`}
          {data.currency !== "LKR" && ` ${t("quoteCosting.inLkr", { currency: data.currency, rate: data.exchange_rate })}`}
        </p>
      )}
      {data && (
        <p>
          <a className="button secondary" href={costingWorkbookUrl(data.quotation_id)} download>
            {t("quoteCosting.downloadExcel")}
          </a>
        </p>
      )}
      {data?.can_edit && !data.defaults && <p className="form-error">{t("quoteCosting.noDefaults", { division: data.division })}</p>}
      {data?.can_edit && <p className="muted">{t("quoteCosting.savedLines")}</p>}
      {data?.lines.map((line) => (
        <LineSection key={line.line_no} page={data} line={line} />
      ))}
      <ErrorLine error={costing.error} />
    </main>
  );
}

function LineSection({ page, line }: { page: CostingPage; line: CostingLine }) {
  const { t } = useTranslation();
  const n = String(line.line_no);
  return (
    <section className="panel" aria-label={t("quoteCosting.lineN", { n })}>
      <h2>
        {t("quotations.lineN", { n })}: {line.description}
      </h2>
      {line.set_line_no ? (
        <p className="muted">
          {line.drawing_no && `${line.drawing_no} · `}
          {t("quoteCosting.partOfSet", { n: String(line.set_line_no), per: formatQuantity(line.qty_per_set ?? "0"), unit: line.unit, total: formatQuantity(line.quantity) })}
        </p>
      ) : (
        <p className="muted">
          {line.drawing_no && `${line.drawing_no} · `}
          {formatQuantity(line.quantity)} {line.unit} @ {page.currency} {formatDecimal(line.unit_price)}
        </p>
      )}
      {line.is_set ? (
        <SetNote page={page} line={line} />
      ) : page.can_edit ? (
        <CostingForm key={line.costing?.updated_at ?? "none"} page={page} line={line} />
      ) : line.costing ? (
        <CostingSummary line={line} />
      ) : (
        <p className="muted">{t("quoteCosting.notCosted")}</p>
      )}
      {!page.can_edit && <SavedReadings page={page} line={line} />}
      {line.results && <Results page={page} line={line} results={line.results} />}
    </section>
  );
}

/** A set (owner, 25 Dec 2026) is costed through its parts, added up for one set. */
function SetNote({ page, line }: { page: CostingPage; line: CostingLine }) {
  const { t } = useTranslation();
  const parts = page.lines.filter((l) => l.set_line_no === line.line_no);
  const missing = line.results?.[0]?.uncosted_parts ?? [];
  return (
    <>
      <p className="muted">{t("quoteCosting.setFromParts", { lines: parts.map((p) => p.line_no).join(", ") })}</p>
      {missing.length > 0 && (
        <p className="form-error" role="status">
          {t("quoteCosting.setPartsUncosted", { lines: missing.join(", ") })}
        </p>
      )}
    </>
  );
}

function CostingForm({ page, line }: { page: CostingPage; line: CostingLine }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const c = line.costing;
  const n = String(line.line_no);
  const [values, setValues] = useState({
    material: c?.material ? String(c.material.id) : "",
    size_a_mm: c?.size_a_mm ?? "",
    size_b_mm: c?.size_b_mm ?? "",
    length_mm: c?.length_mm ?? "",
    cutting_allowance_mm: c && c.cutting_allowance_mm !== "0.00" ? c.cutting_allowance_mm : "",
    weight_kg: c?.entered_weight_kg ?? "",
    setup_hours: c && c.setup_hours !== "0.00" ? c.setup_hours : "",
    overhead_pct: c?.overhead_pct ?? "",
    margin_pct: c?.margin_pct ?? "",
    notes: c?.notes ?? "",
    method: c?.method ?? page.default_method,
    masterbatch: c?.masterbatch ? String(c.masterbatch.id) : "",
    masterbatch_pct: nonZero(c?.masterbatch_pct),
    part_weight_g: c?.part_weight_g ?? "",
    runner_weight_g: c?.runner_weight_g ?? "",
    cavities: c?.cavities ? String(c.cavities) : "",
    machine: c?.machine ? String(c.machine.id) : "",
    cycle_time_s: c?.cycle_time_s ?? "",
    reject_pct: nonZero(c?.reject_pct),
    packing_amount: nonZero(c?.packing_amount),
    packing_per: c?.packing_per ?? "piece",
    pcs_per_carton: c?.pcs_per_carton ? String(c.pcs_per_carton) : "",
    tooling: c?.tooling ?? "none",
    tooling_cost: nonZero(c?.tooling_cost),
    tooling_qty: c?.tooling_qty ?? "",
  });
  const moulding = values.method === "moulding";
  const [operations, setOperations] = useState(
    c?.operations.map((op) => ({ machine: String(op.machine.id), minutes: op.minutes, description: op.description })) ?? [],
  );
  const [extras, setExtras] = useState<CostingExtra[]>(c?.extras ?? []);
  const [items, setItems] = useState<CostingMaterialItem[]>(
    (c?.material_items ?? []).map((i) => ({ ...i, supplier_file: i.supplier_file?.id ?? null })),
  );
  const [labour, setLabour] = useState(
    c?.labour.map((x) => ({ role: String(x.role.id), hours: x.hours, description: x.description, per_order: x.per_order })) ?? [],
  );
  const labourRoles = [...page.labour_roles];
  for (const x of c?.labour ?? []) {
    if (!labourRoles.some((r) => r.id === x.role.id)) labourRoles.push({ ...x.role, rate: x.rate });
  }
  const [fromDrawing, setFromDrawing] = useState<{ unpriced: string[]; labourGaps: string[] }>({ unpriced: [], labourGaps: [] });
  /** Claude's proposal from the drawing goes into the form, to be checked and saved. */
  const applyProposal = (proposal: DrawingProposal) => {
    const proposed = proposal.materials ?? [];
    if (proposed.length > 0) setItems(proposed.map(({ note: _note, reference_cost: _reference, ...item }) => item));
    setFromDrawing({
      unpriced: proposed.filter((x) => !x.unit_cost).map((x) => `${x.description}: ${x.note}`),
      labourGaps: proposal.labour_without_role ?? [],
    });
    setOperations(proposal.operations.map((op) => ({ machine: String(op.machine.id), minutes: op.minutes, description: op.description })));
    setLabour(proposal.labour.map((x) => ({ role: String(x.role.id), hours: x.hours, description: x.description, per_order: x.per_order })));
    if (Number(proposal.setup_hours)) set("setup_hours")(proposal.setup_hours);
  };
  const set = (field: keyof typeof values) => (value: string) => setValues((now) => ({ ...now, [field]: value }));
  const material = page.materials.find((m) => String(m.id) === values.material);
  const sizes = material && material.density ? (SIZES[material.form] ?? []) : [];
  // A material the costing uses but that has no price today can still be shown.
  const materials = [...page.materials];
  if (c?.material && !materials.some((m) => m.id === c.material!.id)) {
    materials.push({ ...c.material, kind: "", form: c.form, density: c.density, rate: c.material_rate ?? "" });
  }
  if (c?.masterbatch && !materials.some((m) => m.id === c.masterbatch!.id)) {
    materials.push({ ...c.masterbatch, kind: "masterbatch", form: "granules", density: null, rate: c.masterbatch_rate ?? "" });
  }
  const resins = materials.filter((m) => m.kind !== "masterbatch");
  const masterbatches = materials.filter((m) => m.kind === "masterbatch");
  // Round 10: a metal bar (EN8) was offered as a resin on moulding costings.
  const mouldingResins = resins.filter((m) => m.kind !== "metal");
  const machines = [...page.machines];
  for (const op of c?.operations ?? []) {
    if (!machines.some((m) => m.id === op.machine.id)) machines.push({ ...op.machine, rate: op.rate });
  }
  if (c?.machine && !machines.some((m) => m.id === c.machine!.id)) machines.push({ ...c.machine, rate: c.machine_rate ?? "" });
  const done = (latest: CostingPage) => queryClient.setQueryData([...quotationsKey, "costing", String(page.quotation_id)], latest);

  const save = useMutation({
    mutationFn: () => {
      const blank = (value: string) => (value.trim() ? value.trim() : null);
      const input: CostingInput = {
        material: values.material ? Number(values.material) : null,
        size_a_mm: blank(values.size_a_mm),
        size_b_mm: blank(values.size_b_mm),
        length_mm: blank(values.length_mm),
        cutting_allowance_mm: blank(values.cutting_allowance_mm),
        weight_kg: blank(values.weight_kg),
        setup_hours: blank(values.setup_hours),
        overhead_pct: blank(values.overhead_pct),
        margin_pct: blank(values.margin_pct),
        notes: values.notes,
        operations: (moulding ? [] : operations).map((op) => ({ machine: op.machine ? Number(op.machine) : null, minutes: op.minutes, description: op.description })),
        extras,
        labour: (moulding ? [] : labour).map((x) => ({ role: x.role ? Number(x.role) : null, hours: x.hours, description: x.description, per_order: x.per_order })),
        material_items: moulding ? [] : items,
        method: values.method as CostingMethod,
        masterbatch: moulding && values.masterbatch ? Number(values.masterbatch) : null,
        masterbatch_pct: blank(values.masterbatch_pct),
        part_weight_g: blank(values.part_weight_g),
        runner_weight_g: blank(values.runner_weight_g),
        cavities: blank(values.cavities),
        machine: moulding && values.machine ? Number(values.machine) : null,
        cycle_time_s: blank(values.cycle_time_s),
        reject_pct: blank(values.reject_pct),
        packing_amount: blank(values.packing_amount),
        packing_per: values.packing_per as PackingPer,
        pcs_per_carton: blank(values.pcs_per_carton),
        tooling: values.tooling as ToolingMode,
        tooling_cost: blank(values.tooling_cost),
        tooling_qty: blank(values.tooling_qty),
      };
      return saveLineCosting(page.quotation_id, line.line_no, input);
    },
    onSuccess: done,
  });
  const remove = useMutation({ mutationFn: () => removeLineCosting(page.quotation_id, line.line_no), onSuccess: done });

  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate();
  }

  return (
    <form className="form-grid" aria-label={t("quoteCosting.formOf", { n })} onSubmit={submit}>
      <label>
        {t("quoteCosting.method")}
        <select value={values.method} onChange={(e) => set("method")(e.target.value)}>
          <option value="machining">{t("quoteCosting.methods.machining")}</option>
          <option value="moulding">{t("quoteCosting.methods.moulding")}</option>
        </select>
      </label>
      {moulding ? (
        <>
          <h3 className="wide">{t("quoteCosting.material")}</h3>
          <label>
            {t("quoteCosting.resin")}
            <select value={values.material} onChange={(e) => set("material")(e.target.value)}>
              <option value="">—</option>
              {mouldingResins.map((m) => (
                <option key={m.id} value={m.id}>
                  {codeAndName(m.code, m.name)} ({t("quoteCosting.perKg", { rate: formatDecimal(m.rate) })})
                </option>
              ))}
            </select>
          </label>
          <LastPaidNote lastPaid={material?.last_paid} />
          <label>
            {t("quoteCosting.partWeight")}
            <input inputMode="decimal" className="num" value={values.part_weight_g} onChange={(e) => set("part_weight_g")(e.target.value)} />
          </label>
          <label>
            {t("quoteCosting.runnerWeight")}
            <input inputMode="decimal" className="num" value={values.runner_weight_g} onChange={(e) => set("runner_weight_g")(e.target.value)} />
          </label>
          <label>
            {t("quoteCosting.cavities")}
            <input inputMode="numeric" className="num" value={values.cavities} onChange={(e) => set("cavities")(e.target.value)} />
          </label>
          <label>
            {t("quoteCosting.masterbatch")}
            <select value={values.masterbatch} onChange={(e) => set("masterbatch")(e.target.value)}>
              <option value="">{t("quoteCosting.noMasterbatch")}</option>
              {masterbatches.map((m) => (
                <option key={m.id} value={m.id}>
                  {codeAndName(m.code, m.name)} ({t("quoteCosting.perKg", { rate: formatDecimal(m.rate) })})
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("quoteCosting.masterbatchPct")}
            <input inputMode="decimal" className="num" value={values.masterbatch_pct} onChange={(e) => set("masterbatch_pct")(e.target.value)} />
          </label>
          {masterbatches.length === 0 && <p className="muted wide">{t("quoteCosting.noMasterbatches", { date: page.quote_date })}</p>}

          <h3 className="wide">{t("quoteCosting.press")}</h3>
          <label>
            {t("quoteCosting.machine")}
            <select value={values.machine} onChange={(e) => set("machine")(e.target.value)}>
              <option value="">—</option>
              {machines.map((m) => (
                <option key={m.id} value={m.id}>
                  {codeAndName(m.code, m.name)} ({t("quoteCosting.perHour", { rate: formatDecimal(m.rate) })})
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("quoteCosting.cycleTime")}
            <input inputMode="decimal" className="num" value={values.cycle_time_s} onChange={(e) => set("cycle_time_s")(e.target.value)} />
          </label>
          <label>
            {t("quoteCosting.rejectPct")}
            <input inputMode="decimal" className="num" value={values.reject_pct} onChange={(e) => set("reject_pct")(e.target.value)} />
          </label>
          {page.default_method !== "moulding" ? (
            <p className="muted wide">{t("quoteCosting.notMouldingDivision", { division: page.division })}</p>
          ) : (
            machines.length === 0 && <p className="muted wide">{t("quoteCosting.noMachines", { division: page.division, date: page.quote_date })}</p>
          )}

          <h3 className="wide">{t("quoteCosting.packing")}</h3>
          <label>
            {t("quoteCosting.packingAmount")}
            <input inputMode="decimal" className="num" value={values.packing_amount} onChange={(e) => set("packing_amount")(e.target.value)} />
          </label>
          <label>
            {t("quoteCosting.packingPer")}
            <select value={values.packing_per} onChange={(e) => set("packing_per")(e.target.value)}>
              <option value="piece">{t("quoteCosting.perPieceOption")}</option>
              <option value="carton">{t("quoteCosting.perCartonOption")}</option>
            </select>
          </label>
          {values.packing_per === "carton" && (
            <label>
              {t("quoteCosting.pcsPerCarton")}
              <input inputMode="numeric" className="num" value={values.pcs_per_carton} onChange={(e) => set("pcs_per_carton")(e.target.value)} />
            </label>
          )}

          <h3 className="wide">{t("quoteCosting.toolingTitle")}</h3>
          <label>
            {t("quoteCosting.toolingMode")}
            <select value={values.tooling} onChange={(e) => set("tooling")(e.target.value)}>
              {TOOLING_MODES.map((mode) => (
                <option key={mode} value={mode}>
                  {t(`quoteCosting.toolingModes.${mode}`)}
                </option>
              ))}
            </select>
          </label>
          {values.tooling !== "none" && (
            <label>
              {t("quoteCosting.toolingCost")}
              <input inputMode="decimal" className="num" value={values.tooling_cost} onChange={(e) => set("tooling_cost")(e.target.value)} />
            </label>
          )}
          {values.tooling === "amortised" && (
            <label>
              {t("quoteCosting.toolingQty")}
              <input inputMode="decimal" className="num" value={values.tooling_qty} onChange={(e) => set("tooling_qty")(e.target.value)} />
            </label>
          )}
          {values.tooling === "separate" && !page.lines.some((l) => l.is_tooling) && (
            <p className="notice wide">{t("quoteCosting.noToolingLine")}</p>
          )}
        </>
      ) : (
        <>
        <DrawingPanel page={page} line={line} onUse={applyProposal} />
        <h3 className="wide">{t("quoteCosting.material")}</h3>
        <label>
          {t("quoteCosting.material")}
          <select value={values.material} onChange={(e) => set("material")(e.target.value)}>
            <option value="">{t("quoteCosting.noMaterial")}</option>
            {resins.map((m) => (
              <option key={m.id} value={m.id}>
                {codeAndName(m.code, m.name)} ({t("quoteCosting.perKg", { rate: formatDecimal(m.rate) })})
              </option>
            ))}
          </select>
        </label>
        <LastPaidNote lastPaid={material?.last_paid} />
        {material && (
          <>
            {sizes.map((size, i) => {
              const field = i === 0 ? "size_a_mm" : "size_b_mm";
              return (
                <label key={size}>
                  {t(`quoteCosting.sizes.${size}`)}
                  <input inputMode="decimal" className="num" value={values[field]} onChange={(e) => set(field)(e.target.value)} />
                </label>
              );
            })}
            {sizes.length > 0 && (
              <>
                <label>
                  {t("quoteCosting.length")}
                  <input inputMode="decimal" className="num" value={values.length_mm} onChange={(e) => set("length_mm")(e.target.value)} />
                </label>
                <label>
                  {t("quoteCosting.allowance")}
                  <input inputMode="decimal" className="num" value={values.cutting_allowance_mm} onChange={(e) => set("cutting_allowance_mm")(e.target.value)} />
                </label>
              </>
            )}
            <label>
              {sizes.length > 0 ? t("quoteCosting.weightOrSize") : t("quoteCosting.weight")}
              <input inputMode="decimal" className="num" value={values.weight_kg} onChange={(e) => set("weight_kg")(e.target.value)} />
            </label>
            {c && c.material?.id === material.id && (
              <p className="muted wide">{t("quoteCosting.weightUsed", { kg: c.weight_kg, rate: formatDecimal(c.material_rate ?? "0") })}</p>
            )}
          </>
        )}

        <h3 className="wide">{t("quoteCosting.operations")}</h3>
        <div className="wide" role="group" aria-label={t("quoteCosting.operationsOf", { n })}>
          {operations.length === 0 && <p className="muted">{t("quoteCosting.noOperations")}</p>}
          {operations.map((op, row) => {
            const change = (patch: Partial<typeof op>) => setOperations((now) => now.map((x, r) => (r === row ? { ...x, ...patch } : x)));
            const r = String(row + 1);
            return (
              <div key={row} className="inline-form">
                <label>
                  {t("quoteCosting.machine")}
                  <select aria-label={t("quoteCosting.machineOf", { r })} value={op.machine} onChange={(e) => change({ machine: e.target.value })}>
                    <option value="">—</option>
                    {machines.map((m) => (
                      <option key={m.id} value={m.id}>
                        {codeAndName(m.code, m.name)} ({t("quoteCosting.perHour", { rate: formatDecimal(m.rate) })})
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  {t("quoteCosting.operation")}
                  <input aria-label={t("quoteCosting.operationOf", { r })} value={op.description} maxLength={100} onChange={(e) => change({ description: e.target.value })} />
                </label>
                <label>
                  {t("quoteCosting.minutes")}
                  <input inputMode="decimal" className="num" aria-label={t("quoteCosting.minutesOf", { r })} value={op.minutes} onChange={(e) => change({ minutes: e.target.value })} />
                </label>
                <button type="button" className="small secondary" onClick={() => setOperations((now) => now.filter((_, i) => i !== row))}>
                  {t("vouchers.removeLine")}
                </button>
              </div>
            );
          })}
          <button type="button" className="small secondary" onClick={() => setOperations((now) => [...now, { machine: "", minutes: "", description: "" }])}>
            {t("quoteCosting.addOperation")}
          </button>
        </div>
        <MaterialItems page={page} line={line} items={items} setItems={setItems} unpriced={fromDrawing.unpriced} />

        <h3 className="wide">{t("quoteCosting.labourTitle")}</h3>
        <div className="wide" role="group" aria-label={t("quoteCosting.labourOf", { n })}>
          <p className="muted">{t("quoteCosting.labourHelp")}</p>
          {labourRoles.length === 0 && <p className="muted">{t("quoteCosting.noLabourRoles", { date: page.quote_date })}</p>}
          {fromDrawing.labourGaps.length > 0 && (
            <div className="notice" role="note">
              {t("quoteCosting.drawing.labourGaps")}
              <ul>
                {fromDrawing.labourGaps.map((x, i) => (
                  <li key={i}>{x}</li>
                ))}
              </ul>
            </div>
          )}
          {labour.map((x, row) => {
            const change = (patch: Partial<typeof x>) => setLabour((now) => now.map((y, r) => (r === row ? { ...y, ...patch } : y)));
            const r = String(row + 1);
            return (
              <div key={row} className="inline-form">
                <label>
                  {t("quoteCosting.labourRole")}
                  <select aria-label={t("quoteCosting.labourRoleOf", { r })} value={x.role} onChange={(e) => change({ role: e.target.value })}>
                    <option value="">—</option>
                    {labourRoles.map((role) => (
                      <option key={role.id} value={role.id}>
                        {codeAndName(role.code, role.name)} ({t("quoteCosting.perHour", { rate: formatDecimal(role.rate) })})
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  {t("quoteCosting.labourWork")}
                  <input value={x.description} maxLength={100} onChange={(e) => change({ description: e.target.value })} />
                </label>
                <label>
                  {t("quoteCosting.labourHours")}
                  <input inputMode="decimal" className="num" aria-label={t("quoteCosting.labourHoursOf", { r })} value={x.hours} onChange={(e) => change({ hours: e.target.value })} />
                </label>
                <label>
                  <input type="checkbox" checked={x.per_order} onChange={(e) => change({ per_order: e.target.checked })} /> {t("quoteCosting.forOrder")}
                </label>
                <button type="button" className="small secondary" onClick={() => setLabour((now) => now.filter((_, i) => i !== row))}>
                  {t("vouchers.removeLine")}
                </button>
              </div>
            );
          })}
          <button type="button" className="small secondary" onClick={() => setLabour((now) => [...now, { role: "", hours: "", description: "", per_order: false }])}>
            {t("quoteCosting.addLabour")}
          </button>
        </div>
        </>
      )}
      <label>
        {t("quoteCosting.setupHours")}
        <input inputMode="decimal" className="num" value={values.setup_hours} onChange={(e) => set("setup_hours")(e.target.value)} />
      </label>

      <h3 className="wide">{t("quoteCosting.subcontract")}</h3>
      <div className="wide" role="group" aria-label={t("quoteCosting.subcontractOf", { n })}>
        <p className="muted">{t("quoteCosting.subcontractHelp")}</p>
        {extras.map((extra, row) => {
          const change = (patch: Partial<CostingExtra>) => setExtras((now) => now.map((x, r) => (r === row ? { ...x, ...patch } : x)));
          const r = String(row + 1);
          return (
            <div key={row} className="inline-form">
              <label>
                {t("quoteCosting.what")}
                <input aria-label={t("quoteCosting.whatOf", { r })} value={extra.description} maxLength={100} onChange={(e) => change({ description: e.target.value })} />
              </label>
              <label>
                {t("quoteCosting.amount")}
                <input inputMode="decimal" className="num" aria-label={t("quoteCosting.amountOf", { r })} value={extra.amount} onChange={(e) => change({ amount: e.target.value })} />
              </label>
              <label>
                <input type="checkbox" checked={extra.per_order} onChange={(e) => change({ per_order: e.target.checked })} />{" "}
                {t("quoteCosting.perOrder")}
              </label>
              <button type="button" className="small secondary" onClick={() => setExtras((now) => now.filter((_, i) => i !== row))}>
                {t("vouchers.removeLine")}
              </button>
            </div>
          );
        })}
        <button type="button" className="small secondary" onClick={() => setExtras((now) => [...now, { description: "", amount: "", per_order: false }])}>
          {t("quoteCosting.addSubcontract")}
        </button>
      </div>

      <h3 className="wide">{t("quoteCosting.overheadAndMargin")}</h3>
      <label>
        {t("quoteCosting.overhead")}
        <input inputMode="decimal" className="num" value={values.overhead_pct} placeholder={page.defaults?.overhead_pct} onChange={(e) => set("overhead_pct")(e.target.value)} />
      </label>
      <label>
        {t("quoteCosting.margin")}
        <input inputMode="decimal" className="num" value={values.margin_pct} placeholder={page.defaults?.margin_pct} onChange={(e) => set("margin_pct")(e.target.value)} />
      </label>
      <label className="wide">
        {t("customers.field.notes")}
        <textarea rows={2} value={values.notes} onChange={(e) => set("notes")(e.target.value)} />
      </label>
      <div className="wide">
        <button type="submit" disabled={save.isPending}>
          {t("quoteCosting.save")}
        </button>{" "}
        {c && (
          <button type="button" className="secondary" disabled={remove.isPending} onClick={() => remove.mutate()}>
            {t("quoteCosting.remove")}
          </button>
        )}
        <ErrorLine error={save.error ?? remove.error} />
      </div>
    </form>
  );
}

function CostingSummary({ line }: { line: CostingLine }) {
  const { t } = useTranslation();
  const c = line.costing!;
  return (
    <div>
      <p>
        {c.method === "moulding"
          ? t("quoteCosting.resinUsed", { material: `${c.material?.code ?? ""} ${c.material?.name ?? ""}`, rate: formatDecimal(c.material_rate ?? "0") })
          : c.material
          ? t("quoteCosting.materialUsed", {
              material: `${c.material.code} ${c.material.name}`,
              kg: c.weight_kg,
              rate: formatDecimal(c.material_rate ?? "0"),
            })
          : t("quoteCosting.noMaterial")}
      </p>
      <LastPaidNote lastPaid={c.material_last_paid} />
      {c.method === "moulding" && (
        <p>
          {t("quoteCosting.mouldingSummary", {
            part: formatQuantity(c.part_weight_g),
            runner: formatQuantity(c.runner_weight_g ?? "0"),
            cavities: String(c.cavities ?? 1),
            machine: c.machine?.code ?? "",
            cycle: formatQuantity(c.cycle_time_s),
            rejects: c.reject_pct,
          })}
          {c.masterbatch && ` ${t("quoteCosting.masterbatchSummary", { code: c.masterbatch.code, pct: c.masterbatch_pct })}`}
          {c.tooling !== "none" && ` ${t(`quoteCosting.toolingModes.${c.tooling}`)}${Number(c.tooling_cost) ? `: LKR ${formatDecimal(c.tooling_cost)}` : ""}.`}
        </p>
      )}
      {c.operations.length > 0 && (
        <ul className="changes">
          {c.operations.map((op, i) => (
            <li key={i}>
              {op.machine.code} {op.description && `– ${op.description}`}: {t("quoteCosting.minutesAt", { minutes: formatQuantity(op.minutes), rate: formatDecimal(op.rate) })}
            </li>
          ))}
        </ul>
      )}
      {(c.material_items ?? []).length > 0 && (
        <ul className="changes" aria-label={t("quoteCosting.materialItems")}>
          {c.material_items.map((i, k) => (
            <li key={k}>
              {i.price_basis === "total"
                ? t("quoteCosting.itemTotalSummary", { item: [i.description, i.specification].filter(Boolean).join(" "), cost: formatDecimal(i.unit_cost) })
                : t("quoteCosting.itemSummary", { qty: formatQuantity(i.quantity), unit: i.unit, item: [i.description, i.specification].filter(Boolean).join(" "), cost: formatDecimal(i.unit_cost) })}
              {i.supplier_name && ` · ${t("quoteCosting.fromSupplier", { name: i.supplier_name, ref: [i.supplier_ref, i.supplier_quote_date].filter(Boolean).join(", ") })}`}
              {i.per_order && ` ${t("quoteCosting.perOrderShort")}`}
            </li>
          ))}
        </ul>
      )}
      {(c.labour ?? []).length > 0 && (
        <ul className="changes" aria-label={t("quoteCosting.labourTitle")}>
          {c.labour.map((x, k) => (
            <li key={k}>
              {t("quoteCosting.labourSummary", { role: x.role.name, hours: formatQuantity(x.hours), rate: formatDecimal(x.rate) })}
              {x.description && ` – ${x.description}`}
              {x.per_order && ` ${t("quoteCosting.perOrderShort")}`}
            </li>
          ))}
        </ul>
      )}
      <p className="muted">
        {t("quoteCosting.setupSummary", { hours: c.setup_hours, rate: formatDecimal(c.setup_rate) })} ·{" "}
        {t("quoteCosting.pctSummary", { overhead: c.overhead_pct, margin: c.margin_pct })}
        {c.extras.length > 0 && ` · ${c.extras.map((e) => `${e.description} ${formatDecimal(e.amount)}${e.per_order ? ` ${t("quoteCosting.perOrderShort")}` : ""}`).join(", ")}`}
      </p>
      <p className="muted">{t("quoteCosting.updatedBy", { name: c.updated_by })}</p>
      {c.notes && <p>{c.notes}</p>}
    </div>
  );
}

/** The build-up of one piece: one column for the line's quantity and one per quantity break. */
function Results({ page, line, results }: { page: CostingPage; line: CostingLine; results: CostingResult[] }) {
  const { t } = useTranslation();
  const foreign = page.currency !== "LKR";
  const moulding = line.costing?.method === "moulding";
  const someNonZero = (pick: (r: CostingResult) => string) => results.some((r) => Number(pick(r)) !== 0);
  const rows: [string, (r: CostingResult) => string, boolean?][] = [
    ["material", (r) => formatDecimal(r.material)],
  ];
  if (someNonZero((r) => r.material_items ?? "0")) rows.push(["materialItems", (r) => formatDecimal(r.material_items)]);
  rows.push([moulding ? "machine" : "machining", (r) => formatDecimal(r.machining)]);
  if (someNonZero((r) => r.labour ?? "0")) rows.push(["labour", (r) => formatDecimal(r.labour)]);
  if (moulding) rows.push(["rejects", (r) => formatDecimal(r.rejects)]);
  rows.push(["setup", (r) => formatDecimal(r.setup)]);
  if (someNonZero((r) => r.packing)) rows.push(["packing", (r) => formatDecimal(r.packing)]);
  rows.push(
    ["subcontract", (r) => formatDecimal(r.subcontract)],
    ["directCost", (r) => formatDecimal(r.direct_cost)],
    ["overheadAmount", (r) => formatDecimal(r.overhead)],
    ["cost", (r) => formatDecimal(r.cost), true],
    ["marginAmount", (r) => formatDecimal(r.margin)],
  );
  if (someNonZero((r) => r.tooling)) rows.push(["tooling", (r) => formatDecimal(r.tooling)]);
  rows.push(["suggested", (r) => formatDecimal(r.suggested_price_lkr), true]);
  if (foreign) rows.push(["suggestedIn", (r) => `${page.currency} ${formatDecimal(r.suggested_price)}`, true]);
  const part = Boolean(line.set_line_no);
  const priced = (line.is_set ? (results[0]?.uncosted_parts ?? []).length === 0 : Boolean(line.costing)) && !part;
  if (!part) rows.push(["quoted", (r) => (foreign ? `${page.currency} ${formatDecimal(r.quoted_price)} = ${formatDecimal(r.quoted_price_lkr)}` : formatDecimal(r.quoted_price_lkr))]);
  if (!part) rows.push(["quotedMargin", (r) => (r.quoted_margin_pct === null ? "—" : `${r.quoted_margin_pct}%`), true]);

  // "Use this price" (owner, 19 Nov 2026): the suggested price goes on the quotation line, or
  // on that quantity break, and the quotation is saved again.
  const queryClient = useQueryClient();
  // Owner, 25 Dec 2026: round the price off when wanted (never by itself).
  const [roundTo, setRoundTo] = useState("");
  const [roundMode, setRoundMode] = useState<"nearest" | "up">("nearest");
  const applyPrice = useMutation({
    mutationFn: (quantity: string) =>
      applyCostingPrice(page.quotation_id, line.line_no, quantity, { round_to: roundTo, round_mode: roundMode }),
    onSuccess: (latest) => {
      queryClient.setQueryData([...quotationsKey, "costing", String(page.quotation_id)], latest);
      void queryClient.invalidateQueries({ queryKey: [...quotationsKey, "one", String(page.quotation_id)] });
      void queryClient.invalidateQueries({ queryKey: [...quotationsKey, "list"] });
    },
  });

  return (
    <div className="table-wrap">
      <table aria-label={t("quoteCosting.resultsOf", { n: String(line.line_no) })}>
        <thead>
          <tr>
            <th>{t(line.is_set ? "quoteCosting.perSet" : "quoteCosting.perPiece")}</th>
            {results.map((r) => (
              <th key={r.quantity} className="num">
                {formatQuantity(r.quantity)} {line.unit}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(([key, value, strong]) => (
            <tr key={key}>
              <th scope="row">{t(`quoteCosting.rows.${key}`, { currency: page.currency })}</th>
              {results.map((r) => (
                <td key={r.quantity} className="num">
                  {strong ? <strong>{value(r)}</strong> : value(r)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
        {page.can_edit && priced && (
          <tfoot>
            <tr>
              <th scope="row" />
              {results.map((r) => (
                <td key={r.quantity} className="num">
                  <button
                    type="button"
                    className="secondary"
                    disabled={applyPrice.isPending}
                    aria-label={t("quoteCosting.usePriceFor", { quantity: formatQuantity(r.quantity), unit: line.unit })}
                    onClick={() => applyPrice.mutate(r.quantity)}
                  >
                    {t("quoteCosting.usePrice")}
                  </button>
                </td>
              ))}
            </tr>
          </tfoot>
        )}
      </table>
      {page.can_edit && priced && (
        <div className="toolbar">
          <label>
            {t("quoteCosting.roundTo")}
            <select value={roundTo} onChange={(e) => setRoundTo(e.target.value)}>
              <option value="">{t("quoteCosting.noRounding")}</option>
              {ROUND_STEPS.map((step) => (
                <option key={step} value={step}>
                  {step}
                </option>
              ))}
            </select>
          </label>
          {roundTo && (
            <label>
              {t("quoteCosting.roundHow")}
              <select value={roundMode} onChange={(e) => setRoundMode(e.target.value as "nearest" | "up")}>
                <option value="nearest">{t("quoteCosting.roundNearest")}</option>
                <option value="up">{t("quoteCosting.roundUp")}</option>
              </select>
            </label>
          )}
          <p className="muted">{t(page.sscl_in_price ? "quoteCosting.roundHelpSscl" : "quoteCosting.roundHelp")}</p>
        </div>
      )}
      <ErrorLine error={applyPrice.error} />
      {moulding && results[0].hours_per_1000 && (
        <p className="muted">{t("quoteCosting.hoursPer1000", { hours: results[0].hours_per_1000 })}</p>
      )}
      {results.some((r) => r.below_cost) && (
        <p className="form-error" role="status">
          ⚠ {t("quoteCosting.belowCost", { quantities: results.filter((r) => r.below_cost).map((r) => formatQuantity(r.quantity)).join(", ") })}
        </p>
      )}
    </div>
  );
}

/** Raw material and bought-in parts, typed or loaded from the quotation maker's Excel list. */
function MaterialItems(props: {
  page: CostingPage;
  line: CostingLine;
  items: CostingMaterialItem[];
  setItems: (update: (now: CostingMaterialItem[]) => CostingMaterialItem[]) => void;
  unpriced?: string[];
}) {
  const { t } = useTranslation();
  const { page, line, items, setItems, unpriced = [] } = props;
  const n = String(line.line_no);
  const [loaded, setLoaded] = useState("");
  const load = useMutation({
    mutationFn: (file: File) => readMaterialList(page.quotation_id, line.line_no, file),
    onSuccess: (answer, file) => {
      setItems(() => answer.items);
      setLoaded(t("quoteCosting.loadedItems", { count: answer.items.length, file: file.name }));
    },
  });
  return (
    <>
      <h3 className="wide">{t("quoteCosting.materialItems")}</h3>
      <div className="wide" role="group" aria-label={t("quoteCosting.materialItemsOf", { n })}>
        <p className="muted">{t("quoteCosting.materialItemsHelp")}</p>
        <div className="inline-form">
          <label>
            {t("quoteCosting.loadExcel")}
            <FileInput
              disabled={load.isPending}
              accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) load.mutate(file);
                e.target.value = "";
              }}
            />
          </label>
          <a href={materialTemplateUrl()} download>
            {t("quoteCosting.template")}
          </a>
        </div>
        <p className="muted">{t("quoteCosting.loadExcelHelp")}</p>
        {loaded && <p role="status">{loaded}</p>}
        {unpriced.length > 0 && (
          <div className="notice" role="note">
            {t("quoteCosting.drawing.unpriced")}
            <ul>
              {unpriced.map((x, i) => (
                <li key={i}>{x}</li>
              ))}
            </ul>
          </div>
        )}
        <ErrorLine error={load.error} />
        {page.suppliers && page.suppliers.length > 0 && (
          <datalist id={`suppliers-${n}`}>
            {page.suppliers.map((name) => (
              <option key={name} value={name} />
            ))}
          </datalist>
        )}
        {items.map((item, row) => {
          const change = (patch: Partial<CostingMaterialItem>) => setItems((now) => now.map((x, r) => (r === row ? { ...x, ...patch } : x)));
          const r = String(row + 1);
          const total = item.price_basis === "total";
          return (
            <fieldset key={row} className="material-item">
              <legend>{t("quoteCosting.itemNo", { r })}</legend>
              <div className="inline-form">
                <label>
                  {t("quoteCosting.itemDescription")}
                  <input aria-label={t("quoteCosting.itemDescriptionOf", { r })} value={item.description} maxLength={200} onChange={(e) => change({ description: e.target.value })} />
                </label>
                <label>
                  {t("quoteCosting.itemSpec")}
                  <input value={item.specification} maxLength={200} onChange={(e) => change({ specification: e.target.value })} />
                </label>
                <label>
                  {total ? t("quoteCosting.itemQtyInfo") : t("quoteCosting.itemQty")}
                  <input inputMode="decimal" className="num" aria-label={t("quoteCosting.itemQtyOf", { r })} value={item.quantity} onChange={(e) => change({ quantity: e.target.value })} />
                </label>
                <label>
                  {t("quoteCosting.itemUnit")}
                  <input className="num" value={item.unit} maxLength={20} onChange={(e) => change({ unit: e.target.value })} />
                </label>
                <label>
                  {t("quoteCosting.priceBasis")}
                  <select aria-label={t("quoteCosting.priceBasisOf", { r })} value={item.price_basis ?? "unit"} onChange={(e) => change({ price_basis: e.target.value as "unit" | "total" })}>
                    <option value="unit">{t("quoteCosting.perUnit")}</option>
                    <option value="total">{t("quoteCosting.totalForOrder")}</option>
                  </select>
                </label>
                <label>
                  {total ? t("quoteCosting.itemTotal") : t("quoteCosting.itemCost")}
                  <input
                    inputMode="decimal"
                    className="num"
                    aria-label={total ? t("quoteCosting.itemTotalOf", { r }) : t("quoteCosting.itemCostOf", { r })}
                    value={item.unit_cost}
                    placeholder={t("quoteCosting.enterPrice")}
                    onChange={(e) => change({ unit_cost: e.target.value })}
                  />
                </label>
                {!total && (
                  <label>
                    <input type="checkbox" checked={item.per_order} onChange={(e) => change({ per_order: e.target.checked })} /> {t("quoteCosting.forOrder")}
                  </label>
                )}
                <button type="button" className="small secondary" onClick={() => setItems((now) => now.filter((_, i) => i !== row))}>
                  {t("vouchers.removeLine")}
                </button>
              </div>
              <div className="inline-form">
                <label>
                  {t("quoteCosting.supplier")}
                  <input
                    aria-label={t("quoteCosting.supplierOf", { r })}
                    list={`suppliers-${n}`}
                    value={item.supplier_name ?? ""}
                    maxLength={200}
                    placeholder={t("quoteCosting.supplierPlaceholder")}
                    onChange={(e) => change({ supplier_name: e.target.value })}
                  />
                </label>
                <label>
                  {t("quoteCosting.supplierRef")}
                  <input value={item.supplier_ref ?? ""} maxLength={50} onChange={(e) => change({ supplier_ref: e.target.value })} />
                </label>
                <label>
                  {t("quoteCosting.supplierDate")}
                  <input type="date" value={item.supplier_quote_date ?? ""} onChange={(e) => change({ supplier_quote_date: e.target.value || null })} />
                </label>
                <SupplierFile page={page} r={r} value={item.supplier_file ?? null} onChange={(id) => change({ supplier_file: id })} />
              </div>
            </fieldset>
          );
        })}
        <button
          type="button"
          className="small secondary"
          onClick={() => setItems((now) => [...now, { description: "", specification: "", quantity: "", unit: "", unit_cost: "", per_order: false }])}
        >
          {t("quoteCosting.addItem")}
        </button>
      </div>
    </>
  );
}

/** The supplier's quotation behind an item's price (owner, 25 Dec 2026): picked from the
 * quotation's supplier quotations, or uploaded here. Internal: never emailed to the customer. */
function SupplierFile({ page, r, value, onChange }: { page: CostingPage; r: string; value: number | null; onChange: (id: number | null) => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const upload = useMutation({
    mutationFn: (file: File) => uploadQuotationFile(page.quotation_id, file, null, true),
    onSuccess: (detail) => {
      const added = detail.files.filter((f) => f.is_supplier_quote).sort((a, b) => b.id - a.id)[0];
      if (added) onChange(added.id);
      void queryClient.invalidateQueries({ queryKey: [...quotationsKey, "costing"] });
    },
  });
  const files = page.supplier_files ?? [];
  return (
    <>
      <label>
        {t("quoteCosting.supplierFile")}
        <select aria-label={t("quoteCosting.supplierFileOf", { r })} value={value ?? ""} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}>
          <option value="">—</option>
          {files.map((f) => (
            <option key={f.id} value={f.id}>
              {f.name}
            </option>
          ))}
        </select>
      </label>
      {value && (
        <a href={quotationFileUrl(page.quotation_id, value)} target="_blank" rel="noreferrer">
          {t("quoteCosting.openFile")}
        </a>
      )}
      {page.can_edit && (
        <label>
          {t("quoteCosting.uploadSupplierFile")}
          <FileInput
            aria-label={t("quoteCosting.uploadSupplierFileOf", { r })}
            disabled={upload.isPending}
            accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) upload.mutate(file);
              e.target.value = "";
            }}
          />
        </label>
      )}
      <ErrorLine error={upload.error} />
    </>
  );
}

/** Claude reads the line's drawings and proposes operations, setup and labour (owner, 24 Dec
 * 2026). Nothing is saved until the quotation maker has checked the form and saved it. */
function DrawingPanel({ page, line, onUse }: { page: CostingPage; line: CostingLine; onUse: (proposal: DrawingProposal) => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const key = [...quotationsKey, "drawing", String(page.quotation_id), line.line_no];
  const [notes, setNotes] = useState("");
  const [control, setControl] = useState<MachineControl>("any");
  const [ticked, setTicked] = useState<number[]>([]);
  const [used, setUsed] = useState(false);
  const state = useQuery({
    queryKey: key,
    queryFn: () => getDrawingAnalysis(page.quotation_id, line.line_no),
    enabled: page.drawing_analysis,
    refetchInterval: (query) => (query.state.data?.analysis?.status === "pending" ? 4000 : false),
  });
  const ask = useMutation({
    mutationFn: () => askDrawingAnalysis(page.quotation_id, line.line_no, notes, control, ticked),
    onSuccess: (latest) => {
      setUsed(false);
      queryClient.setQueryData(key, latest);
    },
  });
  if (page.default_method !== "machining") return null;
  const analysis = state.data?.analysis;
  const result = analysis?.status === "done" ? analysis.result : null;
  return (
    <section className="wide panel" aria-label={t("quoteCosting.drawing.title")}>
      <h3>{t("quoteCosting.drawing.title")}</h3>
      {!page.drawing_analysis ? (
        <p className="muted">{t("quoteCosting.drawing.notSetUp")}</p>
      ) : (
        <>
          <p className="muted">
            {t("quoteCosting.drawing.help")} {t("quoteCosting.drawing.sent")}
          </p>
          <label>
            {t("quoteCosting.drawing.notes")}
            <textarea rows={2} value={notes} maxLength={2000} placeholder={t("quoteCosting.drawing.notesPlaceholder")} onChange={(e) => setNotes(e.target.value)} />
          </label>
          <MachinesForTheJob
            sections={state.data?.sections ?? []}
            control={control}
            ticked={ticked}
            onControl={setControl}
            onTicked={setTicked}
          />
          <p>
            <button type="button" className="secondary" disabled={ask.isPending || analysis?.status === "pending"} onClick={() => ask.mutate()}>
              {analysis ? t("quoteCosting.drawing.askAgain") : t("quoteCosting.drawing.ask")}
            </button>
          </p>
          <ErrorLine error={ask.error ?? state.error} />
          {analysis && (
            <div>
              <p className="muted">
                {t("quoteCosting.drawing.by", { name: analysis.requested_by, when: formatDateTime(analysis.requested_at) })}
        {analysis.model && ` · ${t("quoteCosting.drawing.model", { model: modelName(analysis.model) })}`}
                {analysis.files.length > 0 && ` · ${t("quoteCosting.drawing.read", { files: analysis.files.join(", ") })}`}
              </p>
              <ChoiceWas choice={analysis.machine_choice} />
              {analysis.skipped.map((s) => (
                <p key={s.file} className="notice">
                  {t("quoteCosting.drawing.skipped", { file: s.file, reason: s.reason })}
                </p>
              ))}
              {analysis.status === "pending" && <p role="status">{t("quoteCosting.drawing.working")}</p>}
              {analysis.status === "failed" && (
                <p className="form-error" role="alert">
                  {t("quoteCosting.drawing.failed", { error: analysis.error })}
                </p>
              )}
              {result && <Proposal result={result} />}
              {result && (
                <p>
                  <button
                    type="button"
                    disabled={result.operations.length === 0 && result.labour.length === 0}
                    onClick={() => {
                      onUse(result);
                      setUsed(true);
                    }}
                  >
                    {t("quoteCosting.drawing.use")}
                  </button>
                </p>
              )}
              {used && (
                <p className="notice" role="status">
                  {t("quoteCosting.drawing.used")}
                </p>
              )}
            </div>
          )}
          <EarlierReadings state={state.data} />
        </>
      )}
    </section>
  );
}

/** One of Claude's readings as it was recorded: who asked, when, their notes and the answer. */
/** "claude-opus-5-6" as people say it: "Claude Opus 5.6". */
function modelName(id: string): string {
  const parts = id.split("-");
  const words = parts.filter((p) => !/^\d+$/.test(p)).map((p) => p.charAt(0).toUpperCase() + p.slice(1));
  const version = parts.filter((p) => /^\d+$/.test(p)).join(".");
  return [...words, version].filter(Boolean).join(" ");
}

/** Which machines the job may use (owner, 25 Dec 2026): CNC only, manual only or either, and
 * optionally particular sections. Claude is offered only those machines. */
function MachinesForTheJob({
  sections,
  control,
  ticked,
  onControl,
  onTicked,
}: {
  sections: MachineSection[];
  control: MachineControl;
  ticked: number[];
  onControl: (control: MachineControl) => void;
  onTicked: (ids: number[]) => void;
}) {
  const { t } = useTranslation();
  const fits = (s: MachineSection) => control === "any" || s.category === control;
  const shown = sections.filter(fits);
  const unset = sections.filter((s) => !s.category);
  return (
    <fieldset>
      <legend>{t("quoteCosting.drawing.machines.title")}</legend>
      <label>
        {t("quoteCosting.drawing.machines.control")}
        <select
          value={control}
          onChange={(e) => {
            const next = e.target.value as MachineControl;
            onControl(next);
            // A ticked section of the other kind no longer applies.
            onTicked(ticked.filter((id) => sections.some((s) => s.id === id && (next === "any" || s.category === next))));
          }}
        >
          <option value="any">{t("quoteCosting.drawing.machines.any")}</option>
          <option value="cnc">{t("quoteCosting.drawing.machines.cnc")}</option>
          <option value="manual">{t("quoteCosting.drawing.machines.manual")}</option>
        </select>
      </label>
      {shown.length > 0 && (
        <>
          <p className="muted">{t("quoteCosting.drawing.machines.typesHelp")}</p>
          {shown.map((s) => (
            <label key={s.id} className="check">
              <input
                type="checkbox"
                checked={ticked.includes(s.id)}
                onChange={(e) => onTicked(e.target.checked ? [...ticked, s.id] : ticked.filter((id) => id !== s.id))}
              />{" "}
              {s.name}
            </label>
          ))}
        </>
      )}
      {unset.length > 0 && (
        <p className="notice">
          {t("quoteCosting.drawing.machines.unset", { names: unset.map((s) => s.name).join(", ") })} <Link to="/settings/factory">{t("quoteCosting.drawing.machines.factory")}</Link>
        </p>
      )}
    </fieldset>
  );
}

function ChoiceWas({ choice }: { choice: MachineChoice | undefined }) {
  const { t } = useTranslation();
  if (!choice || (choice.control === "any" && choice.sections.length === 0)) return null;
  const kind = t(`quoteCosting.drawing.machines.${choice.control}`);
  const names = choice.sections.map((s) => s.name).join(", ");
  return <p className="muted">{t("quoteCosting.drawing.machines.were", { machines: names ? `${kind}: ${names}` : kind })}</p>;
}

function Reading({ analysis }: { analysis: DrawingAnalysis }) {
  const { t } = useTranslation();
  return (
    <div>
      <p className="muted">
        {t("quoteCosting.drawing.by", { name: analysis.requested_by, when: formatDateTime(analysis.requested_at) })}
        {analysis.model && ` · ${t("quoteCosting.drawing.model", { model: modelName(analysis.model) })}`}
        {analysis.files.length > 0 && ` · ${t("quoteCosting.drawing.read", { files: analysis.files.join(", ") })}`}
      </p>
      {analysis.instructions && <p className="muted">{t("quoteCosting.drawing.notesWere", { notes: analysis.instructions })}</p>}
      <ChoiceWas choice={analysis.machine_choice} />
      {analysis.status === "failed" && <p className="form-error">{t("quoteCosting.drawing.failed", { error: analysis.error })}</p>}
      {analysis.status === "pending" && <p role="status">{t("quoteCosting.drawing.working")}</p>}
      {analysis.status === "done" && analysis.result && <Proposal result={analysis.result} />}
    </div>
  );
}

/** Earlier readings, kept as they were, and for a revision or copy a link back to the
 * readings of the quotation it came from (owner, 25 Dec 2026). */
function EarlierReadings({ state }: { state: DrawingAnalysisState | undefined }) {
  const { t } = useTranslation();
  const earlier = state?.earlier ?? [];
  return (
    <>
      {earlier.length > 0 && (
        <>
          <h4>{t("quoteCosting.drawing.earlier", { count: earlier.length })}</h4>
          {earlier.map((a) => (
            <details key={a.id}>
              <summary>
                {formatDateTime(a.requested_at)} · {a.requested_by}
                {a.instructions && ` · ${a.instructions}`}
                {a.status === "failed" && ` · ${t("quoteCosting.drawing.failedShort")}`}
              </summary>
              <Reading analysis={a} />
            </details>
          ))}
        </>
      )}
      {state?.original && (
        <p className="muted">
          {t("quoteCosting.drawing.originalBefore")} <Link to={`/quotations/${state.original.id}/costing`}>{t("quoteCosting.drawing.original", { label: state.original.label })}</Link>
        </p>
      )}
    </>
  );
}

/** After the draft (submitted, approved or sent): Claude's readings, read-only. */
function SavedReadings({ page, line }: { page: CostingPage; line: CostingLine }) {
  const { t } = useTranslation();
  const state = useQuery({
    queryKey: [...quotationsKey, "drawing", String(page.quotation_id), line.line_no],
    queryFn: () => getDrawingAnalysis(page.quotation_id, line.line_no),
  });
  const data = state.data;
  if (!data || (!data.analysis && !(data.earlier ?? []).length && !data.original)) return null;
  return (
    <section className="wide panel" aria-label={t("quoteCosting.drawing.savedTitle")}>
      <h3>{t("quoteCosting.drawing.savedTitle")}</h3>
      <p className="muted">{t("quoteCosting.drawing.savedHelp")}</p>
      {data.analysis && <Reading analysis={data.analysis} />}
      <EarlierReadings state={data} />
    </section>
  );
}

function Proposal({ result }: { result: DrawingProposal }) {
  const { t } = useTranslation();
  const list = (title: string, entries: ReactNode[], className?: string) =>
    entries.length > 0 && (
      <>
        <h4>{title}</h4>
        <ul className={className ?? "changes"}>
          {entries.map((entry, i) => (
            <li key={i}>{entry}</li>
          ))}
        </ul>
      </>
    );
  return (
    <div>
      <p>{result.summary}</p>
      {result.part.description && (
        <p className="muted">
          {t("quoteCosting.drawing.partLine", {
            description: result.part.description,
            material: result.part.material ?? "",
            size: result.part.overall_size ?? "",
          })}
          {result.part.critical_features && <> · {t("quoteCosting.drawing.critical", { features: result.part.critical_features })}</>}
        </p>
      )}
      {list(
        t("quoteCosting.drawing.operations"),
        result.operations.map((op) => (
          <>
            {t("quoteCosting.drawing.opLine", {
              machine: op.machine.code,
              description: op.description,
              setup: formatQuantity(op.setup_hours),
              minutes: formatQuantity(op.minutes),
            })}
            {op.reason && <span className="muted"> ({op.reason})</span>}
          </>
        )),
      )}
      {result.operations.length > 0 && <p className="muted">{t("quoteCosting.drawing.setupTotal", { hours: result.setup_hours })}</p>}
      {list(
        t("quoteCosting.drawing.materials"),
        (result.materials ?? []).map((x) =>
          t("quoteCosting.drawing.materialLine", {
            qty: formatQuantity(x.quantity),
            unit: x.unit,
            item: [x.description, x.specification].filter(Boolean).join(", "),
            price: x.unit_cost ? t("quoteCosting.drawing.pricePer", { cost: formatDecimal(x.unit_cost), unit: x.unit }) : t("quoteCosting.drawing.noPrice"),
          }),
        ),
      )}
      {list(t("quoteCosting.drawing.labourGapsTitle"), result.labour_without_role ?? [], "changes notice")}
      {list(
        t("quoteCosting.drawing.labour"),
        result.labour.map((x) =>
          t("quoteCosting.drawing.labourLine", {
            role: x.role.name,
            description: x.description,
            hours: formatQuantity(x.hours),
            per: x.per_order ? t("quoteCosting.drawing.perOrder") : t("quoteCosting.drawing.perPiece"),
          }),
        ),
      )}
      {list(t("quoteCosting.drawing.assumptions"), result.assumptions)}
      {list(t("quoteCosting.drawing.questions"), result.questions)}
      {list(t("quoteCosting.drawing.warnings"), result.warnings)}
    </div>
  );
}
