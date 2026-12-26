import type { ReactNode } from "react";

import { useMayDownload } from "../lib/useDownload";

/** Download links, shown only to people with the Download reports right (owner, 25 Dec 2026). */
export default function Downloadable({ children }: { children: ReactNode }) {
  return useMayDownload() ? <>{children}</> : null;
}
