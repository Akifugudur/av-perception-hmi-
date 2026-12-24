import { useLayoutEffect, useRef } from "react";
import { actionVar, pct, prettyLabel } from "../format";
import { Frame, SatLevel, TrackedObject } from "../types";

interface Props {
  frame: Frame;
  sat: SatLevel;
  showConfidence: boolean;
  /** Demo replay: draw the synthetic road. Live: never fake a camera image. */
  simulated: boolean;
}

function labelFor(o: TrackedObject, sat: SatLevel, showConfidence: boolean) {
  const parts = [`${prettyLabel(o.label)} #${o.id}`];
  if (sat >= 2) parts.push(o.has_range ? `${o.range_m.toFixed(1)} m` : "? m");
  if (sat >= 3 && o.ttc_s >= 0 && o.ttc_s <= 10) parts.push(`TTC ${o.ttc_s.toFixed(1)} s`);
  if (showConfidence) parts.push(pct(o.existence_prob));
  return parts.join(" · ");
}

/**
 * Synthetic road used in demo mode (no camera image). Drawn with the same pinhole
 * model as tools/make_demo_sequence.py (fx 1266, principal point 816/491, camera
 * 1.5 m above ground), so boxes stand on the road where they should.
 */
function RoadBackdrop({ w, h }: { w: number; h: number }) {
  const fx = 1266, cx = 816, cy = 491, camH = 1.5;
  const sx = w / 1600, sy = h / 900;
  const zBottom = (fx * camH) / (900 - cy); // ground distance at the image bottom
  const u = (lat: number) => (cx + (fx * lat) / zBottom) * sx;
  const vx = cx * sx, hy = cy * sy;
  return (
    <g>
      <rect width={w} height={hy} fill="var(--sky)" />
      <rect y={hy} width={w} height={h - hy} fill="var(--ground)" />
      <polygon points={`${vx},${hy} ${u(5.25)},${h} ${u(-5.25)},${h}`} fill="var(--road)" />
      {[-1.75, 1.75].map((lat) => (
        <line key={lat} x1={vx} y1={hy} x2={u(lat)} y2={h} stroke="var(--lane)" strokeWidth={5}
          strokeDasharray="40 50" opacity={0.7} />
      ))}
    </g>
  );
}

export function CameraView({ frame, sat, showConfidence, simulated }: Props) {
  const { width: w, height: h, decision } = frame;
  const primary = decision?.primary_track_id ?? -1;
  const canvas = useRef<HTMLCanvasElement>(null);
  const { bitmap } = frame;
  // layout effect: the picture is painted in the same screen refresh as its boxes
  useLayoutEffect(() => {
    if (bitmap?.width) canvas.current?.getContext("2d", { alpha: false })?.drawImage(bitmap, 0, 0, w, h);
  }, [bitmap, w, h]);
  return (
    <div className="camera" style={{ aspectRatio: `${w} / ${h}` }}>
      {frame.imageUrl && <img src={frame.imageUrl} alt="Front camera" />}
      {bitmap && <canvas ref={canvas} width={w} height={h} role="img" aria-label="Front camera" />}
      <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img"
        aria-label={`${frame.tracks.length} tracked objects`}>
        {simulated && <RoadBackdrop w={w} h={h} />}
        {frame.tracks.map((o) => {
          const [x1, y1, x2, y2] = o.bbox;
          const isPrimary = o.id === primary;
          const color = isPrimary ? actionVar(decision?.action) : "var(--box)";
          const uncertain = showConfidence && o.existence_prob < 0.6;
          const text = labelFor(o, sat, showConfidence);
          const chipW = text.length * 11 + 20; // ~average glyph width at 22px
          const chipY = Math.max(0, y1 - 34);
          return (
            <g key={o.id} opacity={showConfidence ? 0.45 + 0.55 * o.existence_prob : 1}>
              <rect x={x1} y={y1} width={x2 - x1} height={y2 - y1} fill="none" stroke={color}
                strokeWidth={isPrimary ? 6 : 3} strokeDasharray={uncertain ? "14 10" : undefined}
                rx={6} />
              <rect x={x1} y={chipY} width={chipW} height={30} rx={6} fill={color} />
              <text x={x1 + 10} y={chipY + 21} className="chip-text">{text}</text>
            </g>
          );
        })}
      </svg>
      {simulated && <span className="demo-tag">Simulated scene</span>}
      {!simulated && frame.caption && <span className="demo-tag">{frame.caption}</span>}
      {!simulated && !frame.imageUrl && !bitmap && <span className="demo-tag">No camera image</span>}
    </div>
  );
}
