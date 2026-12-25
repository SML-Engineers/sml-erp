import { useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";

import { ApiError } from "../api/client";
import {
  availabilityKey,
  getAvailability,
  listAvailability,
  type AvailabilityFigures,
  type AvailabilityRow,
} from "../api/stockAvailability";
import DataTable from "../components/DataTable";
import { formatQuantity } from "../lib/decimal";
import Downloadable from "../components/Downloadable";

/** A quantity, shown as short (accent colour) when it is below zero. */
function Qty({ value, unit }: { value: string; unit?: string }) {
  const short = value.trim().startsWith("-");
  const text = `${formatQuantity(value)}${unit ? ` ${unit}` : ""}`;
  return short ? <strong className="qty-short">{text}</strong> : <>{text}</>;
}

const quantityColumn = (id: keyof AvailabilityFigures, header: string) => ({
  id,
  header,
  money: true,
  noTotal: true,
  value: (r: AvailabilityRow) => r[id],
  cell: (r: AvailabilityRow) => <Qty value={r[id]} />,
});

/** Stock free to promise (owner, 25 Dec 2026, from the SAP review): per item and division,
 * what is in stock, already promised to production and sales orders, coming in, and really
 * free; and for one item the dated list behind it, with the date a quantity is free from. */
export default function StockAvailabilityPage() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const short = params.get("short") ?? "";
  const category = params.get("category") ?? "";
  const item = params.get("item") ?? "";
  const division = params.get("division") ?? "";
  const rows = useQuery({
    queryKey: [...availabilityKey, "list", short, category],
    queryFn: () => listAvailability({ short, category }),
  });
  const set = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [name, value] of Object.entries(changes)) {
      if (value) next.set(name, value);
      else next.delete(name);
    }
    setParams(next, { replace: true });
  };
  const exportQuery = new URLSearchParams({ ...(short ? { short } : {}), ...(category ? { category } : {}) }).toString();

  return (
    <main className="page">
      <h1>{t("atp.title")}</h1>
      <p className="muted">{t("atp.help")}</p>
      <div className="toolbar">
        <label className="check">
          <input type="checkbox" checked={short === "1"} onChange={(e) => set({ short: e.target.checked ? "1" : "" })} />
          {t("atp.shortOnly")}
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={category === "finished"}
            onChange={(e) => set({ category: e.target.checked ? "finished" : "" })}
          />
          {t("atp.partsOnly")}
        </label>
        <Downloadable>
          <span className="export-links">
            <a href={`/api/v1/stock-availability/?export=xlsx${exportQuery ? `&${exportQuery}` : ""}`}>Excel</a> ·{" "}
            <a href={`/api/v1/stock-availability/?export=pdf${exportQuery ? `&${exportQuery}` : ""}`}>PDF</a>
          </span>
        </Downloadable>
      </div>
      {item && division && <ItemDetail item={item} division={division} onClose={() => set({ item: "", division: "" })} />}
      {rows.error ? (
        <p className="form-error" role="alert">
          {rows.error instanceof ApiError && rows.error.detail ? rows.error.detail : t("common.error")}
        </p>
      ) : null}
      {rows.data && (
        <DataTable
          label={t("atp.title")}
          rows={rows.data.rows}
          rowKey={(r) => `${r.item.id}-${r.division}`}
          emptyText={short ? t("atp.noneShort") : t("atp.none")}
          columns={[
            {
              id: "item",
              header: t("po.item"),
              value: (r) => `${r.item.code} ${r.item.name}`,
              cell: (r) => (
                <button
                  type="button"
                  className="link-button"
                  onClick={() => set({ item: String(r.item.id), division: r.division })}
                >
                  <span className="mono">{r.item.code}</span> {r.item.name}
                </button>
              ),
            },
            { id: "division", header: t("atp.division"), value: (r) => r.division },
            { id: "unit", header: t("items.unit"), value: (r) => r.item.unit },
            quantityColumn("in_stock", t("atp.inStock")),
            quantityColumn("promised", t("atp.promised")),
            quantityColumn("coming", t("atp.coming")),
            quantityColumn("free_now", t("atp.freeNow")),
            quantityColumn("free", t("atp.free")),
          ]}
        />
      )}
    </main>
  );
}

function ItemDetail({ item, division, onClose }: { item: string; division: string; onClose: () => void }) {
  const { t } = useTranslation();
  const [typed, setTyped] = useState("");
  const [asked, setAsked] = useState("");
  const detail = useQuery({
    queryKey: [...availabilityKey, "detail", item, division, asked],
    queryFn: () => getAvailability(item, division, asked),
  });
  const check = (event: FormEvent) => {
    event.preventDefault();
    setAsked(typed.trim());
  };
  const d = detail.data;
  const tiles: [keyof AvailabilityFigures, string][] = [
    ["in_stock", t("atp.inStock")],
    ["waiting_qc", t("atp.waitingQc")],
    ["on_order", t("atp.onOrder")],
    ["requested", t("atp.requested")],
    ["being_made", t("atp.beingMade")],
    ["for_production", t("atp.forProduction")],
    ["for_sales", t("atp.forSales")],
    ["free_now", t("atp.freeNow")],
    ["free", t("atp.free")],
  ];

  return (
    <section className="panel" aria-label={t("atp.detail")}>
      <div className="toolbar">
        <h2>
          {d ? (
            <>
              <span className="mono">{d.item.code}</span> {d.item.name} · {d.division}
            </>
          ) : (
            t("atp.detail")
          )}
        </h2>
        <button type="button" className="small secondary" onClick={onClose}>
          {t("atp.close")}
        </button>
      </div>
      {detail.error ? (
        <p className="form-error" role="alert">
          {detail.error instanceof ApiError && detail.error.detail ? detail.error.detail : t("common.error")}
        </p>
      ) : null}
      {d && (
        <>
          <div className="tiles compact">
            {tiles.map(([key, label]) => (
              <div key={key} className={`tile${d.figures[key].startsWith("-") ? " attention" : ""}`}>
                <span className="tile-label">{label}</span>
                <span className="tile-figure">
                  <Qty value={d.figures[key]} unit={d.item.unit} />
                </span>
              </div>
            ))}
          </div>
          <form className="toolbar" onSubmit={check}>
            <label>
              {t("atp.ask")}
              <input inputMode="decimal" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={d.item.unit} />
            </label>
            <button type="submit" className="small">
              {t("atp.check")}
            </button>
          </form>
          {d.promise && (
            <p role="status" className={d.promise.possible ? undefined : "form-error"}>
              {!d.promise.possible
                ? t("atp.answerNo", { quantity: formatQuantity(d.promise.quantity), unit: d.item.unit })
                : d.promise.date === null
                  ? t("atp.answerUndated", { quantity: formatQuantity(d.promise.quantity), unit: d.item.unit })
                  : d.promise.date <= d.today
                    ? t("atp.answerToday", { quantity: formatQuantity(d.promise.quantity), unit: d.item.unit })
                    : t("atp.answerFrom", { quantity: formatQuantity(d.promise.quantity), unit: d.item.unit, date: d.promise.date })}
            </p>
          )}
          <p className="muted">{t("atp.eventsHelp")}</p>
          <div className="table-wrap">
            <table aria-label={t("atp.events")}>
              <thead>
                <tr>
                  <th>{t("atp.date")}</th>
                  <th>{t("atp.what")}</th>
                  <th>{t("atp.document")}</th>
                  <th className="num">{t("atp.change")}</th>
                  <th className="num">{t("atp.balance")}</th>
                </tr>
              </thead>
              <tbody>
                {d.events.map((e, i) => (
                  <tr key={i}>
                    <td>{e.date ?? t("atp.noDate")}</td>
                    <td>
                      {t(`atp.kinds.${e.kind}`)}
                      {e.note && <div className="muted">{e.note}</div>}
                    </td>
                    <td>{e.link ? <Link to={e.link}>{e.document}</Link> : e.document}</td>
                    <td className="num">
                      <Qty value={e.quantity} />
                    </td>
                    <td className="num">
                      <Qty value={e.balance} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}
