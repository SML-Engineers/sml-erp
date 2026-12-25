import { useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { choicesKey, printChoices, withTemplate } from "../api/printTemplates";

/** The template to print a document with (owner, 25 Dec 2026: several named templates per
 * document). Offers a choice only when the document has more than one template; otherwise the
 * default prints and nothing is shown. */
export function usePrintTemplate(document: string) {
  const { t } = useTranslation();
  const choices = useQuery({ queryKey: choicesKey(document), queryFn: () => printChoices(document), staleTime: 60_000 });
  const [template, setTemplate] = useState<number | null>(null);
  const list = choices.data?.templates ?? [];
  const picker =
    list.length > 1 ? (
      <select
        aria-label={t("printTemplates.printWith")}
        className="small"
        value={template ?? list.find((c) => c.is_default)?.id ?? ""}
        onChange={(e) => setTemplate(Number(e.target.value))}
      >
        {list.map((c) => (
          <option key={c.id} value={c.id}>
            {c.name}
          </option>
        ))}
      </select>
    ) : null;
  return { picker, template, url: (href: string) => withTemplate(href, template) };
}

/** A print link that prints with the template chosen beside it. */
export function PrintLink({ document, href, className = "button-link secondary", children }: { document: string; href: string; className?: string; children: ReactNode }) {
  const { picker, url } = usePrintTemplate(document);
  return (
    <>
      {picker}
      <a className={className} href={url(href)} target="_blank" rel="noreferrer">
        {children}
      </a>
    </>
  );
}
