import { useEffect, useState } from "react";
import { CameraView } from "./components/CameraView";
import { DecisionPanel } from "./components/DecisionPanel";
import { Decision, Frame, SatLevel } from "./types";
import { useDemoFrames, useLiveFrames } from "./useFrames";

const params = new URLSearchParams(window.location.search);
const ROSBRIDGE_URL = params.get("ws") ?? `ws://${window.location.hostname || "localhost"}:9090`;

const SAT_INFO: Record<SatLevel, string> = {
  1: "L1 · What it sees and does",
  2: "L2 · + Why",
  3: "L3 · + What happens next",
};

const P_OF = { CRUISE: "p_cruise", CAUTION: "p_caution", BRAKE: "p_brake" } as const;

/** Show the raw per-frame argmax instead of the held action (study condition ?hold=0). */
function rawDecision(d: Decision): Decision {
  const action = d.raw_action ?? d.action;
  return { ...d, action, confidence: d[P_OF[action]] };
}

/**
 * ?demo or ?demo=1 replays the simulated demo.json; ?demo=replay/scene-0553.json a
 * recorded nuScenes scene (tools/make_replay_sequence.py). Only plain relative paths
 * to .json files under public/ are accepted.
 */
function readDemoFile(): string {
  const v = params.get("demo");
  return v && /^[\w-]+(\/[\w-]+)*\.json$/.test(v) ? v : "demo.json";
}
const DEMO_FILE = readDemoFile();

function readSat(): SatLevel {
  const v = Number(params.get("sat"));
  return v === 1 || v === 2 || v === 3 ? v : 3;
}

export default function App() {
  const [demo, setDemo] = useState(params.has("demo"));
  const [sat, setSat] = useState<SatLevel>(readSat);
  const [showConfidence, setShowConfidence] = useState(params.get("conf") !== "0");
  // Hold alerts: a lower alert level appears only after the raw decision stayed lower
  // for 1 s (escalation is never delayed). Off = raw argmax, flickers near 50%.
  const [hold, setHold] = useState(params.get("hold") !== "0");
  // ?frame=N&pause opens the demo frozen on frame N (screenshots, study stimuli).
  const [paused, setPaused] = useState(params.has("pause"));

  const live = useLiveFrames(ROSBRIDGE_URL, !demo);
  const demoFrame = useDemoFrames(demo ? DEMO_FILE : null, paused, Number(params.get("frame")) || 0);
  const source: Frame = demo ? demoFrame : live.frame;
  const frame = hold || !source.decision ? source : { ...source, decision: rawDecision(source.decision) };

  // Keep the URL shareable: the exact HMI condition of a study trial is in the link.
  useEffect(() => {
    const p = new URLSearchParams(window.location.search);
    p.set("sat", String(sat));
    p.set("conf", showConfidence ? "1" : "0");
    p.set("hold", hold ? "1" : "0");
    if (demo) p.set("demo", DEMO_FILE === "demo.json" ? "1" : DEMO_FILE);
    else p.delete("demo");
    window.history.replaceState(null, "", `?${p.toString()}`);
  }, [sat, showConfidence, hold, demo]);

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
          <label className="toggle" title="Escalation is immediate; a lower alert level waits 1 s">
            <input type="checkbox" checked={hold} onChange={(e) => setHold(e.target.checked)} />
            Hold alerts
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
        <CameraView frame={frame} sat={sat} showConfidence={showConfidence} simulated={demo && !frame.imageUrl} />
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
