import { useQueryClient } from "@tanstack/react-query";

import { canDo, DOWNLOAD_REPORTS } from "../api/access";
import { meQueryKey, type Me } from "../api/auth";

/** Whether the signed-in person may download reports and lists (Excel, PDF, emailed
 * reports). The server refuses the download without the right; this only hides the links.
 * While the signed-in person is not known yet, the links show and the server decides. */
export function useMayDownload(): boolean {
  const me = useQueryClient().getQueryData<Me>(meQueryKey);
  if (!me?.authenticated) return true;
  return canDo(me.user.access, DOWNLOAD_REPORTS);
}
