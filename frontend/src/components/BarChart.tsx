import { useState } from "react";

import { formatDecimal } from "../lib/decimal";

export interface Bar {
  label: string;
  /** Decimal text, e.g. "-1250.00"; may be negative. */
  value: string;
}

const W = 640;
const H = 220;
const PAD = { top: 16, right: 12, bottom: 36, left: 12 };

/** A small bar chart of one series above a report (owner, 25 Dec 2026): one colour, bars from
 * a zero line (losses go below it), the figure on hover or focus. The report's table under it
 * is the table view, so the chart adds no numbers of its own. */
export default function BarChart({ bars, label }: { bars: Bar[]; label: string }) {
  const [hover, setHover] = useState<number | null>(null);
  if (bars.length === 0) return null;
  const values = bars.map((b) => Number(b.value));
  const top = Math.max(0, ...values);
  const bottom = Math.min(0, ...values);
  const span = top - bottom || 1;
  const plotH = H - PAD.top - PAD.bottom;
  const y = (v: number) => PAD.top + ((top - v) / span) * plotH;
  const zero = y(0);
  const slot = (W - PAD.left - PAD.right) / bars.length;
  const barW = Math.min(48, slot * 0.6);
  const shown = hover === null ? null : bars[hover];
  return (
    <figure className="bar-chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} preserveAspectRatio="xMidYMid meet">
        <line x1={PAD.left} x2={W - PAD.right} y1={zero} y2={zero} className="bar-chart-zero" />
        {bars.map((b, i) => {
          const v = values[i];
          const x = PAD.left + slot * i + (slot - barW) / 2;
          const yTop = Math.min(y(v), zero);
          const h = Math.max(Math.abs(y(v) - zero), v === 0 ? 0 : 2);
          return (
            <g
              key={b.label}
              tabIndex={0}
              onMouseEnter={() => setHover(i)}
              onMouseLeave={() => setHover(null)}
              onFocus={() => setHover(i)}
              onBlur={() => setHover(null)}
            >
              <rect x={PAD.left + slot * i} y={PAD.top} width={slot} height={plotH} fill="transparent" />
              <rect x={x} y={yTop} width={barW} height={h} rx={4} className={`bar-chart-bar${hover === i ? " active" : ""}`}>
                <title>{`${b.label}: ${formatDecimal(b.value)}`}</title>
              </rect>
              <text x={PAD.left + slot * i + slot / 2} y={H - PAD.bottom + 18} textAnchor="middle" className="bar-chart-label">
                {b.label.length > 12 ? `${b.label.slice(0, 11)}…` : b.label}
              </text>
            </g>
          );
        })}
      </svg>
      <figcaption className="muted" aria-live="polite">
        {shown ? `${shown.label}: ${formatDecimal(shown.value)}` : label}
      </figcaption>
    </figure>
  );
}
