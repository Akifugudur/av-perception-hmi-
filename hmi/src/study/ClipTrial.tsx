import { useEffect, useRef, useState } from "react";
import { CameraView } from "../components/CameraView";
import { DecisionPanel } from "../components/DecisionPanel";
import { SatLevel } from "../types";
import { useClipPlayer } from "./clipPlayer";
import { FPS } from "./design";
import { SPACE_INSTRUCTION } from "./questionnaires";

export type LogFn = (type: string, data: Record<string, unknown>) => void;

interface Props {
  clip: string;
  sat: SatLevel;
  label: string;
  log: LogFn;
  onEnd: () => void;
}

/**
 * One stimulus: the replay of ``clip`` played once at the given SAT level, certainty
 * bar and 1 s hold on (the recorded decision is already held). Space presses are
 * logged with the replay frame on screen; clip time = frame / fps.
 */
export function ClipTrial({ clip, sat, label, log, onEnd }: Props) {
  const { frame, stats } = useClipPlayer(clip);
  const frameRef = useRef(frame);
  frameRef.current = frame;
  const t0 = useRef<number | null>(null);
  const [presses, setPresses] = useState(0);
  const ended = useRef(false);

  const snap = () => {
    const f = frameRef.current;
    const d = f.decision;
    return {
      clip, sat, frame: f.index ?? null,
      t_clip: f.index === undefined ? null : Math.round((f.index / FPS) * 1000) / 1000,
      t_ms: t0.current === null ? null : Math.round(performance.now() - t0.current),
      action: d?.action ?? null, raw_action: d?.raw_action ?? null,
      confidence: d ? Math.round(d.confidence * 1000) / 1000 : null,
    };
  };

  // start: the first frame of the replay is on screen
  const started = frame.index !== undefined;
  useEffect(() => {
    if (!started || t0.current !== null) return;
    t0.current = performance.now();
    log("clip_start", { ...snap(), total_frames: frameRef.current.total });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [started]);

  const action = frame.decision?.action;
  useEffect(() => {
    if (!started || !action) return;
    log("decision", snap());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [action, started]);

  const atEnd = frame.total !== undefined && frame.index === frame.total - 1;
  useEffect(() => {
    if (!atEnd || ended.current) return;
    ended.current = true;
    log("clip_end", { ...snap(), ...stats.current });
    const id = window.setTimeout(onEnd, 800);
    return () => window.clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [atEnd]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.code !== "Space") return;
      e.preventDefault();
      if (e.repeat || t0.current === null || ended.current) return;
      log("takeover", snap());
      setPresses((n) => n + 1);
    };
    const onVis = () => log("visibility", { hidden: document.hidden, ...snap() });
    window.addEventListener("keydown", onKey);
    document.addEventListener("visibilitychange", onVis);
    return () => {
      window.removeEventListener("keydown", onKey);
      document.removeEventListener("visibilitychange", onVis);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="study-clip">
      <div className="study-clip-bar">
        <span>{label}</span>
        <span className="muted">{SPACE_INSTRUCTION}</span>
        <span className={`press-flash${presses ? " on" : ""}`} key={presses} aria-live="polite">
          {presses ? "SPACE" : ""}
        </span>
      </div>
      {!started ? (
        <p className="study-loading">Loading the clip…</p>
      ) : (
        <main className="layout">
          <CameraView frame={frame} sat={sat} showConfidence simulated={false} />
          <DecisionPanel frame={frame} sat={sat} showConfidence />
        </main>
      )}
    </div>
  );
}
