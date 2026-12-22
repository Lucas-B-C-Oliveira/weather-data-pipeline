import { describe, expect, it } from "vitest";
import { chartGeometry } from "./history";

const SIZE = { width: 100, height: 50 };

describe("chartGeometry", () => {
  it("draws oldest to newest, left to right, whatever the input order", () => {
    const { points, path } = chartGeometry(
      [
        { time: 3, value: 30 },
        { time: 1, value: 10 },
        { time: 2, value: 20 },
      ],
      SIZE,
    );

    expect(points.map((p) => p.time)).toEqual([1, 2, 3]);
    expect(points.map((p) => p.x)).toEqual([0, 50, 100]);
    expect(path.startsWith("M0 ")).toBe(true);
  });

  it("keeps every point off the edges, higher values higher up", () => {
    const { points } = chartGeometry(
      [
        { time: 1, value: 10 },
        { time: 2, value: 20 },
      ],
      SIZE,
    );

    const [low, high] = points;
    expect(high.y).toBeLessThan(low.y);
    for (const p of points) {
      expect(p.y).toBeGreaterThan(0);
      expect(p.y).toBeLessThan(SIZE.height);
    }
  });

  it("centres a single reading, or a flat line", () => {
    const single = chartGeometry([{ time: 1, value: 5 }], SIZE);
    expect(single.points[0]).toMatchObject({ x: 50, y: 25 });

    const flat = chartGeometry(
      [
        { time: 1, value: 5 },
        { time: 2, value: 5 },
      ],
      SIZE,
    );
    expect(flat.points.every((p) => p.y === 25)).toBe(true);
  });

  it("shows a small change as small, given a minimum span", () => {
    const points = [
      { time: 1, value: 1.1 },
      { time: 2, value: 1.2 },
    ];
    const tight = chartGeometry(points, SIZE);
    const spanned = chartGeometry(points, { ...SIZE, minSpan: 2 });

    const rise = (g: typeof tight) => g.points[0].y - g.points[1].y;
    expect(rise(tight)).toBeGreaterThan(30);
    expect(rise(spanned)).toBeLessThan(3);
    expect(spanned.domain[1] - spanned.domain[0]).toBe(2);
  });

  it("draws nothing without readings", () => {
    expect(chartGeometry([], SIZE)).toEqual({ points: [], path: "", domain: [0, 0] });
  });
});
