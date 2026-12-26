import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { canDo } from "../api/access";
import type { CurrentUser } from "../api/auth";
import { ApiError } from "../api/client";
import { catchUpKey, changeCatchUp, getCatchUp } from "../api/catchUp";
import { changePeriod, listPeriods, periodsKey, type PeriodMonth } from "../api/journal";
import { useSure } from "../components/ConfirmDialog";
import { factoryNow, factoryToday } from "../lib/time";

/** Months of the year, open or closed. The Director closes a month once its books are done. */
export default function PeriodsPage({ me }: { me: CurrentUser }) {
  const { t } = useTranslation();
  const sure = useSure();
  const queryClient = useQueryClient();
  const [year, setYear] = useState(factoryNow().getFullYear());
  const [reason, setReason] = useState("");
  const periods = useQuery({ queryKey: [...periodsKey, year], queryFn: () => listPeriods(year) });
  const canClose = canDo(me.access, "close_period");
  const change = useMutation({
    mutationFn: (row: PeriodMonth) => changePeriod(row.month, row.is_closed ? "reopen" : "close", reason),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: periodsKey });
      setReason("");
    },
  });
  const thisMonth = factoryToday().slice(0, 7);

  return (
    <main className="page">
      <h1>{t("periods.title")}</h1>
      <p className="muted">{t("periods.help")}</p>
      <div className="toolbar">
        <button type="button" className="secondary" onClick={() => setYear(year - 1)}>
          {t("periods.previous")}
        </button>
        <strong aria-live="polite">{year}</strong>
        <button type="button" className="secondary" onClick={() => setYear(year + 1)}>
          {t("periods.next")}
        </button>
        {canClose && (
          <label>
            {t("access.reason")}
            <input value={reason} onChange={(e) => setReason(e.target.value)} />
          </label>
        )}
      </div>
      {periods.data && (
        <div className="table-wrap">
          <table aria-label={t("periods.title")}>
            <thead>
              <tr>
                <th>{t("periods.month")}</th>
                <th className="num">{t("periods.entries")}</th>
                <th>{t("users.status")}</th>
                <th>{t("periods.changedBy")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {periods.data.months.map((row) => (
                <tr key={row.month}>
                  <td className="mono">{row.month}</td>
                  <td className="num">{row.entries}</td>
                  <td>{row.is_closed ? t("periods.closed") : t("periods.open")}</td>
                  <td>{row.changed_by ?? ""}</td>
                  <td>
                    {canClose && (row.is_closed || row.month < thisMonth) && (
                      <button
                        type="button"
                        className={row.is_closed ? "small secondary" : "small"}
                        disabled={change.isPending}
                        onClick={() =>
                          void sure(
                            t(row.is_closed ? "confirm.reopenMonth" : "confirm.closeMonth", { month: row.month }),
                            t(row.is_closed ? "periods.reopen" : "periods.close", { month: row.month }),
                            () => change.mutate(row),
                          )
                        }
                      >
                        {row.is_closed
                          ? t("periods.reopen", { month: row.month })
                          : t("periods.close", { month: row.month })}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {change.error && (
        <p className="form-error" role="alert">
          {change.error instanceof ApiError && change.error.detail ? change.error.detail : t("common.error")}
        </p>
      )}
      <CatchUpPanel canChange={canClose} />
    </main>
  );
}

/** The catch-up period (P2-30): the months after the audited accounts entered again from
 * QuickBooks. The Director opens it for whole months, can move its last month, and closes it
 * at go-live. */
function CatchUpPanel({ canChange }: { canChange: boolean }) {
  const { t } = useTranslation();
  const sure = useSure();
  const queryClient = useQueryClient();
  const current = useQuery({ queryKey: catchUpKey, queryFn: getCatchUp });
  const [first, setFirst] = useState("2026-04");
  const [last, setLast] = useState("2027-03");
  const [reason, setReason] = useState("");
  const act = useMutation({
    mutationFn: (action: "open" | "change_end" | "close") =>
      changeCatchUp({ action, start: `${first}-01`, end: `${last}-01`, reason }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: catchUpKey });
      setReason("");
    },
  });
  const period = current.data?.period;
  return (
    <section className="panel" aria-label={t("catchUp.title")}>
      <h2>{t("catchUp.title")}</h2>
      <p className="muted">{t("catchUp.help")}</p>
      {current.data && (
        <p>
          {!period
            ? t("catchUp.none")
            : period.is_open
              ? t("catchUp.open", { start: period.start, end: period.end, who: period.opened_by })
              : t("catchUp.closed", { start: period.start, end: period.end, who: period.closed_by })}
        </p>
      )}
      {canChange && current.data && (!period || period.is_open) && (
        <div className="toolbar">
          {!period && (
            <label>
              {t("catchUp.first")}
              <input type="month" value={first} onChange={(e) => setFirst(e.target.value)} />
            </label>
          )}
          <label>
            {t("catchUp.last")}
            <input type="month" value={last} onChange={(e) => setLast(e.target.value)} />
          </label>
          {!period ? (
            <button type="button" disabled={act.isPending} onClick={() => act.mutate("open")}>
              {t("catchUp.openIt")}
            </button>
          ) : (
            <>
              <label>
                {t("access.reason")}
                <input value={reason} onChange={(e) => setReason(e.target.value)} />
              </label>
              <button type="button" className="secondary" disabled={act.isPending} onClick={() => act.mutate("change_end")}>
                {t("catchUp.changeEnd")}
              </button>
              <button
                type="button"
                disabled={act.isPending}
                onClick={() => void sure(t("catchUp.confirmClose"), t("catchUp.close"), () => act.mutate("close"), true)}
              >
                {t("catchUp.close")}
              </button>
            </>
          )}
        </div>
      )}
      {act.error && (
        <p className="form-error" role="alert">
          {act.error instanceof ApiError && act.error.detail ? act.error.detail : t("common.error")}
        </p>
      )}
    </section>
  );
}
