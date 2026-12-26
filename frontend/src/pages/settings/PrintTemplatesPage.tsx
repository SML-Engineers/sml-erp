import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type PointerEvent,
} from "react";
import { useTranslation } from "react-i18next";

import { ApiError } from "../../api/client";
import { useSure } from "../../components/ConfirmDialog";
import FileInput from "../../components/FileInput";
import {
  archiveImage,
  changeDesign,
  copyDesign,
  imageUrl,
  uploadImage,
  getTemplate,
  layoutContents,
  listTemplates,
  previewTemplate,
  resetTemplate,
  restoreTemplate,
  saveTemplate,
  templateKey,
  templatesKey,
  type Align,
  type BlockContents,
  type Cell,
  type Contents,
  type DesignAction,
  type Font,
  type Layout,
  type LayoutBlock,
  type Piece,
  type TableHeight,
  type TemplatePage,
} from "../../api/printTemplates";
import { formatDateTime } from "../../lib/time";

const MAX_TEXT_BLOCKS = 10; // the server's limit (print_templates.MAX_TEXT_BLOCKS)
const MAX_SHAPES = 30; // the server's limit (print_templates.MAX_SHAPES)
/** Lines, boxes and pictures: drawn as they are, not asked from the server. */
const isShape = (key: string) => /^(line|box|pic)-/.test(key);
const ALIGNS: Align[] = ["left", "center", "right"];

function ErrorLine({ error }: { error: unknown }) {
  const { t } = useTranslation();
  if (!error) return null;
  return (
    <p className="form-error" role="alert">
      {error instanceof ApiError && error.detail
        ? error.detail
        : t("common.error")}
    </p>
  );
}

const clamp = (value: number, low: number, high: number) =>
  Math.min(Math.max(value, low), Math.max(low, high));

/** Keep a block inside the page and at least 5 × 4 mm, as the server requires. */
export function fit(
  block: LayoutBlock,
  page: { width: number; height: number },
): LayoutBlock {
  const w = clamp(Math.round(block.w), 5, page.width);
  const h = clamp(Math.round(block.h), 4, page.height);
  return {
    ...block,
    w,
    h,
    x: clamp(Math.round(block.x), 0, page.width - w),
    y: clamp(Math.round(block.y), 0, page.height - h),
  };
}

/** Settings → Printed documents: the template designer (owner, 13 Nov 2026). The Admin and the
 * Director keep several named templates per document (owner, 25 Dec 2026), move and resize the
 * parts of a document, hide the optional ones and add their own text, see each part with what it
 * prints for the latest real document, and save the result as a new version. */
export default function PrintTemplatesPage() {
  const { t } = useTranslation();
  const list = useQuery({ queryKey: templatesKey, queryFn: listTemplates });
  const [document, setDocument] = useState("delivery_note");
  const [design, setDesign] = useState<number | null>(null);
  const page = useQuery({
    queryKey: templateKey(document, design),
    queryFn: () => getTemplate(document, design),
  });
  // Each template's undo history, kept while the page is open, so that saving a version (which
  // redraws the designer) does not lose the steps before it (owner, 26 Dec 2026).
  const histories = useRef(new Map<string, History>());
  const historyKey = `${document}-${page.data?.design?.id ?? 0}`;
  if (!histories.current.has(historyKey))
    histories.current.set(historyKey, { past: [], future: [] });

  return (
    <main className="page">
      <h1>{t("printTemplates.title")}</h1>
      <p className="muted">{t("printTemplates.help")}</p>
      {list.data && list.data.documents.length > 1 && (
        <label>
          {t("printTemplates.document")}
          <select
            value={document}
            onChange={(e) => {
              setDocument(e.target.value);
              setDesign(null);
            }}
          >
            {list.data.documents.map((d) => (
              <option key={d.document} value={d.document}>
                {d.label}
              </option>
            ))}
          </select>
        </label>
      )}
      {page.data && <Templates data={page.data} onPick={setDesign} />}
      {page.data && (
        <Designer
          key={`${document}-${page.data.design?.id ?? 0}-${page.data.version ?? 0}`}
          data={page.data}
          history={histories.current.get(historyKey)!}
        />
      )}
      <ErrorLine error={list.error ?? page.error} />
    </main>
  );
}

/** The named templates of the document: pick one; the Admin and the Director copy, rename,
 * make default, delete (archive) and bring back. */
function Templates({
  data,
  onPick,
}: {
  data: TemplatePage;
  onPick: (design: number | null) => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const sure = useSure();
  const [naming, setNaming] = useState<"copy" | "rename" | null>(null);
  const [name, setName] = useState("");
  const designs = data.designs ?? [];
  const current = data.design;
  const done = (fresh: TemplatePage) => {
    queryClient.setQueryData(
      templateKey(data.document, fresh.design?.id ?? null),
      fresh,
    );
    void queryClient.invalidateQueries({ queryKey: ["print-templates"] });
    setNaming(null);
    onPick(fresh.design?.id ?? null);
  };
  const copy = useMutation({
    mutationFn: () => copyDesign(data.document, name, current?.id),
    onSuccess: done,
  });
  const change = useMutation({
    mutationFn: ({ action, value }: { action: DesignAction; value?: string }) =>
      changeDesign(data.document, current!.id, action, value),
    onSuccess: done,
  });
  if (!current) return null;
  const label = (d: (typeof designs)[number]) =>
    d.archived
      ? t("printTemplates.deletedName", { name: d.name })
      : d.is_default
        ? t("printTemplates.defaultName", { name: d.name })
        : d.name;

  return (
    <section className="panel" aria-label={t("printTemplates.templates")}>
      <div className="row-actions">
        <label>
          {t("printTemplates.template")}
          <select
            value={current.id}
            onChange={(e) => onPick(Number(e.target.value))}
          >
            {designs.map((d) => (
              <option key={d.id} value={d.id}>
                {label(d)}
              </option>
            ))}
          </select>
        </label>
        {data.can_edit && !current.archived && (
          <>
            <button
              type="button"
              className="secondary"
              onClick={() => {
                setNaming("copy");
                setName(t("printTemplates.copyOf", { name: current.name }));
              }}
            >
              {t("printTemplates.copy")}
            </button>
            <button
              type="button"
              className="secondary"
              onClick={() => {
                setNaming("rename");
                setName(current.name);
              }}
            >
              {t("printTemplates.rename")}
            </button>
            {!current.is_default && (
              <button
                type="button"
                className="secondary"
                onClick={() => change.mutate({ action: "make_default" })}
              >
                {t("printTemplates.makeDefault")}
              </button>
            )}
            {!current.is_default && (
              <button
                type="button"
                className="danger"
                onClick={() =>
                  void sure(
                    t("printTemplates.deleteConfirm", { name: current.name }),
                    t("printTemplates.delete"),
                    () => change.mutate({ action: "archive" }),
                    true,
                  )
                }
              >
                {t("printTemplates.delete")}
              </button>
            )}
          </>
        )}
        {data.can_edit && current.archived && (
          <button
            type="button"
            className="secondary"
            onClick={() => change.mutate({ action: "bring_back" })}
          >
            {t("printTemplates.bringBack")}
          </button>
        )}
      </div>
      <p className="muted">
        {current.archived
          ? t("printTemplates.deletedHelp")
          : current.is_default
            ? t("printTemplates.defaultHelp")
            : t("printTemplates.otherHelp")}
      </p>
      {naming && (
        <form
          className="row-actions"
          aria-label={t(
            naming === "copy" ? "printTemplates.copy" : "printTemplates.rename",
          )}
          onSubmit={(e) => {
            e.preventDefault();
            if (naming === "copy") copy.mutate();
            else change.mutate({ action: "rename", value: name });
          }}
        >
          <label>
            {t("printTemplates.name")}
            <input
              value={name}
              maxLength={60}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <button
            type="submit"
            disabled={!name.trim() || copy.isPending || change.isPending}
          >
            {t(
              naming === "copy"
                ? "printTemplates.create"
                : "printTemplates.saveName",
            )}
          </button>
          <button
            type="button"
            className="secondary"
            onClick={() => setNaming(null)}
          >
            {t("common.cancel")}
          </button>
        </form>
      )}
      <ErrorLine error={copy.error ?? change.error} />
    </section>
  );
}

/** Boxes typed into, or a colour picked by dragging: their changes join into one undo step. */
const TYPED = new Set([
  "x",
  "y",
  "w",
  "h",
  "size",
  "text",
  "colour",
  "fill",
  "weight",
]);

/** One step of the designer's undo history: everything a template's layout holds. */
type Snapshot = {
  blocks: LayoutBlock[];
  tableHeight: TableHeight;
  details: Record<string, boolean>;
  logo: Layout["logo"];
};
type History = { past: Snapshot[]; future: Snapshot[] };

/** Where Ctrl+Z belongs to the browser: undoing typing in a text box or the note. */
const typesText = (target: EventTarget | null) => {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable || target instanceof HTMLTextAreaElement)
    return true;
  return (
    target instanceof HTMLInputElement &&
    ["text", "search", "email", "url", "tel", "password"].includes(target.type)
  );
};

function Designer({ data, history }: { data: TemplatePage; history: History }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [blocks, setBlocks] = useState<LayoutBlock[]>(data.layout.blocks);
  const [tableHeight, setTableHeight] = useState<TableHeight>(
    data.layout.table_height ?? "fit",
  );
  const [details, setDetails] = useState<Record<string, boolean>>(
    data.layout.details ?? {},
  );
  const [logo, setLogo] = useState<Layout["logo"]>(data.layout.logo ?? null);
  const [selected, setSelected] = useState<string | null>(null);
  const [note, setNote] = useState("");
  // Step-by-step undo and redo of every change made since the page opened (owner, 25 Dec 2026),
  // with Ctrl+Z / Ctrl+Y anywhere on the page (owner, 26 Dec 2026).
  const [past, setPast] = useState<Snapshot[]>(history.past);
  const [future, setFuture] = useState<Snapshot[]>(history.future);
  useEffect(() => {
    history.past = past;
    history.future = future;
  }, [history, past, future]);
  // Typing in one box (e.g. "Left (mm)": 1, 11, 110) is one step, not one per key.
  const typing = useRef<string | null>(null);
  const [showGrid, setShowGrid] = useState(false);
  const [snap, setSnap] = useState(0);
  const [zoom, setZoom] = useState(100);
  const [changed, setChanged] = useState(false);
  const canvas = useRef<HTMLDivElement>(null);
  const drag = useRef<{
    key: string;
    mode: "move" | "size";
    x: number;
    y: number;
    start: LayoutBlock;
    moved?: boolean;
  } | null>(null);
  const edit = data.can_edit && !data.design?.archived;
  const design = data.design?.id ?? null;
  const size = data.page;
  const labels = Object.fromEntries(data.blocks.map((b) => [b.key, b]));
  const layout: Layout = {
    blocks,
    table_height: tableHeight,
    ...(Object.keys(details).length ? { details } : {}),
    ...(logo ? { logo } : {}),
  };
  // What each block prints for the latest real document, asked again a moment after a change
  // (sizes change how text wraps). Only the Admin and the Director: it shows a real document.
  const [asked, setAsked] = useState<Layout>(layout);
  const wanted = JSON.stringify(layout);
  useEffect(() => {
    const timer = setTimeout(() => setAsked(JSON.parse(wanted) as Layout), 400);
    return () => clearTimeout(timer);
  }, [wanted]);
  const contents = useQuery({
    queryKey: [
      "print-templates",
      data.document,
      "contents",
      JSON.stringify(asked),
    ],
    queryFn: () => layoutContents(data.document, asked),
    enabled: data.can_edit,
    placeholderData: (previous) => previous,
    retry: false,
  });
  const shown: Contents | undefined = contents.data;
  const label = (block: LayoutBlock) =>
    isShape(block.key)
      ? t(`printTemplates.shapes.${block.key.split("-")[0]}`, {
          n: block.key.split("-")[1],
        })
      : block.key.startsWith("text-")
        ? t("printTemplates.ownText")
        : t(`printTemplates.blocks.${block.key}`, {
            defaultValue: labels[block.key]?.label ?? block.key,
          });

  const snapshot = (): Snapshot => ({ blocks, tableHeight, details, logo });
  const remember = () => {
    typing.current = null;
    setPast((list) => [...list.slice(-99), snapshot()]);
    setFuture([]);
    setChanged(true);
  };
  const apply = (state: Snapshot) => {
    setBlocks(state.blocks);
    setTableHeight(state.tableHeight);
    setDetails(state.details);
    setLogo(state.logo);
    setChanged(true);
  };
  const undo = () => {
    typing.current = null;
    if (!past.length) return;
    setFuture((list) => [snapshot(), ...list]);
    apply(past[past.length - 1]);
    setPast((list) => list.slice(0, -1));
  };
  const redo = () => {
    typing.current = null;
    if (!future.length) return;
    setPast((list) => [...list, snapshot()]);
    apply(future[0]);
    setFuture((list) => list.slice(1));
  };
  /** Change a block. "step" is one undo step; "typing" joins the changes typed into the same box
   * into one step; "drag" adds to the step remembered when the drag began. */
  const update = (
    key: string,
    change: Partial<LayoutBlock>,
    how: "step" | "typing" | "drag" = "step",
  ) => {
    const field = `${key}:${Object.keys(change).sort().join(",")}`;
    const typed = Object.keys(change).every((k) => TYPED.has(k));
    if (how === "step" || (how === "typing" && !typed)) remember();
    else if (how === "typing" && typing.current !== field) {
      remember();
      typing.current = field;
    }
    setBlocks((now) =>
      now.map((b) => (b.key === key ? fit({ ...b, ...change }, size) : b)),
    );
    setChanged(true);
  };
  const done = (fresh: TemplatePage) => {
    queryClient.setQueryData(templateKey(data.document, design), fresh);
    if (data.design?.is_default)
      queryClient.setQueryData(templateKey(data.document, null), fresh);
    void queryClient.invalidateQueries({ queryKey: templatesKey, exact: true });
  };
  const save = useMutation({
    mutationFn: () => saveTemplate(data.document, layout, note, design),
    onSuccess: done,
  });
  const reset = useMutation({
    mutationFn: () => resetTemplate(data.document, design),
    onSuccess: done,
  });
  const restore = useMutation({
    mutationFn: (version: number) =>
      restoreTemplate(data.document, version, design),
    onSuccess: done,
  });
  const preview = useMutation({
    mutationFn: () => previewTemplate(data.document, layout),
    onSuccess: (pdf) => {
      const url = URL.createObjectURL(pdf);
      window.open(url, "_blank", "noopener");
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    },
  });

  const texts = blocks.filter((b) => b.key.startsWith("text-"));
  const add = (prefix: string, extra: Partial<LayoutBlock>) => {
    let n = 1;
    while (blocks.some((b) => b.key === `${prefix}-${n}`)) n += 1;
    const block: LayoutBlock = {
      key: `${prefix}-${n}`,
      x: 0,
      y: 0,
      w: 60,
      h: 10,
      size: 9,
      align: "left",
      ...extra,
    };
    remember();
    setBlocks((now) => [...now, block]);
    setSelected(block.key);
  };
  const addText = () => add("text", { text: t("printTemplates.newText") });
  const shapes = blocks.filter((b) => isShape(b.key));
  const images = data.images ?? [];
  const remove = (key: string) => {
    remember();
    setBlocks((now) => now.filter((b) => b.key !== key));
    setSelected(null);
  };

  // Moving and resizing with a mouse or a finger (pointer events; no library).
  const start = (
    event: PointerEvent,
    block: LayoutBlock,
    mode: "move" | "size",
  ) => {
    if (!edit) return;
    event.preventDefault();
    event.stopPropagation();
    (event.target as HTMLElement).setPointerCapture?.(event.pointerId);
    drag.current = {
      key: block.key,
      mode,
      x: event.clientX,
      y: event.clientY,
      start: block,
    };
    setSelected(block.key);
  };
  const move = (event: PointerEvent) => {
    const now = drag.current;
    const box = canvas.current?.getBoundingClientRect();
    if (!now || !box || !box.width) return;
    const perMm = box.width / size.width;
    const dx = (event.clientX - now.x) / perMm;
    const dy = (event.clientY - now.y) / perMm;
    if (!Number.isFinite(dx) || !Number.isFinite(dy)) return;
    if (!now.moved) {
      // One undo step for the whole drag, taken when the block first moves.
      now.moved = true;
      remember();
    }
    const s = now.start;
    const to = (mm: number) => (snap ? Math.round(mm / snap) * snap : mm);
    update(
      now.key,
      now.mode === "move"
        ? { x: to(s.x + dx), y: to(s.y + dy) }
        : { w: to(s.w + dx), h: to(s.h + dy) },
      "drag",
    );
  };
  const stop = () => {
    drag.current = null;
  };
  // The arrow keys move the chosen block by 1 mm; with Shift they change its size.
  // Ctrl+Z undoes and Ctrl+Y (or Ctrl+Shift+Z) redoes one step, wherever the focus is on the
  // page, except while typing words in a text box, where they undo the typing as usual.
  const shortcuts = useRef<(event: globalThis.KeyboardEvent) => void>(() => {});
  shortcuts.current = (event) => {
    if (!edit || !(event.ctrlKey || event.metaKey) || event.altKey) return;
    if (typesText(event.target)) return;
    const key = event.key.toLowerCase();
    if (key === "z" && !event.shiftKey) undo();
    else if (key === "y" || (key === "z" && event.shiftKey)) redo();
    else return;
    event.preventDefault();
  };
  useEffect(() => {
    const listen = (event: globalThis.KeyboardEvent) =>
      shortcuts.current(event);
    window.addEventListener("keydown", listen);
    return () => window.removeEventListener("keydown", listen);
  }, []);
  const keys = (event: KeyboardEvent, block: LayoutBlock) => {
    const step: Record<string, [number, number]> = {
      ArrowLeft: [-1, 0],
      ArrowRight: [1, 0],
      ArrowUp: [0, -1],
      ArrowDown: [0, 1],
    };
    const d = step[event.key]?.map((n) => n * (snap || 1)) as
      [number, number] | undefined;
    if (!edit || !d) return;
    event.preventDefault();
    update(
      block.key,
      event.shiftKey
        ? { w: block.w + d[0], h: block.h + d[1] }
        : { x: block.x + d[0], y: block.y + d[1] },
    );
  };

  const chosen = blocks.find((b) => b.key === selected);
  const pct = (mm: number, of: number) => `${(mm / of) * 100}%`;
  // Tax documents: a box the law asks for keeps a readable text size (spec 6.1).
  const minSize = (block: LayoutBlock) => {
    const sizes = data.min_sizes ?? {};
    if (block.key.startsWith("text-") || labels[block.key]?.may_hide) return 6;
    return sizes[block.key] ?? sizes["*"] ?? 6;
  };
  const needs = (block: LayoutBlock) => shown?.blocks[block.key]?.needed ?? 0;
  const tooSmall = (block: LayoutBlock) =>
    !block.hidden && block.key !== data.table && needs(block) > block.h + 0.5;
  const items = blocks.find((b) => b.key === data.table);
  const tableEnds =
    items && shown?.blocks[items.key] ? items.y + needs(items) : null;

  return (
    <>
      <section className="panel" aria-label={t("printTemplates.layout")}>
        <h2>
          {data.label} ·{" "}
          {data.version
            ? t("printTemplates.version", { version: data.version })
            : t("printTemplates.standard")}
        </h2>
        {edit ? (
          <p className="muted">{t("printTemplates.howTo")}</p>
        ) : (
          <p className="muted">
            {t(
              data.design?.archived
                ? "printTemplates.deletedHelp"
                : "printTemplates.viewOnly",
            )}
          </p>
        )}
        {shown?.sample && (
          <p className="muted">
            {t("printTemplates.sample", { sample: shown.sample })}
          </p>
        )}
        {data.can_edit && shown && !shown.sample && (
          <p className="muted">{t("printTemplates.noSample")}</p>
        )}
        <fieldset disabled={!edit}>
          <legend>{t("printTemplates.tableHeight")}</legend>
          {(["fixed", "fit"] as TableHeight[]).map((value) => (
            <label key={value} className="check">
              <input
                type="radio"
                name="table-height"
                checked={tableHeight === value}
                onChange={() => {
                  remember();
                  setTableHeight(value);
                }}
              />
              <span>{t(`printTemplates.tableHeights.${value}`)}</span>
            </label>
          ))}
        </fieldset>
        <div
          className="row-actions designer-tools"
          role="toolbar"
          aria-label={t("printTemplates.tools")}
        >
          {edit && (
            <>
              <button
                type="button"
                className="secondary small"
                onClick={undo}
                disabled={!past.length}
              >
                {t("printTemplates.stepBack")}
              </button>
              <button
                type="button"
                className="secondary small"
                onClick={redo}
                disabled={!future.length}
              >
                {t("printTemplates.stepForward")}
              </button>
            </>
          )}
          <label className="check">
            <input
              type="checkbox"
              checked={showGrid}
              onChange={(e) => setShowGrid(e.target.checked)}
            />
            <span>{t("printTemplates.grid")}</span>
          </label>
          {edit && (
            <label>
              {t("printTemplates.snap")}
              <select
                value={snap}
                onChange={(e) => setSnap(Number(e.target.value))}
              >
                {[0, 1, 2, 5].map((n) => (
                  <option key={n} value={n}>
                    {n
                      ? t("printTemplates.snapTo", { mm: n })
                      : t("printTemplates.snapOff")}
                  </option>
                ))}
              </select>
            </label>
          )}
          <button
            type="button"
            className="secondary small"
            onClick={() => setZoom((z) => Math.max(50, z - 25))}
            disabled={zoom <= 50}
          >
            {t("printTemplates.zoomOut")}
          </button>
          <span aria-live="polite">{t("printTemplates.zoom", { zoom })}</span>
          <button
            type="button"
            className="secondary small"
            onClick={() => setZoom((z) => Math.min(200, z + 25))}
            disabled={zoom >= 200}
          >
            {t("printTemplates.zoomIn")}
          </button>
        </div>
        <div className="designer">
          <div className="designer-zoom">
            <div
              ref={canvas}
              className={`designer-page${showGrid ? " has-grid" : ""}`}
              style={{
                aspectRatio: `${size.width} / ${size.height}`,
                width: `${zoom}%`,
                backgroundSize: showGrid
                  ? `${(5 / size.width) * 100}% ${(5 / size.height) * 100}%`
                  : undefined,
              }}
              onPointerMove={move}
              onPointerUp={stop}
              onPointerCancel={stop}
              onPointerDown={() => setSelected(null)}
            >
              {blocks.map((block) => (
                <div
                  key={block.key}
                  role="button"
                  tabIndex={0}
                  aria-label={label(block)}
                  aria-pressed={selected === block.key}
                  className={`designer-block${isShape(block.key) ? " is-shape" : ""}${block.hidden ? " is-hidden" : ""}${selected === block.key ? " is-selected" : ""}${block.key === data.table ? " is-table" : ""}${shown?.blocks[block.key] ? " has-contents" : ""}${tooSmall(block) ? " is-too-small" : ""}`}
                  style={{
                    left: pct(block.x, size.width),
                    top: pct(block.y, size.height),
                    width: pct(block.w, size.width),
                    height: pct(block.h, size.height),
                  }}
                  onPointerDown={(e) => start(e, block, "move")}
                  onKeyDown={(e) => keys(e, block)}
                  onFocus={() => setSelected(block.key)}
                >
                  {isShape(block.key) ? (
                    <Shape block={block} page={size.width} />
                  ) : shown?.blocks[block.key] ? (
                    <Printed
                      contents={shown.blocks[block.key]}
                      page={size.width}
                    />
                  ) : (
                    <span>
                      {block.key.startsWith("text-")
                        ? block.text
                        : label(block)}
                    </span>
                  )}
                  <span className="designer-tag">{label(block)}</span>
                  {edit && (
                    <span
                      className="designer-handle"
                      aria-hidden="true"
                      onPointerDown={(e) => start(e, block, "size")}
                    />
                  )}
                </div>
              ))}
              {tableEnds !== null &&
                items &&
                tableEnds < items.y + items.h - 1 && (
                  <div
                    className="designer-table-end"
                    style={{ top: pct(tableEnds, size.height) }}
                    aria-hidden="true"
                  />
                )}
            </div>
          </div>
          <div className="designer-side">
            {items && tableEnds !== null && (
              <p className="muted">
                {tableEnds > items.y + items.h + 0.5
                  ? t("printTemplates.tableLonger")
                  : t(
                      tableHeight === "fixed"
                        ? "printTemplates.tableFixedNote"
                        : "printTemplates.tableFitNote",
                      {
                        mm: Math.max(
                          0,
                          Math.round(items.y + items.h - tableEnds),
                        ),
                      },
                    )}
              </p>
            )}
            {chosen && isShape(chosen.key) ? (
              <ShapeForm
                block={chosen}
                label={label(chosen)}
                images={images}
                edit={edit}
                onChange={(c) => update(chosen.key, c, "typing")}
                onRemove={() => remove(chosen.key)}
              />
            ) : chosen ? (
              <BlockForm
                block={chosen}
                needs={tooSmall(chosen) ? Math.ceil(needs(chosen)) : null}
                label={label(chosen)}
                mayHide={
                  chosen.key.startsWith("text-") ||
                  !!labels[chosen.key]?.may_hide
                }
                minSize={minSize(chosen)}
                fonts={data.fonts ?? ["helvetica"]}
                edit={edit}
                onChange={(c) => update(chosen.key, c, "typing")}
                onAllFonts={(font) => {
                  remember();
                  setBlocks((now) =>
                    now.map((b) => (isShape(b.key) ? b : { ...b, font })),
                  );
                }}
                onRemove={() => remove(chosen.key)}
              />
            ) : (
              <p className="muted">{t("printTemplates.pick")}</p>
            )}
            {chosen && edit && (
              <div className="row-actions">
                <button
                  type="button"
                  className="secondary small"
                  onClick={() =>
                    update(chosen.key, { x: (size.width - chosen.w) / 2 })
                  }
                >
                  {t("printTemplates.centre")}
                </button>
                <button
                  type="button"
                  className="secondary small"
                  onClick={() => update(chosen.key, { x: 0, w: size.width })}
                >
                  {t("printTemplates.fullWidth")}
                </button>
              </div>
            )}
            {edit && (
              <div className="row-actions">
                <button
                  type="button"
                  className="secondary"
                  onClick={addText}
                  disabled={texts.length >= MAX_TEXT_BLOCKS}
                >
                  {t("printTemplates.addText")}
                </button>
                <button
                  type="button"
                  className="secondary"
                  onClick={() => add("line", { w: 60, h: 4, weight: 0.75 })}
                  disabled={shapes.length >= MAX_SHAPES}
                >
                  {t("printTemplates.addLine")}
                </button>
                <button
                  type="button"
                  className="secondary"
                  onClick={() => add("box", { w: 60, h: 20, weight: 0.75 })}
                  disabled={shapes.length >= MAX_SHAPES}
                >
                  {t("printTemplates.addBox")}
                </button>
                <button
                  type="button"
                  className="secondary"
                  onClick={() =>
                    add("pic", { w: 30, h: 20, image: images[0]?.id })
                  }
                  disabled={shapes.length >= MAX_SHAPES || images.length === 0}
                  title={
                    images.length === 0
                      ? t("printTemplates.uploadFirst")
                      : undefined
                  }
                >
                  {t("printTemplates.addPicture")}
                </button>
              </div>
            )}
          </div>
        </div>
        {edit && (
          <div className="row-actions">
            <label>
              {t("printTemplates.note")}
              <input
                value={note}
                maxLength={200}
                onChange={(e) => setNote(e.target.value)}
              />
            </label>
            <button
              type="button"
              className="secondary"
              onClick={() => preview.mutate()}
              disabled={preview.isPending}
            >
              {t("printTemplates.preview")}
            </button>
            <button
              type="button"
              onClick={() => save.mutate()}
              disabled={!changed || save.isPending}
            >
              {t("printTemplates.save")}
            </button>
            <button
              type="button"
              className="secondary"
              disabled={!changed}
              onClick={() => {
                setBlocks(data.layout.blocks);
                setTableHeight(data.layout.table_height ?? "fit");
                setDetails(data.layout.details ?? {});
                setLogo(data.layout.logo ?? null);
                setPast([]);
                setFuture([]);
                setChanged(false);
              }}
            >
              {t("printTemplates.undo")}
            </button>
            {data.version !== null && (
              <button
                type="button"
                className="secondary"
                onClick={() =>
                  window.confirm(t("printTemplates.resetConfirm")) &&
                  reset.mutate()
                }
                disabled={reset.isPending}
              >
                {t("printTemplates.reset")}
              </button>
            )}
          </div>
        )}
        <ErrorLine
          error={save.error ?? preview.error ?? reset.error ?? restore.error}
        />
      </section>
      <Letterhead
        data={data}
        edit={edit}
        details={details}
        logo={logo ?? null}
        onDetails={(next) => {
          remember();
          setDetails(next);
        }}
        onLogo={(next) => {
          remember();
          setLogo(next);
        }}
      />
      <History
        data={data}
        onRestore={(v) => restore.mutate(v)}
        busy={restore.isPending}
      />
    </>
  );
}

function BlockForm(props: {
  block: LayoutBlock;
  /** The height the block's contents need, when its box is smaller. */
  needs: number | null;
  label: string;
  mayHide: boolean;
  /** The smallest text size allowed (a tax document's required box). */
  minSize: number;
  fonts: Font[];
  edit: boolean;
  onChange: (change: Partial<LayoutBlock>) => void;
  onAllFonts: (font: Font) => void;
  onRemove: () => void;
}) {
  const { t } = useTranslation();
  const { block, edit, onChange } = props;
  const own = block.key.startsWith("text-");
  const number = (
    key: "x" | "y" | "w" | "h" | "size",
    min: number,
    max: number,
  ) => (
    <label>
      {t(`printTemplates.field.${key}`)}
      <input
        type="number"
        min={min}
        max={max}
        value={block[key]}
        disabled={!edit}
        onChange={(e) =>
          e.target.value !== "" && onChange({ [key]: Number(e.target.value) })
        }
      />
    </label>
  );
  return (
    <form
      className="form-grid"
      aria-label={props.label}
      onSubmit={(e) => e.preventDefault()}
    >
      <h3 className="wide">{props.label}</h3>
      {props.needs !== null && (
        <p className="wide form-error" role="status">
          {t("printTemplates.tooSmall", { mm: props.needs })}
        </p>
      )}
      {number("x", 0, 182)}
      {number("y", 0, 269)}
      {number("w", 5, 182)}
      {number("h", 4, 269)}
      {number("size", props.minSize, 24)}
      {props.minSize > 6 && (
        <p className="wide muted">
          {t("printTemplates.lawSize", { size: props.minSize })}
        </p>
      )}
      <label>
        {t("printTemplates.field.font")}
        <select
          value={block.font ?? "helvetica"}
          disabled={!edit}
          onChange={(e) => onChange({ font: e.target.value as Font })}
        >
          {props.fonts.map((f) => (
            <option key={f} value={f}>
              {t(`printTemplates.fonts.${f}`)}
            </option>
          ))}
        </select>
      </label>
      <label>
        {t("printTemplates.field.colour")}
        <input
          type="color"
          value={block.colour ?? "#000000"}
          disabled={!edit}
          onChange={(e) =>
            onChange({
              colour: e.target.value === "#000000" ? undefined : e.target.value,
            })
          }
        />
      </label>
      <label className="check wide">
        <input
          type="checkbox"
          checked={!!block.bold}
          disabled={!edit}
          onChange={(e) => onChange({ bold: e.target.checked || undefined })}
        />
        {t("printTemplates.bold")}
      </label>
      {edit && (
        <div className="wide row-actions">
          {block.colour && (
            <button
              type="button"
              className="secondary small"
              onClick={() => onChange({ colour: undefined })}
            >
              {t("printTemplates.black")}
            </button>
          )}
          <button
            type="button"
            className="secondary small"
            onClick={() => props.onAllFonts(block.font ?? "helvetica")}
          >
            {t("printTemplates.fontForAll")}
          </button>
        </div>
      )}
      <label>
        {t("printTemplates.field.align")}
        <select
          value={block.align}
          disabled={!edit}
          onChange={(e) => onChange({ align: e.target.value as Align })}
        >
          {ALIGNS.map((a) => (
            <option key={a} value={a}>
              {t(`printTemplates.align.${a}`)}
            </option>
          ))}
        </select>
      </label>
      {own && (
        <label className="wide">
          {t("printTemplates.field.text")}
          <textarea
            value={block.text ?? ""}
            maxLength={500}
            disabled={!edit}
            onChange={(e) => onChange({ text: e.target.value })}
          />
        </label>
      )}
      {props.mayHide && !own && (
        <label className="wide">
          <input
            type="checkbox"
            checked={!!block.hidden}
            disabled={!edit}
            onChange={(e) =>
              onChange({ hidden: e.target.checked || undefined })
            }
          />{" "}
          {t("printTemplates.hide")}
        </label>
      )}
      {own && edit && (
        <div className="wide">
          <button
            type="button"
            className="danger small"
            onClick={props.onRemove}
          >
            {t("printTemplates.removeText")}
          </button>
        </div>
      )}
    </form>
  );
}

/** The letterhead's logo and the company details it shows, ticked one by one (owner, 25 Dec
 * 2026, as QuickBooks' Basic Customisation). Pictures are uploaded here for the logo. */
function Letterhead(props: {
  data: TemplatePage;
  edit: boolean;
  details: Record<string, boolean>;
  logo: "none" | number | null;
  onDetails: (details: Record<string, boolean>) => void;
  onLogo: (logo: "none" | number | null) => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { data, edit, details, logo } = props;
  const [file, setFile] = useState<File | null>(null);
  const [images, setImages] = useState(data.images ?? []);
  const upload = useMutation({
    mutationFn: () => uploadImage(file!, file!.name),
    onSuccess: (answer) => {
      setImages(answer.images);
      setFile(null);
      props.onLogo(answer.id);
      void queryClient.invalidateQueries({ queryKey: ["print-templates"] });
    },
  });
  const archive = useMutation({
    mutationFn: (id: number) => archiveImage(id),
    onSuccess: (answer) => setImages(answer.images),
  });
  const choice =
    logo === null ? "company" : logo === "none" ? "none" : "picture";
  const picked = typeof logo === "number" ? logo : null;
  return (
    <section className="panel" aria-label={t("printTemplates.letterhead")}>
      <h2>{t("printTemplates.letterhead")}</h2>
      <p className="muted">{t("printTemplates.letterheadHelp")}</p>
      <fieldset disabled={!edit}>
        <legend>{t("printTemplates.logo")}</legend>
        {(["company", "none", "picture"] as const).map((value) => (
          <label key={value} className="check">
            <input
              type="radio"
              name="logo"
              checked={choice === value}
              disabled={
                value === "picture" && images.length === 0 && picked === null
              }
              onChange={() =>
                props.onLogo(
                  value === "company"
                    ? null
                    : value === "none"
                      ? "none"
                      : (images[0]?.id ?? null),
                )
              }
            />
            <span>{t(`printTemplates.logos.${value}`)}</span>
          </label>
        ))}
        {choice === "picture" && (
          <label>
            {t("printTemplates.picture")}
            <select
              value={picked ?? ""}
              onChange={(e) => props.onLogo(Number(e.target.value))}
            >
              {picked !== null && !images.some((i) => i.id === picked) && (
                <option value={picked}>
                  {t("printTemplates.archivedPicture")}
                </option>
              )}
              {images.map((i) => (
                <option key={i.id} value={i.id}>
                  {i.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {picked !== null && (
          <img
            className="print-picture"
            src={imageUrl(picked)}
            alt={t("printTemplates.logo")}
          />
        )}
      </fieldset>
      {edit && (
        <div className="row-actions">
          <label>
            {t("printTemplates.uploadPicture")}
            <FileInput
              accept="image/png,image/jpeg"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
          </label>
          <button
            type="button"
            className="secondary"
            disabled={!file || upload.isPending}
            onClick={() => upload.mutate()}
          >
            {t("printTemplates.upload")}
          </button>
          {picked !== null && images.some((i) => i.id === picked) && (
            <button
              type="button"
              className="secondary"
              onClick={() => archive.mutate(picked)}
            >
              {t("printTemplates.removePicture")}
            </button>
          )}
        </div>
      )}
      <ErrorLine error={upload.error ?? archive.error} />
      {(data.details ?? []).length > 0 && (
        <fieldset disabled={!edit}>
          <legend>{t("printTemplates.detailsTitle")}</legend>
          {(data.details ?? []).map((d) => (
            <label key={d.key} className="check">
              <input
                type="checkbox"
                checked={details[d.key] ?? d.standard}
                onChange={(e) => {
                  const next = { ...details };
                  if (e.target.checked === d.standard) delete next[d.key];
                  else next[d.key] = e.target.checked;
                  props.onDetails(next);
                }}
              />
              <span>
                {t(`printTemplates.detail.${d.key}`, { defaultValue: d.label })}
              </span>
            </label>
          ))}
        </fieldset>
      )}
    </section>
  );
}

/** A line, a box or a picture as it prints. */
function Shape({ block, page }: { block: LayoutBlock; page: number }) {
  const thick = `max(1px, ${(((block.weight ?? 0.75) * 0.3528) / page) * 100}cqw)`;
  const colour = block.colour ?? "#000000";
  const kind = block.key.split("-")[0];
  if (kind === "line") {
    const across = block.w >= block.h;
    return (
      <div
        className="designer-shape-line"
        aria-hidden="true"
        style={
          across
            ? {
                top: "50%",
                left: 0,
                right: 0,
                borderTop: `${thick} solid ${colour}`,
              }
            : {
                left: "50%",
                top: 0,
                bottom: 0,
                borderLeft: `${thick} solid ${colour}`,
              }
        }
      />
    );
  }
  if (kind === "box") {
    return (
      <div
        className="designer-shape-box"
        aria-hidden="true"
        style={{
          border: block.weight ? `${thick} solid ${colour}` : "none",
          background: block.fill ?? "transparent",
        }}
      />
    );
  }
  return block.image ? (
    <img
      className="designer-shape-picture"
      src={imageUrl(block.image)}
      alt=""
    />
  ) : null;
}

function ShapeForm(props: {
  block: LayoutBlock;
  label: string;
  images: { id: number; name: string }[];
  edit: boolean;
  onChange: (change: Partial<LayoutBlock>) => void;
  onRemove: () => void;
}) {
  const { t } = useTranslation();
  const { block, edit, onChange } = props;
  const kind = block.key.split("-")[0];
  const number = (
    key: "x" | "y" | "w" | "h" | "weight",
    min: number,
    max: number,
    step = 1,
  ) => (
    <label>
      {t(`printTemplates.field.${key}`)}
      <input
        type="number"
        min={min}
        max={max}
        step={step}
        value={block[key] ?? 0.75}
        disabled={!edit}
        onChange={(e) =>
          e.target.value !== "" && onChange({ [key]: Number(e.target.value) })
        }
      />
    </label>
  );
  return (
    <form
      className="form-grid"
      aria-label={props.label}
      onSubmit={(e) => e.preventDefault()}
    >
      <h3 className="wide">{props.label}</h3>
      {number("x", 0, 181)}
      {number("y", 0, 268)}
      {number("w", 1, 182)}
      {number("h", 1, 269)}
      {kind !== "pic" && number("weight", kind === "line" ? 0.25 : 0, 4, 0.25)}
      {kind !== "pic" && (
        <label>
          {t("printTemplates.field.colour")}
          <input
            type="color"
            value={block.colour ?? "#000000"}
            disabled={!edit}
            onChange={(e) => onChange({ colour: e.target.value })}
          />
        </label>
      )}
      {kind === "box" && (
        <label className="check wide">
          <input
            type="checkbox"
            checked={!!block.fill}
            disabled={!edit}
            onChange={(e) =>
              onChange({ fill: e.target.checked ? "#f2f2f2" : undefined })
            }
          />
          <span>{t("printTemplates.shaded")}</span>
        </label>
      )}
      {kind === "box" && block.fill && (
        <label>
          {t("printTemplates.field.fill")}
          <input
            type="color"
            value={block.fill}
            disabled={!edit}
            onChange={(e) => onChange({ fill: e.target.value })}
          />
        </label>
      )}
      {kind === "pic" && (
        <label className="wide">
          {t("printTemplates.picture")}
          <select
            value={block.image ?? ""}
            disabled={!edit}
            onChange={(e) => onChange({ image: Number(e.target.value) })}
          >
            {props.images.map((i) => (
              <option key={i.id} value={i.id}>
                {i.name}
              </option>
            ))}
          </select>
        </label>
      )}
      {edit && (
        <div className="wide">
          <button
            type="button"
            className="danger small"
            onClick={props.onRemove}
          >
            {t("printTemplates.removeShape")}
          </button>
        </div>
      )}
    </form>
  );
}

function History({
  data,
  onRestore,
  busy,
}: {
  data: TemplatePage;
  onRestore: (version: number) => void;
  busy: boolean;
}) {
  const { t } = useTranslation();
  return (
    <section className="panel" aria-label={t("printTemplates.history")}>
      <h2>{t("printTemplates.history")}</h2>
      {data.history.length === 0 ? (
        <p className="muted">{t("printTemplates.noHistory")}</p>
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>{t("printTemplates.col.version")}</th>
                <th>{t("printTemplates.col.note")}</th>
                <th>{t("printTemplates.col.by")}</th>
                <th>{t("printTemplates.col.at")}</th>
                {data.can_edit && <th />}
              </tr>
            </thead>
            <tbody>
              {data.history.map((h) => (
                <tr key={h.version}>
                  <td>{h.version}</td>
                  <td>{h.note || "—"}</td>
                  <td>{h.by}</td>
                  <td>{formatDateTime(h.at)}</td>
                  {data.can_edit && (
                    <td>
                      {h.version !== data.version && (
                        <button
                          type="button"
                          className="secondary small"
                          disabled={busy}
                          onClick={() => onRestore(h.version)}
                        >
                          {t("printTemplates.restore")}
                        </button>
                      )}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

const FAMILIES: Record<Font, string> = {
  helvetica: "Helvetica, Arial, sans-serif",
  times: '"Times New Roman", Times, serif',
  courier: '"Courier New", Courier, monospace',
};

/** A block drawn with what it prints: text at its size, tables with their ruled lines, the logo.
 * Sizes are in millimetres of the page, drawn as a share of the page's width (cqw), so the block
 * looks as printed at any screen size. */
function Printed({
  contents,
  page,
}: {
  contents: BlockContents;
  page: number;
}) {
  const u = (mm: number) => `${(mm / page) * 100}cqw`;
  const pt = (points: number) => u(points * 0.3528);
  return (
    <div className="designer-printed" aria-hidden="true">
      {contents.items.map((piece, i) => (
        <PrintedPiece key={i} piece={piece} u={u} pt={pt} />
      ))}
    </div>
  );
}

function PrintedPiece({
  piece,
  u,
  pt,
}: {
  piece: Piece;
  u: (mm: number) => string;
  pt: (points: number) => string;
}) {
  if (piece.t === "p") {
    const style: CSSProperties = {
      fontFamily: FAMILIES[piece.font ?? "helvetica"],
      fontSize: pt(piece.size),
      lineHeight: pt(piece.leading),
      fontWeight: piece.bold ? 700 : 400,
      textAlign: piece.align,
      color: piece.colour ?? undefined,
      marginTop: u(piece.before),
      marginBottom: u(piece.after),
    };
    return <div style={style}>{piece.text || "\u00a0"}</div>;
  }
  if (piece.t === "image") {
    return piece.src ? (
      <img
        src={piece.src}
        alt=""
        style={{ width: u(piece.w), height: u(piece.h), display: "block" }}
      />
    ) : null;
  }
  if (piece.t === "rule") return <hr />;
  if (piece.t === "space") return <div style={{ height: u(piece.h) }} />;
  const total =
    piece.cols.reduce<number>((sum, w) => sum + (w ?? 0), 0) ||
    piece.width ||
    1;
  const line = (points: number) =>
    points > 0 ? `max(1px, ${pt(points)}) solid #333` : undefined;
  const cell = (c: Cell): CSSProperties => ({
    borderTop: line(c.b[0]),
    borderRight: line(c.b[1]),
    borderBottom: line(c.b[2]),
    borderLeft: line(c.b[3]),
    background: c.bg ?? undefined,
    padding: `${pt(3)} ${pt(6)}`,
    verticalAlign: "top",
  });
  return (
    <table
      className="designer-table"
      style={{ width: u(piece.width || total) }}
    >
      <colgroup>
        {piece.cols.map((w, i) => (
          <col
            key={i}
            style={w ? { width: `${(w / total) * 100}%` } : undefined}
          />
        ))}
      </colgroup>
      <tbody>
        {piece.rows.map((row, r) => (
          <tr key={r}>
            {row.map((c, i) =>
              c.skip ? null : (
                <td
                  key={i}
                  colSpan={c.span?.[0]}
                  rowSpan={c.span?.[1]}
                  style={cell(c)}
                >
                  {c.items.map((inner, j) => (
                    <PrintedPiece key={j} piece={inner} u={u} pt={pt} />
                  ))}
                </td>
              ),
            )}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
