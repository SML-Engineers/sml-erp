import { useTranslation } from "react-i18next";
import { formatDecimal } from "../lib/decimal";

/** One tax of a sales document, as the server works it out (testing T3, owner 5 Dec 2026:
 * customers see SSCL 2.125 % and VAT 18 % as their own lines). `on_tax` taxes (VAT) are
 * charged on the amount plus the taxes before them (SSCL). */
export type TaxRow = { name: string; rate: string; amount: string; on_tax: boolean };

type Props = {
  currency: string;
  linesTotal: string;
  discountPct: string;
  discountTotal: string;
  subtotal: string;
  taxes: TaxRow[];
  beforeVat: string;
  total: string;
};

/** The totals of a quotation, proforma or sales order in the usual order (testing T6): lines
 * total, discount, subtotal before tax, each tax on its own line, total. */
export default function TaxTotals({ currency, linesTotal, discountPct, discountTotal, subtotal, taxes, beforeVat, total }: Props) {
  const { t } = useTranslation();
  const before = taxes.filter((x) => !x.on_tax);
  const after = taxes.filter((x) => x.on_tax);
  const tax = (x: TaxRow) => (
    <tr key={`${x.name}-${x.rate}`}>
      <th scope="row">{t("totals.taxLine", { name: x.name, rate: x.rate })}</th>
      <td className="num">{formatDecimal(x.amount)}</td>
    </tr>
  );
  return (
    <div className="wide">
      <table className="totals" aria-label={t("totals.title")}>
        <tbody>
          {Number(discountTotal) !== 0 && (
            <>
              <tr>
                <th scope="row">{t("totals.linesTotal")}</th>
                <td className="num">{formatDecimal(linesTotal)}</td>
              </tr>
              <tr>
                <th scope="row">{t("quotations.discountLine", { pct: discountPct })}</th>
                <td className="num">−{formatDecimal(discountTotal)}</td>
              </tr>
            </>
          )}
          <tr>
            <th scope="row">{t("totals.subtotal")}</th>
            <td className="num">{formatDecimal(subtotal)}</td>
          </tr>
          {before.map(tax)}
          {before.length > 0 && after.length > 0 && (
            <tr>
              <th scope="row">{t("totals.beforeVat")}</th>
              <td className="num">{formatDecimal(beforeVat)}</td>
            </tr>
          )}
          {after.map(tax)}
          <tr>
            <th scope="row">{t("totals.total")}</th>
            <td className="num">
              <strong>
                {currency} {formatDecimal(total)}
              </strong>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}
