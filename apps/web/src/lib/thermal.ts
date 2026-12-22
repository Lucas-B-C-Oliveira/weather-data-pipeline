/**
 * The thermal scale: every city is drawn in the colour of its own temperature, from ice blue at
 * −10 °C to ember at 35 °C. Interpolated in sRGB between hand-picked stops that read well on the
 * night background.
 */

const STOPS: [celsius: number, rgb: [number, number, number]][] = [
  [-10, [90, 169, 255]],
  [5, [121, 211, 230]],
  [15, [168, 230, 181]],
  [25, [255, 199, 102]],
  [35, [255, 122, 89]],
];

export function thermalColor(celsius: number): string {
  const first = STOPS[0];
  const last = STOPS[STOPS.length - 1];
  if (celsius <= first[0]) return toRgb(first[1]);
  if (celsius >= last[0]) return toRgb(last[1]);

  const upper = STOPS.findIndex(([stop]) => stop >= celsius);
  const [fromC, from] = STOPS[upper - 1];
  const [toC, to] = STOPS[upper];
  const t = (celsius - fromC) / (toC - fromC);
  return toRgb([0, 1, 2].map((i) => from[i] + (to[i] - from[i]) * t) as [number, number, number]);
}

function toRgb([r, g, b]: [number, number, number]): string {
  return `rgb(${Math.round(r)} ${Math.round(g)} ${Math.round(b)})`;
}
