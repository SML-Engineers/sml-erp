import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { getWaitingItems, WAITING_PAGES, waitingItemsKey, waitingLink } from "../api/waiting";
import { formatDecimal } from "../lib/decimal";
import { formatDate } from "../lib/time";

/**
 * Every document waiting for this person's approval, one row each, oldest first, with a link
 * to where it is approved (round 8, owner 22 Dec 2026: the Director sees everything waiting
 * on one page, not only vouchers). `exclude` leaves out a kind the page already lists.
 */
export default function WaitingList({ exclude, title }: { exclude?: string; title?: string }) {
  const { t } = useTranslation();
  const data = useQuery({ queryKey: waitingItemsKey, queryFn: getWaitingItems });
  if (!data.data) return null;
  const items = data.data.items.filter((item) => item.document_type !== exclude);
  const access = data.data.access;
  if (exclude && items.length === 0 && access === 0) return null;
  const heading = title ?? t("waiting.allTitle");
  return (
    <section className="panel" aria-label={heading}>
      <h2>{heading}</h2>
      {items.length === 0 && access === 0 && <p className="muted">{t("waiting.nothing")}</p>}
      {items.length > 0 && (
        <div className="table-wrap">
          <table aria-label={heading}>
            <thead>
              <tr>
                <th>{t("waiting.kind")}</th>
                <th>{t("waiting.document")}</th>
                <th className="num">{t("waiting.amount")}</th>
                <th>{t("waiting.by")}</th>
                <th>{t("waiting.since")}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={`${item.document_type}-${item.document_id}`}>
                  <td>{item.label}</td>
                  <td>
                    <Link to={waitingLink(item)}>{item.title || item.label}</Link>
                    {item.division && <span className="muted"> · {item.division}</span>}
                  </td>
                  <td className="num">{item.amount ? formatDecimal(item.amount) : ""}</td>
                  <td>{item.created_by}</td>
                  <td>{formatDate(item.waiting_since)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {access > 0 && (
        <p>
          <Link to={WAITING_PAGES.access}>{t("waiting.access", { count: access })}</Link>
        </p>
      )}
    </section>
  );
}
