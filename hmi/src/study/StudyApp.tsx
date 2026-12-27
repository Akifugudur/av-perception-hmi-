import { ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, downloadBackup, Session } from "./api";
import { loadClip, useClipLoad } from "./clipPlayer";
import { ClipTrial } from "./ClipTrial";
import { sessionSteps, Step } from "./design";
import {
  CONSENT_ITEMS, CONSENT_TEXT, CONSENT_VERSION, EXPERIENCE, GENDER, KM_PER_YEAR, NASA_TLX,
  SPACE_INSTRUCTION, STS_AD_INTRO, STS_AD_ITEMS, STS_AD_SCALE, STS_AD_VERBATIM, STUDY_VERSION, TLX_INTRO,
} from "./questionnaires";
import "./study.css";

/**
 * The participant-facing study: consent -> demographics -> instructions -> practice ->
 * 3 blocks (one SAT level, 2 clips, STS-AD after each clip, NASA-TLX after the block)
 * -> done. Open with ?study. Progress is kept in localStorage so a reload resumes at
 * the start of the current step (logged as "resume").
 */

const STATE_KEY = "av-hmi-study/state";

interface Saved {
  session: Session;
  step: number;
  seq: number;
}

function loadSaved(): Saved | null {
  try {
    return JSON.parse(localStorage.getItem(STATE_KEY) ?? "null");
  } catch {
    return null;
  }
}

const SEND_NOW = new Set(["resume", "clip_start", "takeover", "clip_end"]);

/** Desktop only: a wide enough window and a fine pointer (mouse/trackpad) with a keyboard. */
function isDesktop() {
  const fine = window.matchMedia?.("(any-pointer: fine)").matches ?? true;
  return window.innerWidth >= 1000 && window.innerHeight >= 600 && fine;
}

export default function StudyApp() {
  const saved = useMemo(loadSaved, []);
  const [session, setSession] = useState<Session | null>(saved?.session ?? null);
  const [stepIdx, setStepIdx] = useState(saved?.step ?? 0);
  const [desktop, setDesktop] = useState(isDesktop);
  const [error, setError] = useState<string | null>(null);
  const [failed, setFailed] = useState(0);
  const seq = useRef(saved?.seq ?? 0);
  const pending = useRef<Record<string, unknown>[]>([]);
  const lastKey = useRef("");

  const steps: Step[] = useMemo(() => (session ? sessionSteps(session.rotation) : [{ kind: "consent" }]), [session]);
  const step = steps[Math.min(stepIdx, steps.length - 1)];

  useEffect(() => {
    const onResize = () => setDesktop(isDesktop());
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  useEffect(() => {
    if (session) localStorage.setItem(STATE_KEY, JSON.stringify({ session, step: stepIdx, seq: seq.current }));
  }, [session, stepIdx]);

  // download the next clip while the participant reads or answers questions
  useEffect(() => {
    if (!session) return;
    const next = steps.slice(stepIdx).find((s) => s.kind === "clip" || s.kind === "practice");
    if (next && "clip" in next) loadClip(next.clip).promise.catch(() => undefined); // ClipGate shows errors
  }, [session, steps, stepIdx]);

  const log = useCallback((type: string, data: Record<string, unknown>) => {
    // React StrictMode runs effects twice in development: drop exact repeats
    const key = `${type}|${data.clip ?? ""}|${data.frame ?? ""}|${data.hidden ?? ""}`;
    if (type !== "takeover" && key === lastKey.current) return;
    lastKey.current = key;
    seq.current += 1;
    pending.current.push({ seq: seq.current, type, wall: new Date().toISOString(), ...data });
    // keep the counter: after a reload a reused seq would be dropped by the server as a retry
    const state = loadSaved();
    if (state) localStorage.setItem(STATE_KEY, JSON.stringify({ ...state, seq: seq.current }));
    // sent at once, so a playback cut off by a reload is on record (preregistration, section 7)
    if (SEND_NOW.has(type)) void flushRef.current();
  }, []);

  const flushRef = useRef<() => Promise<void>>(async () => undefined);
  const flush = useCallback(async () => {
    if (!session || pending.current.length === 0) return;
    const batch = pending.current;
    pending.current = [];
    try {
      await api.events(session, batch);
    } catch {
      pending.current = batch.concat(pending.current); // retried with the next flush
      setFailed((n) => n + 1);
    }
  }, [session]);
  flushRef.current = flush;

  useEffect(() => {
    if (saved && session) log("resume", { step: stepIdx });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const next = useCallback(() => {
    void flush();
    setStepIdx((i) => i + 1);
    window.scrollTo(0, 0);
  }, [flush]);

  const guard = async (f: () => Promise<void>) => {
    setError(null);
    try {
      await f();
    } catch (e) {
      setFailed((n) => n + 1);
      setError(`Could not reach the study server (${e instanceof Error ? e.message : e}). Please try again.`);
      throw e;
    }
  };

  if (!desktop) {
    return (
      <div className="study-page">
        <h1>Please use a desktop or laptop computer</h1>
        <p>This study needs a keyboard and a window at least 1000 × 600 pixels. It does not work on phones or tablets.
          If you are on a computer, make the browser window larger.</p>
      </div>
    );
  }

  const placeholderBanner = !STS_AD_VERBATIM && (
    <div className="study-warning">PLACEHOLDER questionnaire items (STS-AD): not for data collection.</div>
  );

  switch (step.kind) {
    case "consent":
      return (
        <ConsentPage error={error} onAgree={async (items) => {
          await guard(async () => {
            const s = await api.createSession({ version: CONSENT_VERSION, items }, STUDY_VERSION);
            setSession(s);
            setStepIdx(0);
          });
        }} />
      );
    case "demographics":
      return (
        <DemographicsPage error={error} onSubmit={async (d) => {
          await guard(() => api.demographics(session!, d));
          next();
        }} />
      );
    case "instructions":
      return (
        <div className="study-page">
          <h1>Instructions</h1>
          <p>You will watch short clips filmed from the front of an automated car. Next to the video, a display shows
            what the car detects and what it is doing: <b>Cruise</b> (driving normally), <b>Stopped</b>{" "}
            (standing still), <b>Caution</b> (ready to brake) or <b>Brake</b> (braking, or holding the brake). The amount of information on the display changes between blocks.</p>
          <p className="study-instruction">{SPACE_INSTRUCTION}</p>
          <p>Imagine you are sitting in the driver's seat. You cannot actually steer: the key press only records the
            moments when you would take over. You can press it as often as you like, or not at all.</p>
          <p>After every clip you answer a few questions about it; after every second clip a short questionnaire
            about the task. First there is one practice clip.</p>
          <button className="study-btn" onClick={next}>Start the practice clip</button>
        </div>
      );
    case "practice":
    case "clip": {
      const isPractice = step.kind === "practice";
      const sat = step.kind === "clip" ? step.sat : 3;
      const label = isPractice ? "Practice clip" : `Clip ${step.index} of 6`;
      return (
        <ClipGate key={`${step.kind}-${step.clip}`} clip={step.clip} label={label} onStart={() => log("clip_ready", { clip: step.clip })}>
          <ClipTrial clip={step.clip} sat={sat} label={label} onEnd={next}
            log={(type, data) => log(type, { ...data, practice: isPractice, block: step.kind === "clip" ? step.block : 0,
                                             cls: step.kind === "clip" ? step.cls : "practice" })} />
        </ClipGate>
      );
    }
    case "block_intro":
      return (
        <div className="study-page">
          <h1>Block {step.block} of 3</h1>
          <p>The next two clips use the same display. Watch the road and the display as if you were in the car.</p>
          <p className="study-instruction">{SPACE_INSTRUCTION}</p>
          <button className="study-btn" onClick={next}>Continue</button>
        </div>
      );
    case "sts":
      return (
        <div className="study-page">
          {placeholderBanner}
          <StsPage key={step.clip} error={error} onSubmit={async (answers) => {
            await guard(() => api.questionnaire(session!, { kind: "sts_ad", block: step.block, sat: step.sat,
                                                             clip: step.clip, answers }));
            next();
          }} />
        </div>
      );
    case "tlx":
      return (
        <TlxPage key={step.block} error={error} onSubmit={async (answers) => {
          await guard(() => api.questionnaire(session!, { kind: "nasa_tlx", block: step.block, sat: step.sat, answers }));
          next();
        }} />
      );
    case "done":
      return <DonePage session={session!} failed={failed} flush={flush} />;
  }
}

// --- pages ---------------------------------------------------------------------------

function ErrorLine({ error }: { error: string | null }) {
  return error ? <p className="study-error" role="alert">{error}</p> : null;
}

function ConsentPage({ onAgree, error }: { onAgree: (items: Record<string, boolean>) => Promise<void>; error: string | null }) {
  const [checked, setChecked] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState(false);
  const all = CONSENT_ITEMS.every((i) => checked[i.id]);
  return (
    <div className="study-page">
      <h1>Study on automated driving displays</h1>
      {CONSENT_TEXT.map((p) => <p key={p}>{p}</p>)}
      <fieldset className="study-fieldset">
        <legend>Consent</legend>
        {CONSENT_ITEMS.map((i) => (
          <label key={i.id} className="study-check">
            <input type="checkbox" checked={!!checked[i.id]}
              onChange={(e) => setChecked((c) => ({ ...c, [i.id]: e.target.checked }))} />
            {i.text}
          </label>
        ))}
      </fieldset>
      <ErrorLine error={error} />
      <button className="study-btn" disabled={!all || busy} onClick={async () => {
        setBusy(true);
        try { await onAgree(checked); } catch { /* shown */ } finally { setBusy(false); }
      }}>I agree, start the study</button>
    </div>
  );
}

function Choice({ name, label, options, value, onChange }: {
  name: string; label: string; options: string[]; value: string; onChange: (v: string) => void;
}) {
  return (
    <fieldset className="study-fieldset">
      <legend>{label}</legend>
      <div className="study-options">
        {options.map((o) => (
          <label key={o} className="study-check">
            <input type="radio" name={name} checked={value === o} onChange={() => onChange(o)} />{o}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function DemographicsPage({ onSubmit, error }: { onSubmit: (d: Record<string, unknown>) => Promise<void>; error: string | null }) {
  const [age, setAge] = useState("");
  const [licence, setLicence] = useState("");
  const [gender, setGender] = useState("");
  const [km, setKm] = useState("");
  const [adas, setAdas] = useState("");
  const [ad, setAd] = useState("");
  const [busy, setBusy] = useState(false);
  const ageN = Number(age), licN = Number(licence);
  const valid = Number.isInteger(ageN) && ageN >= 18 && ageN <= 99 && licence !== "" && Number.isInteger(licN)
    && licN >= 0 && licN <= ageN - 16 && gender && km && adas && ad;
  return (
    <div className="study-page">
      <h1>About you</h1>
      <label className="study-field">Age (years)
        <input type="number" min={18} max={99} value={age} onChange={(e) => setAge(e.target.value)} />
      </label>
      <label className="study-field">For how many years have you had a driving licence?
        <input type="number" min={0} max={80} value={licence} onChange={(e) => setLicence(e.target.value)} />
      </label>
      <Choice name="gender" label="Gender" options={GENDER} value={gender} onChange={setGender} />
      <Choice name="km" label="How far do you drive per year?" options={KM_PER_YEAR} value={km} onChange={setKm} />
      <Choice name="adas" label="How often have you used driver assistance (e.g. adaptive cruise control, lane keeping)?"
        options={EXPERIENCE} value={adas} onChange={setAdas} />
      <Choice name="ad" label="How often have you ridden in a car that drives itself (e.g. a robotaxi or a test vehicle)?"
        options={EXPERIENCE} value={ad} onChange={setAd} />
      <ErrorLine error={error} />
      <button className="study-btn" disabled={!valid || busy} onClick={async () => {
        setBusy(true);
        try {
          await onSubmit({ age: ageN, gender, licence_years: licN, km_per_year: km, adas_experience: adas,
                           automated_driving_experience: ad });
        } catch { /* shown */ } finally { setBusy(false); }
      }}>Continue</button>
    </div>
  );
}

function StsPage({ onSubmit, error }: { onSubmit: (a: Record<string, number>) => Promise<void>; error: string | null }) {
  const [a, setA] = useState<Record<string, number>>({});
  const [busy, setBusy] = useState(false);
  const pts = Array.from({ length: STS_AD_SCALE.points }, (_, i) => i + 1);
  const done = STS_AD_ITEMS.every((i) => a[i.id] !== undefined);
  return (
    <>
      <h1>About the clip you just watched</h1>
      <p>{STS_AD_INTRO}</p>
      <table className="likert">
        <thead>
          <tr><th />
            <th colSpan={pts.length}>
              <div className="likert-anchors"><span>{STS_AD_SCALE.low}</span><span>{STS_AD_SCALE.high}</span></div>
            </th>
          </tr>
          <tr><th />{pts.map((p) => <th key={p}>{p}</th>)}</tr>
        </thead>
        <tbody>
          {STS_AD_ITEMS.map((it) => (
            <tr key={it.id}>
              <td className="likert-item">{it.text}</td>
              {pts.map((p) => (
                <td key={p}>
                  <input type="radio" name={it.id} aria-label={`${it.text}: ${p}`} checked={a[it.id] === p}
                    onChange={() => setA((x) => ({ ...x, [it.id]: p }))} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <ErrorLine error={error} />
      <button className="study-btn" disabled={!done || busy} onClick={async () => {
        setBusy(true);
        try { await onSubmit(a); } catch { /* shown */ } finally { setBusy(false); }
      }}>Continue</button>
    </>
  );
}

function TlxPage({ onSubmit, error }: { onSubmit: (a: Record<string, number>) => Promise<void>; error: string | null }) {
  const [a, setA] = useState<Record<string, number>>({});
  const [busy, setBusy] = useState(false);
  const done = NASA_TLX.every((i) => a[i.id] !== undefined);
  return (
    <div className="study-page">
      <h1>About this block</h1>
      <p>{TLX_INTRO}</p>
      <p className="muted">Click on each scale. The marker appears where you click.</p>
      {NASA_TLX.map((it) => (
        <div key={it.id} className="tlx-item">
          <div className="tlx-title"><b>{it.title}</b> {it.question}</div>
          <input type="range" min={0} max={100} step={5} aria-label={it.title}
            className={a[it.id] === undefined ? "untouched" : ""}
            value={a[it.id] ?? 50}
            onChange={(e) => setA((x) => ({ ...x, [it.id]: Number(e.target.value) }))}
            onPointerUp={(e) => setA((x) => ({ ...x, [it.id]: Number((e.target as HTMLInputElement).value) }))}
            onKeyUp={(e) => setA((x) => ({ ...x, [it.id]: Number((e.target as HTMLInputElement).value) }))} />
          <div className="tlx-anchors"><span>{it.low}</span><span>{it.high}</span></div>
        </div>
      ))}
      <ErrorLine error={error} />
      <button className="study-btn" disabled={!done || busy} onClick={async () => {
        setBusy(true);
        try { await onSubmit(a); } catch { /* shown */ } finally { setBusy(false); }
      }}>Continue</button>
    </div>
  );
}

/** Shows a start button first, so every clip starts from a deliberate click (focus, audio-free). */
function ClipGate({ clip, label, onStart, children }: { clip: string; label: string; onStart: () => void; children: ReactNode }) {
  const [go, setGo] = useState(false);
  const load = useClipLoad(clip);
  if (go) return <>{children}</>;
  return (
    <div className="study-page">
      <h1>{label}</h1>
      <p className="study-instruction">{SPACE_INSTRUCTION}</p>
      <button className="study-btn" disabled={!load.ready} onClick={(e) => {
        (e.target as HTMLButtonElement).blur(); // Space must not press the button again
        onStart();
        setGo(true);
      }}>{load.ready ? "Play the clip" : `Loading the clip… ${Math.round(load.progress * 100)}%`}</button>
      {load.failed && (
        <p className="study-error" role="alert">The clip could not be loaded. Please check your internet connection.{" "}
          <button className="study-btn" onClick={load.retry}>Try again</button></p>
      )}
    </div>
  );
}

function DonePage({ session, failed, flush }: { session: Session; failed: number; flush: () => Promise<void> }) {
  const [state, setState] = useState<"saving" | "ok" | "error">("saving");
  useEffect(() => {
    (async () => {
      try {
        await flush();
        await api.complete(session);
        localStorage.removeItem(STATE_KEY);
        setState("ok");
      } catch {
        setState("error");
      }
    })();
  }, [session, flush]);
  return (
    <div className="study-page">
      <h1>Thank you!</h1>
      {state === "saving" && <p>Saving…</p>}
      {state === "ok" && <p>Your answers have been saved. You can close this tab now.</p>}
      {(state === "error" || failed > 0) && (
        <>
          <p className="study-error">Some data could not be sent to the server. Please download the backup file and send
            it to the researcher.</p>
          <button className="study-btn" onClick={downloadBackup}>Download backup</button>
        </>
      )}
      <p className="muted">Participant code: {session.pid}</p>
    </div>
  );
}
