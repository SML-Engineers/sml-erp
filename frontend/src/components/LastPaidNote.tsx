import { useTranslation } from "react-i18next";

import type { LastPaid } from "../api/costing";
import { formatDecimal } from "../lib/decimal";

/** Retest round 7 (owner): a costing material linked to the stock item it is bought as shows
 * the last price paid for that item, and is flagged when the costing price is far from it. */
export default function LastPaidNote({ lastPaid }: { lastPaid?: LastPaid | null }) {
  const { t } = useTranslation();
  if (!lastPaid) return null;
  const item = `${lastPaid.item.code} ${lastPaid.item.name}`;
  if (lastPaid.price === null) {
    return <p className="muted wide">{t("lastPaid.notBought", { item })}</p>;
  }
  const paid = t("lastPaid.paid", { item, price: formatDecimal(lastPaid.price), order: lastPaid.order ?? "", date: lastPaid.date ?? "" });
  const gap = lastPaid.gap_pct === null ? null : Number(lastPaid.gap_pct);
  const howFar =
    gap === null || gap === 0
      ? ""
      : ` ${t(gap > 0 ? "lastPaid.above" : "lastPaid.below", { pct: String(Math.abs(gap)) })}`;
  return (
    <p className={`wide ${lastPaid.far ? "warning-text" : "muted"}`} role={lastPaid.far ? "status" : undefined}>
      {lastPaid.far && "⚠ "}
      {paid}
      {howFar}
    </p>
  );
}
