import { useTranslation } from "react-i18next";

/** What the chosen delivery term (Incoterm) means, shown under its box (owner, 25 Dec 2026).
 *  It sits beside the label, not in it, so the box is still just "Delivery term (Incoterm)";
 *  the select points at it with aria-describedby. */
export default function IncotermMeaning({
  id,
  term,
}: {
  id: string;
  term: string;
}) {
  const { t } = useTranslation();
  const meaning = term
    ? t(`customers.incotermMeaning.${term}`, { defaultValue: "" })
    : "";
  if (!meaning) return null;
  return (
    <span id={id} className="muted field-hint">
      {meaning}
    </span>
  );
}
