import type { MapEdge, MapLane, MapNode } from "../api/relationshipMap";

/** Where each box of a relationship map goes: one column per stage (quotation … payment, left
 * to right) and one band per lane (sales on top, then customer advances, production and
 * purchasing below, so a line never runs behind a box of its own row), boxes of the
 * same column and lane stacked. Columns with nothing in them are closed up. */

export const BOX_W = 220;
export const BOX_H = 128;
const GAP_X = 56;
const GAP_Y = 22;
const LANE_GAP = 44;
const PAD = 24;

const LANES: MapLane[] = ["sales", "money", "production", "purchasing"];

export interface Placed {
  node: MapNode;
  x: number;
  y: number;
}

export interface Line {
  edge: MapEdge;
  path: string;
}

export interface Layout {
  boxes: Placed[];
  lines: Line[];
  width: number;
  height: number;
}

export function layout(nodes: MapNode[], edges: MapEdge[]): Layout {
  const stages = [...new Set(nodes.map((n) => n.stage))].sort((a, b) => a - b);
  const column = new Map(stages.map((s, i) => [s, i]));
  const lanes = LANES.filter((lane) => nodes.some((n) => n.lane === lane));
  const groups = new Map<string, MapNode[]>();
  for (const node of nodes) {
    const key = `${node.lane}|${column.get(node.stage)}`;
    groups.set(key, [...(groups.get(key) ?? []), node]);
  }
  const boxes: Placed[] = [];
  let top = PAD;
  for (const lane of lanes) {
    const rows = Math.max(...stages.map((_, c) => groups.get(`${lane}|${c}`)?.length ?? 0));
    const height = rows * BOX_H + (rows - 1) * GAP_Y;
    stages.forEach((_, c) => {
      const group = groups.get(`${lane}|${c}`) ?? [];
      const own = group.length * BOX_H + (group.length - 1) * GAP_Y;
      const offset = (height - own) / 2;
      group.forEach((node, i) => {
        boxes.push({ node, x: PAD + c * (BOX_W + GAP_X), y: top + offset + i * (BOX_H + GAP_Y) });
      });
    });
    top += height + LANE_GAP;
  }
  const at = new Map(boxes.map((b) => [b.node.id, b]));
  const lines: Line[] = [];
  for (const edge of edges) {
    const a = at.get(edge.from);
    const b = at.get(edge.to);
    if (a && b) lines.push({ edge, path: connect(a, b) });
  }
  return {
    boxes,
    lines,
    width: PAD * 2 + stages.length * BOX_W + Math.max(0, stages.length - 1) * GAP_X,
    height: Math.max(top - LANE_GAP + PAD, PAD * 2 + BOX_H),
  };
}

/** A smooth line from one box to the next: side to side across columns, top to bottom in
 * one column. */
function connect(a: Placed, b: Placed): string {
  if (Math.abs(a.x - b.x) < 1) {
    const down = b.y > a.y;
    const x = a.x + BOX_W / 2;
    const y1 = down ? a.y + BOX_H : a.y;
    const y2 = down ? b.y : b.y + BOX_H;
    const bend = (y2 - y1) / 2;
    return `M ${x} ${y1} C ${x + 30} ${y1 + bend}, ${x + 30} ${y2 - bend}, ${x} ${y2}`;
  }
  const forward = b.x > a.x;
  const x1 = forward ? a.x + BOX_W : a.x;
  const x2 = forward ? b.x : b.x + BOX_W;
  const y1 = a.y + BOX_H / 2;
  const y2 = b.y + BOX_H / 2;
  const bend = (x2 - x1) / 2;
  return `M ${x1} ${y1} C ${x1 + bend} ${y1}, ${x2 - bend} ${y2}, ${x2} ${y2}`;
}
