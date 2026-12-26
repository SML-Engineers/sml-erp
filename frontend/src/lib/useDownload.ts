import { useQueryClient } from "@tanstack/react-query";

import { canDo, DOWNLOAD_REPORTS } from "../api/access";
import { meQueryKey, type Me } from "../api/auth";

/** Whether the signed-in person may download a report (Excel, PDF, emailed reports): the
 * "Download all reports and lists" right, or that report's own "Download report" right
 * (owner, 26 Dec 2026). `report` is the report's key; null for a list that is not a report.
 * The server refuses the download without the right; this only hides the links. While the
 * signed-in person is not known yet, the links show and the server decides. */
export function useMayDownload(report: string | null = null): boolean {
  const me = useQueryClient().getQueryData<Me>(meQueryKey);
  if (!me?.authenticated) return true;
  const access = me.user.access;
  return canDo(access, DOWNLOAD_REPORTS) || (report !== null && canDo(access, `download_${report}`));
}
