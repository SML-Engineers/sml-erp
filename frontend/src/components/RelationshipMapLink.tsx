import { useTranslation } from "react-i18next";
import { Link, useLocation } from "react-router";

import { mapPath, type MapKind } from "../api/relationshipMap";

/** "Relationship map" on a document page: opens the map of every document linked to this one
 * (quotation to payment). The server shows only what the person may open. */
export default function RelationshipMapLink({ kind, id }: { kind: MapKind; id: number | null | undefined }) {
  const { t } = useTranslation();
  const here = useLocation();
  if (!id) return null;
  return (
    <Link to={mapPath(kind, id)} state={{ from: here.pathname + here.search }} className="map-link">
      <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16">
        <rect x="1" y="2" width="5" height="4" rx="1" fill="none" stroke="currentColor" strokeWidth="1.4" />
        <rect x="10" y="2" width="5" height="4" rx="1" fill="none" stroke="currentColor" strokeWidth="1.4" />
        <rect x="10" y="10" width="5" height="4" rx="1" fill="none" stroke="currentColor" strokeWidth="1.4" />
        <path d="M6 4h4M8 4v8h2" fill="none" stroke="currentColor" strokeWidth="1.4" />
      </svg>
      {t("relMap.open")}
    </Link>
  );
}
