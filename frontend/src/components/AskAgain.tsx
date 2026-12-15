import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";

/** "SO26112001 already exists for this quotation. Make another sales order?" with Yes / No
 * (testing T17, 21 Nov 2026), so a second order or proforma isn't made by mistake. The
 * buttons are in the same order as every "Are you sure?" (Round 1 retest, 14 Dec 2026):
 * No on the left, with the focus, then Yes. */
export default function AskAgain(props: { question: string; yes: string; busy: boolean; onYes: () => void; onNo: () => void }) {
  const { t } = useTranslation();
  const no = useRef<HTMLButtonElement>(null);
  useEffect(() => no.current?.focus(), []);
  return (
    <div className="notice notice-warn" role="alertdialog" aria-label={props.question}>
      <p>{props.question}</p>
      <div className="row-actions">
        <button type="button" className="secondary" ref={no} onClick={props.onNo}>
          {t("confirm.no")}
        </button>
        <button type="button" disabled={props.busy} onClick={props.onYes}>
          {props.yes}
        </button>
      </div>
    </div>
  );
}
