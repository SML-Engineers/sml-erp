import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router";

import { ApiError } from "../api/client";
import { MAP_VIEWS, mapKey, mapPath, getRelationshipMap, type MapKind, type MapNode, type MapView } from "../api/relationshipMap";
import { formatDecimal } from "../lib/decimal";
import { BOX_H, BOX_W, layout } from "../lib/mapLayout";

const LINE_KINDS = ["flow", "cost", "revision", "through"] as const;
const DOCUMENTS = new Set<string>([
  "quotation",
  "proforma",
  "sales_order",
  "customer_advance",
  "delivery_note",
  "tax_invoice",
  "credit_note",
  "customer_receipt",
  "production_order",
  "job_order",
  "purchase_request",
  "purchase_order",
  "goods_receipt",
  "inspection",
  "supplier_invoice",
  "supplier_return",
  "voucher",
  "supplier_payment",
]);

/** The relationship map of a document: every document before and after it (quotation →
 * order → job → delivery → invoice → receipt; request → PO → GRN → QC → supplier invoice →
 * voucher → payment), its journal entries, or the items on it. Each box opens its document;
 * "Map from here" redraws the map around that document. */
export default function RelationshipMapPage() {
  const { t } = useTranslation();
  const { kind = "", id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const view = (MAP_VIEWS as string[]).includes(params.get("view") ?? "") ? (params.get("view") as MapView) : "tree";
  const from = (useLocation().state as { from?: string } | null)?.from;
  const found = useQuery({
    queryKey: [...mapKey, kind, id, view],
    queryFn: () => getRelationshipMap(kind, Number(id), view),
    retry: false,
  });
  const map = found.data;
  const start = map?.nodes.find((n) => n.start);
  const kindName = (node: MapNode) =>
    node.kind === "journal_entry" && node.stage === 2 ? t("relMap.reversingEntry") : t(`relMap.kinds.${node.kind}`, { defaultValue: node.kind_label });
  const back = from ?? start?.url;

  return (
    <main className="page page-map">
      {back && (
        <p>
          <Link to={back}>{t("relMap.backToDocument")}</Link>
        </p>
      )}
      <h1>{start ? t("relMap.titleOf", { document: `${kindName(start)} ${start.number}` }) : t("relMap.title")}</h1>
      <div className="toolbar">
        <label>
          {t("relMap.show")}{" "}
          <select value={view} onChange={(e) => setParams({ view: e.target.value }, { replace: true })}>
            {MAP_VIEWS.map((v) => (
              <option key={v} value={v}>
                {t(`relMap.views.${v}`)}
              </option>
            ))}
          </select>
        </label>
      </div>
      {found.error && (
        <p className="form-error" role="alert">
          {found.error instanceof ApiError && found.error.status === 404 ? t("relMap.notFound") : t("common.error")}
        </p>
      )}
      {found.isLoading && <p className="muted">{t("common.loading")}</p>}
      {map && (
        <>
          <p className="muted">{t(`relMap.help.${view}`)}</p>
          {map.journal_closed && <p className="notice">{t("relMap.journalClosed")}</p>}
          {map.hidden > 0 && <p className="notice">{t("relMap.hidden", { count: map.hidden })}</p>}
          {map.cut && <p className="notice notice-warn">{t("relMap.cut")}</p>}
          {map.nodes.length === 1 && !map.journal_closed && <p className="notice">{t(`relMap.nothing.${view}`)}</p>}
          <MapCanvas nodes={map.nodes} edges={map.edges} kindName={kindName} />
          {view === "tree" && <Legend />}
          <MapList nodes={map.nodes} kindName={kindName} />
        </>
      )}
    </main>
  );
}

function MapCanvas({ nodes, edges, kindName }: { nodes: MapNode[]; edges: Parameters<typeof layout>[1]; kindName: (n: MapNode) => string }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { search } = useLocation();
  const placed = layout(nodes, edges);
  const canvas = useRef<HTMLDivElement>(null);
  // Bring the document the map was opened from into view (a long chain is wider than a screen).
  useEffect(() => {
    const box = canvas.current?.querySelector<HTMLElement>(".map-box-start");
    const area = canvas.current;
    // Scrolled only as far as needed, so as many documents before it as fit stay in view.
    if (box && area) area.scrollLeft = Math.max(0, box.offsetLeft + box.offsetWidth + 24 - area.clientWidth);
  }, [nodes]);
  return (
    <div className="map-canvas" role="region" aria-label={t("relMap.mapLabel")} tabIndex={0} ref={canvas}>
      <div className="map-inner" style={{ width: placed.width, height: placed.height }}>
        <svg className="map-lines" width={placed.width} height={placed.height} aria-hidden="true">
          <defs>
            {LINE_KINDS.map((k) => (
              <marker key={k} id={`map-arrow-${k}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                <path d="M 0 0 L 10 5 L 0 10 z" className={`map-arrow map-arrow-${k}`} />
              </marker>
            ))}
          </defs>
          {placed.lines.map(({ edge, path }) => (
            <path key={`${edge.from}>${edge.to}`} d={path} className={`map-line map-line-${edge.kind}`} markerEnd={`url(#map-arrow-${edge.kind})`} />
          ))}
        </svg>
        {placed.boxes.map(({ node, x, y }) => (
          <article
            key={node.id}
            className={`map-box map-lane-${node.lane}${node.start ? " map-box-start" : ""}`}
            style={{ left: x, top: y, width: BOX_W, height: BOX_H }}
            aria-current={node.start ? "true" : undefined}
          >
            <header className="map-box-head">
              <span>{kindName(node)}</span>
              {DOCUMENTS.has(node.kind) && !node.start && node.pk !== null && (
                <button
                  type="button"
                  className="map-recentre"
                  title={t("relMap.mapFromHere")}
                  aria-label={`${t("relMap.mapFromHere")}: ${kindName(node)} ${node.number}`}
                  onClick={() => navigate(mapPath(node.kind as MapKind, node.pk as number) + search)}
                >
                  ⤢
                </button>
              )}
            </header>
            <BoxBody node={node} />
          </article>
        ))}
      </div>
    </div>
  );
}

function BoxBody({ node }: { node: MapNode }) {
  const { t } = useTranslation();
  const inside = (
    <>
      <strong className="map-box-number">{node.number || node.detail}</strong>
      <span className="map-box-row">
        {node.date ?? ""}
        {node.status_label && <span className={`map-status map-status-${node.status}`}>{node.status_label}</span>}
      </span>
      {node.amount !== null && (
        <span className="map-box-amount">
          {node.currency} {formatDecimal(node.amount)}
        </span>
      )}
      {node.quantity !== undefined && <span className="map-box-amount">{t("relMap.quantity", { quantity: node.quantity })}</span>}
      {node.party && <span className="map-box-muted">{node.party}</span>}
      {node.detail && node.number && <span className="map-box-muted">{node.detail}</span>}
    </>
  );
  if (!node.url || node.start) return <div className="map-box-body">{inside}</div>;
  return (
    <Link to={node.url} className="map-box-body map-box-link">
      {inside}
    </Link>
  );
}

function Legend() {
  const { t } = useTranslation();
  return (
    <ul className="map-legend" aria-label={t("relMap.legend")}>
      {LINE_KINDS.map((k) => (
        <li key={k}>
          <svg width="36" height="10" aria-hidden="true">
            <line x1="0" y1="5" x2="36" y2="5" className={`map-line map-line-${k}`} />
          </svg>
          {t(`relMap.lines.${k}`)}
        </li>
      ))}
    </ul>
  );
}

/** The same documents as a list, for reading on a phone or with a screen reader. */
function MapList({ nodes, kindName }: { nodes: MapNode[]; kindName: (n: MapNode) => string }) {
  const { t } = useTranslation();
  const lanes = ["sales", "money", "production", "purchasing"];
  const sorted = [...nodes].sort((a, b) => lanes.indexOf(a.lane) - lanes.indexOf(b.lane) || a.stage - b.stage);
  return (
    <section className="panel" aria-label={t("relMap.listTitle")}>
      <h2>{t("relMap.listTitle")}</h2>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>{t("relMap.cols.document")}</th>
              <th>{t("relMap.cols.number")}</th>
              <th>{t("relMap.cols.date")}</th>
              <th>{t("relMap.cols.party")}</th>
              <th className="num">{t("relMap.cols.amount")}</th>
              <th>{t("relMap.cols.status")}</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((n) => (
              <tr key={n.id} className={n.start ? "map-row-start" : undefined}>
                <td>{kindName(n)}</td>
                <td className="mono">{n.url && !n.start ? <Link to={n.url}>{n.number || n.detail}</Link> : n.number || n.detail}</td>
                <td>{n.date ?? ""}</td>
                <td>{n.party || (n.number ? n.detail : "")}</td>
                <td className="num">
                  {n.amount !== null ? `${n.currency} ${formatDecimal(n.amount)}` : n.quantity !== undefined ? t("relMap.quantity", { quantity: n.quantity }) : ""}
                </td>
                <td>{n.status_label}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
