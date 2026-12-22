/**
 * Geometry of a small line chart of one metric over time: pure numbers in, SVG coordinates out,
 * so the drawing component stays declarative and this stays testable.
 */

export type Point = { time: number; value: number };

export type Plotted<T extends Point> = T & { x: number; y: number };

export type Geometry<T extends Point> = {
  points: Plotted<T>[];
  /** The line through every point, as an SVG path. */
  path: string;
  /** The value domain shown, padded so no point touches an edge. */
  domain: [min: number, max: number];
};

export function chartGeometry<T extends Point>(
  points: T[],
  {
    width,
    height,
    minSpan = 0,
  }: {
    width: number;
    height: number;
    /** The smallest range of values shown, so a change of 0.1 does not look like a cliff. */
    minSpan?: number;
  },
): Geometry<T> {
  if (points.length === 0) return { points: [], path: "", domain: [0, 0] };

  const sorted = [...points].sort((a, b) => a.time - b.time);
  const values = sorted.map((p) => p.value);
  const [low, high] = [Math.min(...values), Math.max(...values)];
  // A flat line with no minimum span still needs a range to sit in the middle of.
  const span = Math.max((high - low) * 1.3, minSpan) || 2;
  const middle = (low + high) / 2;
  const domain: [number, number] = [middle - span / 2, middle + span / 2];

  const first = sorted[0].time;
  const duration = sorted[sorted.length - 1].time - first;
  const x = (time: number) => (duration === 0 ? width / 2 : ((time - first) / duration) * width);
  const y = (value: number) => height - ((value - domain[0]) / (domain[1] - domain[0])) * height;

  const plotted = sorted.map((p) => ({ ...p, x: round(x(p.time)), y: round(y(p.value)) }));
  const path = plotted.map((p, i) => `${i === 0 ? "M" : "L"}${p.x} ${p.y}`).join(" ");
  return { points: plotted, path, domain };
}

function round(n: number): number {
  return Math.round(n * 10) / 10;
}
