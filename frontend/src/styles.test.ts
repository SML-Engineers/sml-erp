import { readFileSync } from "node:fs";

const css = readFileSync(`${process.cwd()}/src/styles.css`, "utf8");

/** How deep each position of the style sheet is in { } blocks (comments left out). */
function depthAt(text: string): { depthOf: (index: number) => number; end: number; lowest: number } {
  const plain = text.replace(/\/\*[\s\S]*?\*\//g, (c) => " ".repeat(c.length));
  const depths: number[] = [];
  let depth = 0;
  let lowest = 0;
  for (const ch of plain) {
    depths.push(depth);
    if (ch === "{") depth += 1;
    if (ch === "}") depth -= 1;
    lowest = Math.min(lowest, depth);
  }
  return { depthOf: (i) => depths[i], end: depth, lowest };
}

test("every { in the style sheet is closed (testing T55)", () => {
  const { end, lowest } = depthAt(css);
  expect(lowest).toBe(0);
  expect(end).toBe(0);
});

test("the phone layout of stacked tables is a rule of its own, not inside another (testing T37, T55)", () => {
  const at = css.indexOf("table.stack-on-phone,");
  expect(at).toBeGreaterThan(0);
  const media = css.lastIndexOf("@media (max-width: 600px)", at);
  expect(media).toBeGreaterThan(0);
  expect(depthAt(css).depthOf(media)).toBe(0);
});
