import { useEffect, useState } from "react";
import { CameraView } from "./components/CameraView";
import { DecisionPanel } from "./components/DecisionPanel";
import { SatLevel } from "./types";
import { useDemoFrames, useLiveFrames } from "./useFrames";

const params = new URLSearchParams(window.location.search);
const ROSBRIDGE_URL = params.get("ws") ?? `ws://${window.location.hostname || "localhost"}:9090`;

const SAT_INFO: Record<SatLevel, string> = {
  1: "L1 · What it sees and does",
  2: "L2 · + Why",
  3: "L3 · + What happens next",
};

function readSat(): SatLevel {
  const v = Number(params.get("sat"));
  return v === 1 || v === 2 || v === 3 ? v : 3;
}

export default function App() {
  const [demo, setDemo] = useState(params.has("demo"));
  const [sat, setSat] = useState<SatLevel>(readSat);
  const [showConfidence, setShowConfidence] = useState(params.get("conf") !== "0");
  // ?frame=N&pause opens the demo frozen on frame N (screenshots, study stimuli).
  const [paused, setPaused] = useState(params.has("pause"));

  const live = useLiveFrames(ROSBRIDGE_URL, !demo);
  const demoFrame = useDemoFrames(demo, paused, Number(params.get("frame")) || 0);
  const frame = demo ? demoFrame : live.frame;

  // Keep the URL shareable: the exact HMI condition of a study trial is in the link.
  useEffect(() => {
    const p = new URLSearchParams(window.location.search);
    p.set("sat", String(sat));
    p.set("conf", showConfidence ? "1" : "0");
    if (demo) p.set("demo", "1");
    else p.delete("demo");
    window.history.replaceState(null, "", `?${p.toString()}`);
  }, [sat, showConfidence, demo]);

  const statusText = demo ? "Demo replay" : live.status === "connected" ? "Live" : live.status === "connecting" ? "Connecting…" : "Offline";

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="dot" data-status={demo ? "demo" : live.status} />
          <strong>Transparent AV HMI</strong>
          <span className="muted">{statusText}</span>
        </div>
        <div className="controls">
          <div className="segmented" role="radiogroup" aria-label="Transparency level">
            {([1, 2, 3] as SatLevel[]).map((l) => (
              <button key={l} role="radio" aria-checked={sat === l} className={sat === l ? "on" : ""}
                onClick={() => setSat(l)} title={SAT_INFO[l]}>
                SAT {l}
              </button>
            ))}
          </div>
          <label className="toggle">
            <input type="checkbox" checked={showConfidence} onChange={(e) => setShowConfidence(e.target.checked)} />
            Show confidence
          </label>
          <button className="ghost" onClick={() => setDemo((d) => !d)}>
            {demo ? "Use live data" : "Demo"}
          </button>
          {demo && (
            <button className="ghost" onClick={() => setPaused((p) => !p)}>{paused ? "Play" : "Pause"}</button>
          )}
        </div>
      </header>
      <p className="sat-caption">{SAT_INFO[sat]}</p>
      <main className="layout">
        <CameraView frame={frame} sat={sat} showConfidence={showConfidence} simulated={demo} />
        <DecisionPanel frame={frame} sat={sat} showConfidence={showConfidence} />
      </main>
      {!demo && live.status !== "connected" && (
        <p className="hint">
          No connection to rosbridge at <code>{ROSBRIDGE_URL}</code>. Start the stack with
          <code>docker compose up</code>, or press <strong>Demo</strong>.
        </p>
      )}
    </div>
  );
}
