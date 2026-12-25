import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";

import { can } from "../api/access";
import type { CurrentUser } from "../api/auth";
import { ApiError } from "../api/client";
import { getJournal, journalKey, listJournal, reverseJournal, type JournalFilter } from "../api/journal";
import { WithArrow } from "../components/DetailArrow";
import DataTable from "../components/DataTable";
import { formatDecimal, sumDecimal } from "../lib/decimal";
import { useSure } from "../components/ConfirmDialog";
import { plainWords } from "../lib/words";

/** What posted an entry, in words ("goods_receipt" → "Goods receipt (GRN)"; testing T33). */
function sourceWords(t: (key: string, fallback: string) => string, source: string): string {
  return t(`journal.sources.${source}`, plainWords(source));
}

function ErrorLine({ error }: { error: unknown }) {
  const { t } = useTranslation();
  if (!error) return null;
  return (
    <p className="form-error" role="alert">
      {error instanceof ApiError && error.detail ? error.detail : t("common.error")}
    </p>
  );
}

/** Posted journal entries. Entries never change; a mistake is corrected by a reversal. */
export default function JournalPage({ me }: { me: CurrentUser }) {
  const { t } = useTranslation();
  const [params] = useSearchParams();
  const start: JournalFilter = {
    ...(params.get("q") ? { q: params.get("q") ?? "" } : {}),
    ...(params.get("account") ? { account: params.get("account") ?? "" } : {}),
  };
  const [draft, setDraft] = useState<JournalFilter>(start);
  const [filter, setFilter] = useState<JournalFilter>(start);
  const [selected, setSelected] = useState<number | null>(params.get("entry") ? Number(params.get("entry")) : null);
  const entries = useQuery({ queryKey: [...journalKey, filter], queryFn: () => listJournal(filter) });
  // From a "posted as JV…" link (testing T39): that one entry opens at once.
  const asked = params.get("q") ?? "";
  const only = entries.data?.filter((e) => e.number === asked) ?? [];
  if (selected === null && !params.get("entry") && only.length === 1) setSelected(only[0].id);
  const canReverse = can(me.access, "accounting", "manage");
  const field = (key: keyof JournalFilter) => (value: string) => setDraft((now) => ({ ...now, [key]: value }));

  return (
    <main className="page">
      <h1>{t("journal.title")}</h1>
      <p className="muted">{t("journal.help")}</p>
      <form
        className="toolbar"
        aria-label={t("journal.filter")}
        onSubmit={(e) => {
          e.preventDefault();
          setFilter(draft);
        }}
      >
        <label>
          {t("journal.from")}
          <input type="date" value={draft.from ?? ""} onChange={(e) => field("from")(e.target.value)} />
        </label>
        <label>
          {t("journal.to")}
          <input type="date" value={draft.to ?? ""} onChange={(e) => field("to")(e.target.value)} />
        </label>
        <label>
          {t("journal.search")}
          <input value={draft.q ?? ""} onChange={(e) => field("q")(e.target.value)} />
        </label>
        <button type="submit">{t("journal.show")}</button>
        {filter.account && (
          <button
            type="button"
            className="secondary"
            onClick={() => {
              setDraft(({ account: _, ...rest }) => rest);
              setFilter(({ account: _, ...rest }) => rest);
            }}
          >
            {t("journal.allAccounts")}
          </button>
        )}
      </form>
      {filter.account && <p className="muted">{t("journal.oneAccount")}</p>}

      {entries.data && (
        <DataTable
          label={t("journal.title")}
          rows={entries.data}
          rowKey={(e) => e.id}
          emptyText={t("journal.none")}
          columns={[
            {
              id: "number",
              header: t("journal.number"),
              value: (e) => e.number,
              cell: (e) => (
                <button type="button" className="link-button mono" onClick={() => setSelected(e.id)}>
                  {e.number}
                </button>
              ),
            },
            { id: "date", header: t("journal.date"), value: (e) => e.entry_date },
            { id: "narration", header: t("journal.narration"), value: (e) => e.narration },
            { id: "source", header: t("journal.source"), value: (e) => sourceWords(t, e.source_type) },
            {
              id: "amount",
              header: t("journal.amount"),
              value: (e) => e.amount,
              cell: (e) => <span className="num">{formatDecimal(e.amount)}</span>,
            },
            {
              id: "status",
              header: t("users.status"),
              value: (e) =>
                e.reversed_by
                  ? t("journal.reversedBy", { number: e.reversed_by.number })
                  : e.reversal_of
                    ? t("journal.reversalOf", { number: e.reversal_of.number })
                    : "",
            },
          ]}
        />
      )}
      <ErrorLine error={entries.error} />
      {selected !== null && <EntryPanel key={selected} id={selected} canReverse={canReverse} />}
    </main>
  );
}

function EntryPanel({ id, canReverse }: { id: number; canReverse: boolean }) {
  const { t } = useTranslation();
  // Round 8: the details open under the whole list, off the screen, so clicking a number
  // looked like it did nothing. Bring them into view once they have loaded.
  const panel = useRef<HTMLElement>(null);
  const sure = useSure();
  const queryClient = useQueryClient();
  const entry = useQuery({ queryKey: [...journalKey, "entry", id], queryFn: () => getJournal(id) });
  const [reason, setReason] = useState("");
  const reverse = useMutation({
    mutationFn: () => reverseJournal(id, reason),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: journalKey }),
  });
  const loaded = Boolean(entry.data);
  useEffect(() => {
    if (loaded) panel.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  }, [loaded]);
  if (!entry.data) return <ErrorLine error={entry.error} />;
  const e = entry.data;
  const title = `${e.number} · ${e.entry_date}`;
  const asked = reverse.data?.manual_journal ?? e.reversal_request ?? null;

  return (
    <section className="panel" aria-label={title} ref={panel}>
      <h2>{title}</h2>
      <p>{e.narration}</p>
      <p className="muted">
        {t("journal.postedBy", { name: e.posted_by })}
        {e.source_id && ` · ${sourceWords(t, e.source_type)} ${e.source_id}`}
        {e.source_page && (
          <>
            {" · "}
            <Link to={e.source_page}>{t("journal.openDocument")}</Link>
          </>
        )}
      </p>
      <div className="table-wrap">
        <table aria-label={t("journal.lines")}>
          <thead>
            <tr>
              <th>{t("journal.account")}</th>
              <th>{t("journal.division")}</th>
              <th>{t("journal.description")}</th>
              <th className="num">{t("journal.debit")}</th>
              <th className="num">{t("journal.credit")}</th>
            </tr>
          </thead>
          <tbody>
            {e.lines.map((line) => (
              <tr key={line.line_no}>
                <td>
                  <WithArrow kind="account" id={line.account.id}>
                    {`${line.account.number} ${line.account.name}`.trim()}
                  </WithArrow>
                  {line.supplier && (
                    <span className="muted">
                      {" · "}
                      <WithArrow kind="supplier" id={line.supplier.id}>
                        {line.supplier.name}
                      </WithArrow>
                    </span>
                  )}
                </td>
                <td>{line.division ?? ""}</td>
                <td>{line.description}</td>
                <td className="num">{line.debit === "0.00" ? "" : formatDecimal(line.debit)}</td>
                <td className="num">{line.credit === "0.00" ? "" : formatDecimal(line.credit)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th colSpan={3}>{t("journal.total")}</th>
              <th className="num">{formatDecimal(sumDecimal(e.lines.map((l) => l.debit)))}</th>
              <th className="num">{formatDecimal(sumDecimal(e.lines.map((l) => l.credit)))}</th>
            </tr>
          </tfoot>
        </table>
      </div>
      {e.reversed_by && <p className="notice">{t("journal.reversedBy", { number: e.reversed_by.number })}</p>}
      {asked && !e.reversed_by && (
        <p className="notice" role="status">
          {t("journal.reversalWaiting")}{" "}
          <Link to={`/journals/manual/${asked.id}`}>{asked.number}</Link>
        </p>
      )}
      {canReverse && !e.reversed_by && !e.reversal_of && !asked && e.reverse_refused && (
        <p className="muted">{e.reverse_refused}</p>
      )}
      {canReverse && !e.reversed_by && !e.reversal_of && !asked && !e.reverse_refused && (
        <form
          className="inline-form"
          aria-label={t("journal.reverse")}
          onSubmit={(event) => {
            event.preventDefault();
            void sure(t("confirm.reverseEntry", { doc: e.number }), t("journal.reverse"), () => reverse.mutate(), true);
          }}
        >
          <label>
            {t("access.reason")}
            <input value={reason} required onChange={(event) => setReason(event.target.value)} />
          </label>
          <button type="submit" className="danger" disabled={reverse.isPending}>
            {t("journal.reverse")}
          </button>
          <p className="muted">{t("journal.reverseHelp")}</p>
        </form>
      )}
      <ErrorLine error={reverse.error} />
    </section>
  );
}
