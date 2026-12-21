import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { onSaved } from "../lib/savedToast";

const SHOW_MS = 3500;

/** "Saved." at the bottom of the screen after a Save button's request succeeds. */
export default function SavedToast() {
  const { t } = useTranslation();
  const [shown, setShown] = useState<number | null>(null);

  useEffect(() => onSaved(setShown), []);
  useEffect(() => {
    if (shown === null) return;
    const timer = window.setTimeout(() => setShown(null), SHOW_MS);
    return () => window.clearTimeout(timer);
  }, [shown]);

  return (
    <div className="saved-toast-place" aria-live="polite">
      {shown !== null && (
        <p className="saved-toast" role="status" key={shown}>
          ✓ {t("common.saved")}
        </p>
      )}
    </div>
  );
}
