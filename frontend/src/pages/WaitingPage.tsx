import { useTranslation } from "react-i18next";

import WaitingList from "../components/WaitingList";

/** Everything waiting for my approval, on one page (round 8, owner 22 Dec 2026). */
export default function WaitingPage() {
  const { t } = useTranslation();
  return (
    <main className="page">
      <h1>{t("waiting.allTitle")}</h1>
      <p className="muted">{t("waiting.allHelp")}</p>
      <WaitingList title={t("waiting.listTitle")} />
    </main>
  );
}
