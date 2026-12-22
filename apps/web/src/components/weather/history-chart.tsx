import { formatNumber, formatUtcTime } from "@/lib/format";
import { chartGeometry, type Point } from "@/lib/history";

const WIDTH = 320;
const HEIGHT = 96;
/** Room so the dots at the edges are not clipped. */
const INSET = 6;

export type HistoryPoint = Point & { observedAt: string; color: string };

/**
 * One metric of one city over time: a quiet line, one dot per reading in the colour of that
 * reading's temperature. Drawn as plain SVG on the server; the numbers sit in HTML around it, so
 * text never scales with the drawing.
 */
export function HistoryChart({
  title,
  unit,
  points,
  minSpan,
  fractionDigits = 1,
}: {
  title: string;
  unit: string;
  points: HistoryPoint[];
  /** The smallest range of values the chart spans: see `chartGeometry`. */
  minSpan: number;
  fractionDigits?: number;
}) {
  const { points: plotted, path } = chartGeometry(points, {
    width: WIDTH - INSET * 2,
    height: HEIGHT - INSET * 2,
    minSpan,
  });
  if (plotted.length === 0) return null;

  const values = points.map((p) => p.value);
  const latest = plotted[plotted.length - 1];
  const format = (value: number) => `${formatNumber(value, fractionDigits)}${unit}`;

  return (
    <figure className="space-y-3 rounded-xl border border-border p-4">
      <figcaption className="flex items-baseline justify-between gap-3">
        <span className="text-sm text-muted-foreground">{title}</span>
        <span className="font-display text-xl font-semibold tabular-nums">
          {format(latest.value)}
        </span>
      </figcaption>
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        className="h-auto w-full overflow-visible"
        role="img"
        aria-label={`${title}: ${plotted.length} readings, from ${format(Math.min(...values))} to ${format(Math.max(...values))}`}
      >
        <g transform={`translate(${INSET} ${INSET})`}>
          <path
            d={path}
            fill="none"
            stroke="currentColor"
            strokeWidth={1.5}
            strokeLinejoin="round"
            className="text-muted-foreground/50"
          />
          {plotted.map((p) => (
            <circle key={p.time} cx={p.x} cy={p.y} r={3.5} fill={p.color}>
              <title>{`${format(p.value)} at ${formatUtcTime(p.observedAt)}`}</title>
            </circle>
          ))}
        </g>
      </svg>
      <div className="flex justify-between text-xs text-muted-foreground tabular-nums">
        <span>{formatUtcTime(plotted[0].observedAt)}</span>
        <span>
          {format(Math.min(...values))} – {format(Math.max(...values))}
        </span>
        <span>{formatUtcTime(latest.observedAt)}</span>
      </div>
    </figure>
  );
}
