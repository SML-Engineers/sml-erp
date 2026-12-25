import { useEffect, useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { formatDecimal } from "../../lib/decimal";

/**
 * Small SVG charts for the company snapshot (owner, 25 Dec 2026). No chart library: each chart
 * is plain SVG with a figure on hover or focus, a legend when there is more than one series,
 * and a table of the same figures one click away, so nothing is shown by colour alone.
 *
 * Figures arrive as decimal text (CLAUDE.md rule 1). Numbers are used only to work out the
 * size of a bar; every figure shown is the text from the server.
 */

export interface Series {
  key: string;
  label: string;
  /** A --color-chart-… name from styles.css (light and dark versions). */
  color: string;
}

export interface Column {
  label: string;
  /** A longer name for the tooltip and the table (e.g. "December 2026"). */
  title?: string;
  values: Record<string, string | null>;
  link?: string;
}

/** The drawn width of the chart, so its text stays the same size on a phone and a desk. */
function useWidth(fallback: number) {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(fallback);
  useEffect(() => {
    const node = ref.current;
    if (!node || typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(([entry]) => {
      const w = Math.round(entry.contentRect.width);
      if (w > 0) setWidth(w);
    });
    watch.observe(node);
    return () => watch.disconnect();
  }, []);
  return [ref, width] as const;
}

const size = (value: string | null | undefined) => (value ? Number(value) : 0);

/** Round numbers for the axis: 0, 2, 4 … or 0, 50, 100 … */
function ticks(max: number, min: number): number[] {
  const span = Math.max(max - min, 1);
  const raw = span / 4;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= raw) ?? raw;
  const out: number[] = [];
  for (let v = Math.floor(min / step) * step; v <= max + step * 0.001; v += step) out.push(Number(v.toFixed(6)));
  if (out[out.length - 1] < max) out.push(out[out.length - 1] + step);
  return out;
}

/** "12,500,000.00" on the axis takes too much room: 12.5m, 840k. */
export function shortAmount(value: number): string {
  const a = Math.abs(value);
  const sign = value < 0 ? "-" : "";
  if (a >= 1_000_000) return `${sign}${Number((a / 1_000_000).toFixed(1))}m`;
  if (a >= 1_000) return `${sign}${Number((a / 1_000).toFixed(1))}k`;
  return `${sign}${Number(a.toFixed(1))}`;
}

function Legend({ series }: { series: Series[] }) {
  if (series.length < 2) return null;
  return (
    <ul className="chart-legend">
      {series.map((s) => (
        <li key={s.key}>
          <span className="chart-swatch" style={{ background: `var(${s.color})` }} aria-hidden="true" />
          {s.label}
        </li>
      ))}
    </ul>
  );
}

/** The same figures as a table, for reading exactly, printing and screen readers. */
function FiguresTable({ columns, series, caption }: { columns: Column[]; series: Series[]; caption: string }) {
  const { t } = useTranslation();
  return (
    <details className="chart-table">
      <summary>{t("snap.showFigures")}</summary>
      <table>
        <caption className="visually-hidden">{caption}</caption>
        <thead>
          <tr>
            <th scope="col" />
            {series.map((s) => (
              <th key={s.key} scope="col" className="num">
                {s.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {columns.map((c) => (
            <tr key={c.label}>
              <th scope="row">{c.title ?? c.label}</th>
              {series.map((s) => (
                <td key={s.key} className="num">
                  {c.values[s.key] === null ? "–" : formatDecimal(c.values[s.key])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}

/**
 * Columns side by side for each category (months, years, age bands). A null value is a
 * period still to come: nothing is drawn, rather than a bar of nil.
 */
export function ColumnChart({
  columns,
  series,
  label,
  unit = "LKR",
  height = 200,
}: {
  columns: Column[];
  series: Series[];
  label: string;
  unit?: string;
  height?: number;
}) {
  const id = useId();
  const [active, setActive] = useState<number | null>(null);
  const all = columns.flatMap((c) => series.map((s) => size(c.values[s.key])));
  const max = Math.max(0, ...all);
  const min = Math.min(0, ...all);
  const axis = ticks(max, min);
  const top = axis[axis.length - 1];
  const bottom = axis[0];
  const [box, width] = useWidth(640);
  const left = 44;
  const plot = { x: left, y: 8, w: width - left - 4, h: height - 34 };
  const y = (v: number) => plot.y + plot.h - ((v - bottom) / (top - bottom || 1)) * plot.h;
  const slot = plot.w / Math.max(columns.length, 1);
  const gap = 2;
  const groupWidth = Math.min(slot * 0.72, 22 * series.length + gap * (series.length - 1));
  const barWidth = (groupWidth - gap * (series.length - 1)) / series.length;
  const shown = active === null ? null : columns[active];
  // Leave out every other label (or more) when they would run into each other.
  const widest = Math.max(1, ...columns.map((c) => c.label.length)) * 6.5 + 6;
  const every = Math.max(1, Math.ceil(widest / slot));

  return (
    <figure className="chart" aria-labelledby={`${id}-label`}>
      <figcaption id={`${id}-label`} className="visually-hidden">
        {label}
      </figcaption>
      <Legend series={series} />
      <div className="chart-plot" ref={box}>
        <svg viewBox={`0 0 ${width} ${height}`} width="100%" height={height} role="group" aria-label={label}>
          {axis.map((v) => (
            <g key={v}>
              <line x1={plot.x} x2={plot.x + plot.w} y1={y(v)} y2={y(v)} className={v === 0 ? "chart-zero" : "chart-grid"} />
              <text x={plot.x - 6} y={y(v) + 4} textAnchor="end" className="chart-axis">
                {shortAmount(v)}
              </text>
            </g>
          ))}
          {columns.map((c, i) => {
            const x0 = plot.x + slot * i + (slot - groupWidth) / 2;
            return (
              <g
                key={c.label}
                tabIndex={0}
                role="img"
                aria-label={`${c.title ?? c.label}: ${series
                  .map((s) => `${s.label} ${c.values[s.key] === null ? "–" : formatDecimal(c.values[s.key])}`)
                  .join(", ")}`}
                onMouseEnter={() => setActive(i)}
                onMouseLeave={() => setActive(null)}
                onFocus={() => setActive(i)}
                onBlur={() => setActive(null)}
                className={`chart-group ${active === i ? "active" : ""}`}
              >
                {/* The hit area is the whole slot, wider than the bars. */}
                <rect x={plot.x + slot * i} y={plot.y} width={slot} height={plot.h} className="chart-hit" />
                {series.map((s, k) => {
                  const raw = c.values[s.key];
                  if (raw === null || raw === undefined) return null;
                  const v = size(raw);
                  const y1 = y(Math.max(v, 0));
                  const h = Math.max(Math.abs(y(v) - y(0)), v === 0 ? 0 : 1);
                  return (
                    <rect
                      key={s.key}
                      x={x0 + k * (barWidth + gap)}
                      y={y1}
                      width={barWidth}
                      height={h}
                      rx={Math.min(3, barWidth / 3)}
                      style={{ fill: `var(${s.color})` }}
                    />
                  );
                })}
                {i % every === 0 && (
                  <text x={plot.x + slot * i + slot / 2} y={height - 10} textAnchor="middle" className="chart-axis">
                    {c.label}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
        {shown && (
          <div className="chart-tip" role="status" style={{ left: `${((active! + 0.5) / columns.length) * 100}%` }}>
            <strong>{shown.title ?? shown.label}</strong>
            {series.map((s) => (
              <span key={s.key}>
                <span className="chart-swatch" style={{ background: `var(${s.color})` }} aria-hidden="true" />
                {s.label}: {shown.values[s.key] === null ? "–" : `${unit} ${formatDecimal(shown.values[s.key])}`}
              </span>
            ))}
          </div>
        )}
      </div>
      <FiguresTable columns={columns} series={series} caption={label} />
    </figure>
  );
}

/** A ranked list with a bar under each name (top customers, products, suppliers). The bar
 * is the row's share of the largest; the figure is printed beside it. */
export function BarList({
  rows,
  label,
  color = "--color-chart-1",
  compare,
}: {
  rows: { key: string | number; name: string; value: string; note?: string; link?: string }[];
  label: string;
  color?: string;
  /** A second, thinner bar under each (e.g. the same months of last year). */
  compare?: { label: string; color: string; values: (string | null)[] };
}) {
  const { t } = useTranslation();
  if (!rows.length) return <p className="muted">{t("snap.nothing")}</p>;
  const max = Math.max(...rows.map((r) => size(r.value)), ...(compare?.values ?? []).map(size), 1);
  return (
    <>
      {compare && (
        <Legend
          series={[
            { key: "a", label, color },
            { key: "b", label: compare.label, color: compare.color },
          ]}
        />
      )}
      <ol className="bar-list" aria-label={label}>
        {rows.map((r, i) => {
          const name = r.link ? <Link to={r.link}>{r.name}</Link> : r.name;
          return (
            <li key={r.key}>
              <div className="bar-list-head">
                <span className="bar-list-name">{name}</span>
                <span className="num">{formatDecimal(r.value)}</span>
              </div>
              <span className="bar-list-track" aria-hidden="true">
                <span className="bar-list-bar" style={{ width: `${(Math.max(size(r.value), 0) / max) * 100}%`, background: `var(${color})` }} />
              </span>
              {compare && (
                <span className="bar-list-track thin" aria-hidden="true">
                  <span
                    className="bar-list-bar"
                    style={{ width: `${(Math.max(size(compare.values[i]), 0) / max) * 100}%`, background: `var(${compare.color})` }}
                  />
                </span>
              )}
              {(r.note || compare) && (
                <span className="muted">
                  {r.note}
                  {compare && `${compare.label}: ${formatDecimal(compare.values[i])}`}
                </span>
              )}
            </li>
          );
        })}
      </ol>
    </>
  );
}

const SLICES = ["--color-chart-1", "--color-chart-2", "--color-chart-3", "--color-chart-4", "--color-chart-5", "--color-chart-6"];

/** Parts of a whole (costs by group): a ring with a 2px gap between parts, and the list of
 * parts beside it with each amount and share. Colours follow the order of the list; "Other"
 * is always grey. */
export function Donut({
  parts,
  label,
  total,
}: {
  parts: { key: string; name: string; value: string; link?: string; other?: boolean }[];
  label: string;
  total: string;
}) {
  const { t } = useTranslation();
  const whole = parts.reduce((sum, p) => sum + Math.max(size(p.value), 0), 0);
  if (!whole) return <p className="muted">{t("snap.nothing")}</p>;
  const r = 60;
  const c = 2 * Math.PI * r;
  let start = 0;
  return (
    <div className="donut">
      <svg viewBox="0 0 160 160" role="img" aria-label={label} className="donut-ring">
        {parts.map((p, i) => {
          const share = Math.max(size(p.value), 0) / whole;
          const length = Math.max(share * c - 2, 0);
          const piece = (
            <circle
              key={p.key}
              cx="80"
              cy="80"
              r={r}
              fill="none"
              strokeWidth="26"
              strokeDasharray={`${length} ${c - length}`}
              strokeDashoffset={-start}
              transform="rotate(-90 80 80)"
              style={{ stroke: `var(${p.other ? "--color-chart-other" : SLICES[i % SLICES.length]})` }}
            >
              <title>{`${p.name}: ${formatDecimal(p.value)}`}</title>
            </circle>
          );
          start += share * c;
          return piece;
        })}
        <text x="80" y="76" textAnchor="middle" className="chart-axis">
          {t("snap.total")}
        </text>
        <text x="80" y="94" textAnchor="middle" className="donut-total">
          {shortAmount(size(total))}
        </text>
      </svg>
      <ul className="donut-parts">
        {parts.map((p, i) => (
          <li key={p.key}>
            <span
              className="chart-swatch"
              style={{ background: `var(${p.other ? "--color-chart-other" : SLICES[i % SLICES.length]})` }}
              aria-hidden="true"
            />
            <span className="donut-name">{p.link ? <Link to={p.link}>{p.name}</Link> : p.name}</span>
            <span className="num">{formatDecimal(p.value)}</span>
            <span className="muted num">{((Math.max(size(p.value), 0) / whole) * 100).toFixed(1)}%</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** One bar split in two (paid and unpaid), with both figures written out. */
export function SplitBar({
  parts,
  label,
}: {
  parts: { key: string; name: string; value: string; color: string }[];
  label: string;
}) {
  const whole = parts.reduce((sum, p) => sum + Math.max(size(p.value), 0), 0);
  return (
    <div className="split-bar" role="img" aria-label={`${label}: ${parts.map((p) => `${p.name} ${formatDecimal(p.value)}`).join(", ")}`}>
      <div className="split-bar-track">
        {whole > 0 &&
          parts.map((p) => (
            <span
              key={p.key}
              style={{ width: `${(Math.max(size(p.value), 0) / whole) * 100}%`, background: `var(${p.color})` }}
            />
          ))}
      </div>
      <ul className="chart-legend">
        {parts.map((p) => (
          <li key={p.key}>
            <span className="chart-swatch" style={{ background: `var(${p.color})` }} aria-hidden="true" />
            {p.name} <strong>{formatDecimal(p.value)}</strong>
          </li>
        ))}
      </ul>
    </div>
  );
}
