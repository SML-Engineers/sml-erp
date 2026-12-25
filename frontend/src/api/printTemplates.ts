import { apiGet, apiPost, apiPostFile } from "./client";

/** Settings → Printed documents: where each part of a printed document goes (owner, 13 Nov 2026). */

export type Align = "left" | "center" | "right";

/** One block on the page, in millimetres from the top-left corner inside the margins. */
export interface LayoutBlock {
  key: string;
  x: number;
  y: number;
  w: number;
  h: number;
  size: number;
  align: Align;
  hidden?: boolean;
  /** Only for the owner's own text blocks (key "text-…"). */
  text?: string;
}

/** "fixed": the boxes below the items table stay where they were put; "fit" (or none, for
 * layouts saved before 25 Dec 2026): they move up to follow the end of the table. */
export type TableHeight = "fixed" | "fit";

export interface Layout {
  blocks: LayoutBlock[];
  table_height?: TableHeight;
}

/** A named template of a document (owner, 25 Dec 2026: several per document). */
export interface Design {
  id: number;
  name: string;
  is_default: boolean;
  archived: boolean;
  version?: number | null;
}

/** What a block prints, described by the server for the designer (print_layout.describe). */
export type Piece =
  | { t: "p"; text: string; size: number; leading: number; bold: boolean; align: Align; colour: string | null; before: number; after: number }
  | { t: "table"; cols: (number | null)[]; width: number; rows: Cell[][] }
  | { t: "image"; src: string; w: number; h: number }
  | { t: "rule" }
  | { t: "space"; h: number };

export interface Cell {
  items: Piece[];
  /** Ruled lines: top, right, bottom, left, in points. */
  b: [number, number, number, number];
  bg?: string | null;
  span?: [number, number];
  skip?: boolean;
}

export interface BlockContents {
  items: Piece[];
  /** How tall the block needs to be, in mm. */
  needed: number;
}

export interface Contents {
  sample: string | null;
  blocks: Record<string, BlockContents>;
}

export interface TemplateSummary {
  document: string;
  label: string;
  version: number | null;
  templates?: number;
}

export interface TemplatePage {
  document: string;
  label: string;
  design?: Design;
  designs?: Design[];
  page: { width: number; height: number };
  blocks: { key: string; label: string; may_hide: boolean }[];
  table: string;
  standard: Layout;
  layout: Layout;
  version: number | null;
  history: { version: number; note: string; by: string; at: string }[];
  can_edit: boolean;
}

export const templatesKey = ["print-templates"] as const;
export const templateKey = (document: string, design?: number | null) => ["print-templates", document, design ?? "default"] as const;
export const choicesKey = (document: string) => ["print-templates", document, "choices"] as const;

const base = (document: string) => `/print-templates/${document}/`;
const withDesign = (design?: number | null) => (design ? { design } : {});

export function listTemplates() {
  return apiGet<{ documents: TemplateSummary[]; can_edit: boolean }>("/print-templates/");
}

export function getTemplate(document: string, design?: number | null) {
  return apiGet<TemplatePage>(`${base(document)}${design ? `?design=${design}` : ""}`);
}

export function saveTemplate(document: string, layout: Layout, note: string, design?: number | null) {
  return apiPost<TemplatePage>(base(document), { layout, note, ...withDesign(design) });
}

export function resetTemplate(document: string, design?: number | null) {
  return apiPost<TemplatePage>(base(document), { reset: true, ...withDesign(design) });
}

export function restoreTemplate(document: string, version: number, design?: number | null) {
  return apiPost<TemplatePage>(base(document), { restore: version, ...withDesign(design) });
}

/** A new named template, starting as a copy of another. */
export function copyDesign(document: string, name: string, copyFrom?: number | null) {
  return apiPost<TemplatePage>(`${base(document)}designs/`, { name, copy_from: copyFrom ?? null });
}

export type DesignAction = "rename" | "make_default" | "archive" | "bring_back";

export function changeDesign(document: string, design: number, action: DesignAction, name?: string) {
  return apiPost<TemplatePage>(`${base(document)}designs/${design}/`, { action, ...(name !== undefined ? { name } : {}) });
}

/** The templates anyone printing may choose from, the default first. */
export function printChoices(document: string) {
  return apiGet<{ templates: { id: number; name: string; is_default: boolean }[] }>(`${base(document)}choices/`);
}

/** What each block prints for the latest real document (Admin and Director only). */
export function layoutContents(document: string, layout: Layout) {
  return apiPost<Contents>(`${base(document)}contents/`, { layout });
}

/** The latest document printed with this (unsaved) layout. */
export function previewTemplate(document: string, layout: Layout) {
  return apiPostFile(`${base(document)}preview/`, { layout });
}

/** A print link with the chosen template (none: the default). */
export const withTemplate = (url: string, template?: number | null) =>
  template ? `${url}${url.includes("?") ? "&" : "?"}template=${template}` : url;
