import type { ReactNode } from "react";

import { useMayDownload } from "../lib/useDownload";

/** Download links, shown only to people who may download this report (`report`, its key) or
 * every report and list (owner, 25 and 26 Dec 2026). */
export default function Downloadable({ report = null, children }: { report?: string | null; children: ReactNode }) {
  return useMayDownload(report) ? <>{children}</> : null;
}
