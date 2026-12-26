import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { deletePack, listPacks, type PackItem, type PackPage, packsKey, type ReportPack, savePack } from "../api/accountantReports";
import { ApiError } from "../api/client";

const WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];

function ErrorLine({ error }: { error: unknown }) {
  const { t } = useTranslation();
  if (!error) return null;
  return (
    <p className="form-error" role="alert">
      {error instanceof ApiError && error.detail ? error.detail : t("common.error")}
    </p>
  );
}

/** Report packs (owner, 25 Dec 2026, QuickBooks' "memorised report groups" and "commented
 * reports"): a named set of reports for one moving period, emailed together as Excel or PDF
 * files with a note, on a schedule. Each person gets only the reports their own access
 * allows. */
export default function ReportPacksPage() {
  const { t } = useTranslation();
  const page = useQuery({ queryKey: packsKey, queryFn: listPacks });
  const [editing, setEditing] = useState<ReportPack | "new" | null>(null);
  const data = page.data;
  return (
    <main className="page">
      <h1>{t("packs.title")}</h1>
      <p className="muted">{t("packs.help")}</p>
      <ErrorLine error={page.error} />
      {data && (
        <section className="panel" aria-label={t("packs.mine")}>
          <div className="toolbar">
            <h2>{t("packs.mine")}</h2>
            <button type="button" onClick={() => setEditing("new")}>
              {t("packs.new")}
            </button>
          </div>
          {data.packs.length === 0 && <p className="muted">{t("packs.none")}</p>}
          {data.packs.length > 0 && (
            <div className="table-wrap">
              <table aria-label={t("packs.mine")}>
                <thead>
                  <tr>
                    <th>{t("packs.name")}</th>
                    <th>{t("packs.reports")}</th>
                    <th>{t("packs.when")}</th>
                    <th>{t("packs.to")}</th>
                    <th>{t("packs.lastSent")}</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {data.packs.map((p) => (
                    <tr key={p.id}>
                      <td>{p.name}</td>
                      <td>{p.item_labels.join(", ")}</td>
                      <td>
                        {p.is_active ? p.description : t("packs.paused")} · {data.periods.find((x) => x.key === p.period)?.label ?? p.period} ·{" "}
                        {p.format === "pdf" ? "PDF" : "Excel"}
                      </td>
                      <td>{p.recipient_names.join(", ")}</td>
                      <td>
                        {p.last_sent_on ?? ""}
                        {p.last_result && <div className="muted">{p.last_result}</div>}
                      </td>
                      <td>
                        <button type="button" className="secondary small" onClick={() => setEditing(p)}>
                          {t("packs.edit")}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
      {data && editing && <PackForm key={editing === "new" ? "new" : editing.id} page={data} pack={editing === "new" ? null : editing} onDone={() => setEditing(null)} />}
    </main>
  );
}

function PackForm({ page, pack, onDone }: { page: PackPage; pack: ReportPack | null; onDone: () => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [name, setName] = useState(pack?.name ?? "");
  const [items, setItems] = useState<PackItem[]>(pack?.items ?? []);
  const [period, setPeriod] = useState(pack?.period ?? "last_month");
  const [format, setFormat] = useState<"xlsx" | "pdf">(pack?.format ?? "pdf");
  const [note, setNote] = useState(pack?.note ?? "");
  const [frequency, setFrequency] = useState<string>(pack?.frequency ?? "monthly");
  const [weekday, setWeekday] = useState(pack?.weekday ?? 0);
  const [day, setDay] = useState(pack?.day_of_month ?? 1);
  const [chosen, setChosen] = useState<number[]>(pack?.recipients ?? []);
  const [active, setActive] = useState(pack?.is_active ?? true);
  const done = () => {
    void queryClient.invalidateQueries({ queryKey: packsKey });
    onDone();
  };
  const save = useMutation({
    mutationFn: () =>
      savePack(pack?.id ?? null, {
        name,
        items,
        period,
        format,
        note,
        frequency,
        weekday: frequency === "weekly" ? weekday : null,
        day_of_month: frequency === "monthly" ? day : null,
        recipients: chosen,
        is_active: active,
      }),
    onSuccess: done,
  });
  const remove = useMutation({ mutationFn: () => deletePack(pack!.id), onSuccess: done });
  const has = (key: string) => items.some((i) => i.report === key);
  const toggleReport = (key: string) => setItems(has(key) ? items.filter((i) => i.report !== key) : [...items, { report: key, options: {} }]);
  const setOption = (key: string, option: string, value: string) =>
    setItems(items.map((i) => (i.report === key ? { ...i, options: value ? { ...i.options, [option]: value } : Object.fromEntries(Object.entries(i.options).filter(([k]) => k !== option)) } : i)));
  const togglePerson = (id: number) => setChosen(chosen.includes(id) ? chosen.filter((x) => x !== id) : [...chosen, id]);
  return (
    <section className="panel" aria-label={pack ? t("packs.editTitle") : t("packs.new")}>
      <h2>{pack ? t("packs.editTitle") : t("packs.new")}</h2>
      <div className="form-grid">
        <label>
          {t("packs.name")}
          <input value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label>
          {t("packs.period")}
          <select value={period} onChange={(e) => setPeriod(e.target.value)}>
            {page.periods.map((p) => (
              <option key={p.key} value={p.key}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t("packs.format")}
          <select value={format} onChange={(e) => setFormat(e.target.value as "xlsx" | "pdf")}>
            <option value="pdf">PDF</option>
            <option value="xlsx">Excel</option>
          </select>
        </label>
      </div>
      <fieldset>
        <legend>{t("packs.reports")}</legend>
        <div className="checks">
          {page.reports.map((r) => (
            <div key={r.key}>
              <label className="check">
                <input type="checkbox" checked={has(r.key)} onChange={() => toggleReport(r.key)} /> {r.label}
              </label>
              {has(r.key) &&
                Object.entries(r.options).map(([option, values]) => (
                  <label key={option} className="inline">
                    {t(`packs.options.${option}`, { defaultValue: option })}{" "}
                    <select
                      aria-label={`${r.label}: ${t(`packs.options.${option}`, { defaultValue: option })}`}
                      value={items.find((i) => i.report === r.key)?.options[option] ?? ""}
                      onChange={(e) => setOption(r.key, option, e.target.value)}
                    >
                      {values.map((v) => (
                        <option key={v} value={v}>
                          {v ? t(`packs.values.${v}`, { defaultValue: v }) : t("packs.values.none")}
                        </option>
                      ))}
                    </select>
                  </label>
                ))}
            </div>
          ))}
        </div>
      </fieldset>
      <label>
        {t("packs.note")}
        <textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder={t("packs.notePlaceholder")} />
      </label>
      <div className="form-grid">
        <label>
          {t("rb.frequency")}
          <select value={frequency} onChange={(e) => setFrequency(e.target.value)}>
            <option value="daily">{t("rb.daily")}</option>
            <option value="weekly">{t("rb.weekly")}</option>
            <option value="monthly">{t("rb.monthly")}</option>
          </select>
        </label>
        {frequency === "weekly" && (
          <label>
            {t("rb.weekday")}
            <select value={weekday} onChange={(e) => setWeekday(Number(e.target.value))}>
              {WEEKDAYS.map((w, i) => (
                <option key={w} value={i}>
                  {t(`rb.days.${w}`)}
                </option>
              ))}
            </select>
          </label>
        )}
        {frequency === "monthly" && (
          <label>
            {t("rb.dayOfMonth")}
            <select value={day} onChange={(e) => setDay(Number(e.target.value))}>
              {Array.from({ length: 28 }, (_, i) => i + 1).map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </select>
          </label>
        )}
        <label className="check">
          <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> {t("rb.scheduleOn")}
        </label>
      </div>
      <fieldset>
        <legend>{t("rb.sendTo")}</legend>
        <div className="checks">
          {page.people.map((p) => (
            <label key={p.id} className="check">
              <input type="checkbox" checked={chosen.includes(p.id)} onChange={() => togglePerson(p.id)} /> {p.name}
            </label>
          ))}
        </div>
      </fieldset>
      <p className="muted">{t("packs.accessNote")}</p>
      {page.mailbox_ready === false && <p className="notice notice-warn">{t("packs.mailboxNotReady")}</p>}
      <div className="row-actions">
        <button type="button" disabled={save.isPending || !name.trim() || items.length === 0 || chosen.length === 0} onClick={() => save.mutate()}>
          {t("packs.save")}
        </button>
        <button type="button" className="secondary" onClick={onDone}>
          {t("common.cancel")}
        </button>
        {pack && (
          <button type="button" className="secondary" disabled={remove.isPending} onClick={() => remove.mutate()}>
            {t("packs.delete")}
          </button>
        )}
      </div>
      <ErrorLine error={save.error ?? remove.error} />
    </section>
  );
}
