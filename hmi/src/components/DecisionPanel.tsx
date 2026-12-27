import { actionText, actionVar, certaintyWord, isStanding, pct } from "../format";
import { Action, Frame, SatLevel } from "../types";
import { BirdsEye } from "./BirdsEye";

interface Props {
  frame: Frame;
  sat: SatLevel;
  showConfidence: boolean;
}

function ActionIcon({ action, standing }: { action: Action; standing: boolean }) {
  if (action === "BRAKE")
    return (
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7.9 2h8.2L22 7.9v8.2L16.1 22H7.9L2 16.1V7.9z" fill="currentColor" /></svg>
    );
  if (action === "CAUTION")
    return (
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2 1 21h22L12 2zm1 15h-2v2h2v-2zm0-7h-2v5h2v-5z" fill="currentColor" /></svg>
    );
  if (standing)
    return (
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 4h4v16H6zM14 4h4v16h-4z" fill="currentColor" /></svg>
    );
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 4 13h5v8h6v-8h5z" fill="currentColor" /></svg>
  );
}

function Bar({ label, p, color }: { label: string; p: number; color: string }) {
  return (
    <div className="bar">
      <span>{label}</span>
      <div className="track"><div style={{ width: pct(p), background: color }} /></div>
      <span className="num">{pct(p)}</span>
    </div>
  );
}

export function DecisionPanel({ frame, sat, showConfidence }: Props) {
  const d = frame.decision;
  if (!d) {
    return (
      <aside className="panel">
        <section className="card waiting">Waiting for decisions…</section>
      </aside>
    );
  }
  const standing = isStanding(frame.egoSpeedMps);
  const text = actionText(d.action, standing);
  const color = standing && d.action === "CRUISE" ? "var(--muted)" : actionVar(d.action);
  // The alert level is being held although this frame alone says less (hysteresis).
  // Say so, otherwise "Brake" next to "Very unsure 5%" reads as a contradiction.
  const held = d.raw_action !== undefined && d.raw_action !== d.action;
  const eased = actionText(d.raw_action ?? d.action, standing);
  // "now stopped" would say that the car has only just stopped
  const easedTo = standing && d.raw_action === "CRUISE" ? eased.sub.toLowerCase() : `now ${eased.title.toLowerCase()}`;

  return (
    <aside className="panel">
      {/* SAT L1: what the vehicle is doing */}
      <section className="card action" style={{ borderColor: color }} aria-live="polite">
        <div className="action-head" style={{ color }}>
          <ActionIcon action={d.action} standing={standing} />
          <div>
            <div className="action-title">{text.title}</div>
            <div className="action-sub">
              {held ? `Easing off · ${easedTo}` : text.sub}
            </div>
          </div>
        </div>
        {showConfidence && (
          <div className="certainty">
            <div className="certainty-row">
              <span>{certaintyWord(d.confidence)}</span>
              <span className="num">{pct(d.confidence)}</span>
            </div>
            <div className="track big"><div style={{ width: pct(d.confidence), background: color }} /></div>
          </div>
        )}
      </section>

      {/* SAT L2: why */}
      {sat >= 2 && (
        <section className="card">
          <h2>Why</h2>
          <ul className="reasons">
            {d.reasons.map((r) => <li key={r}>{r}</li>)}
          </ul>
          {showConfidence && (
            <div className="bars">
              <Bar label={actionText("CRUISE", standing).title} p={d.p_cruise} color={standing ? "var(--muted)" : "var(--cruise)"} />
              <Bar label="Caution" p={d.p_caution} color="var(--caution)" />
              <Bar label="Brake" p={d.p_brake} color="var(--brake)" />
            </div>
          )}
        </section>
      )}

      {/* SAT L3: what happens next */}
      {sat >= 3 && (
        <section className="card">
          <h2>Next {d.horizon_s.toFixed(0)} s</h2>
          <div className="projection">
            <div>
              <div className="kpi">
                {d.ttc_s < 0 ? "—" : d.ttc_s > 10 ? "> 10 s" : `${d.ttc_s.toFixed(1)} s`}
              </div>
              <div className="kpi-label">time to collision</div>
              <div className="kpi">{d.predicted_range_m >= 0 ? `${d.predicted_range_m.toFixed(1)} m` : "—"}</div>
              <div className="kpi-label">gap in {d.horizon_s.toFixed(0)} s if nothing changes</div>
            </div>
            <BirdsEye tracks={frame.tracks} decision={d} />
          </div>
        </section>
      )}
    </aside>
  );
}
