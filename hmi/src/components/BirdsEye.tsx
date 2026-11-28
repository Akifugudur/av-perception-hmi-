import { actionVar } from "../format";
import { Decision, TrackedObject } from "../types";

const W = 220;
const H = 300;
const MAX_RANGE = 40; // m
const HALF_WIDTH = 8; // m shown left/right
const PATH_HALF = 1.5; // must match DecisionConfig.path_half_width_m

const sx = (lat: number) => W / 2 + (lat / HALF_WIDTH) * (W / 2);
const sy = (range: number) => H - 24 - (range / MAX_RANGE) * (H - 40);

/** SAT level 3: top-down view of where objects are now and will be at the horizon. */
export function BirdsEye({ tracks, decision }: { tracks: TrackedObject[]; decision: Decision | null }) {
  const horizon = decision?.horizon_s ?? 2;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="birdseye" role="img"
      aria-label="Top-down view with predicted positions">
      <rect x={sx(-PATH_HALF)} y={sy(MAX_RANGE)} width={sx(PATH_HALF) - sx(-PATH_HALF)}
        height={sy(0) - sy(MAX_RANGE)} fill="var(--path)" />
      {[10, 20, 30, 40].map((r) => (
        <g key={r}>
          <line x1={0} x2={W} y1={sy(r)} y2={sy(r)} stroke="var(--grid)" />
          <text x={4} y={sy(r) - 4} className="axis">{r} m</text>
        </g>
      ))}
      {tracks.filter((o) => o.has_range && o.range_m <= MAX_RANGE + 5).map((o) => {
        const isPrimary = o.id === decision?.primary_track_id;
        const color = isPrimary ? actionVar(decision?.action) : "var(--box)";
        const future = Math.max(0, o.range_m + o.range_rate_mps * horizon);
        return (
          <g key={o.id}>
            <line x1={sx(o.lateral_m)} y1={sy(o.range_m)} x2={sx(o.lateral_m)} y2={sy(future)}
              stroke={color} strokeWidth={2} strokeDasharray="4 4" />
            <circle cx={sx(o.lateral_m)} cy={sy(future)} r={6} fill="none" stroke={color}
              strokeWidth={2} />
            <circle cx={sx(o.lateral_m)} cy={sy(o.range_m)} r={7} fill={color} />
          </g>
        );
      })}
      <polygon points={`${W / 2},${H - 30} ${W / 2 - 10},${H - 8} ${W / 2 + 10},${H - 8}`}
        fill="var(--fg)" />
    </svg>
  );
}
