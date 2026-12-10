/**
 * Client for backend/study_api.py. Base URL: ?api=<url> or VITE_STUDY_API, default
 * same origin ("/api", proxied to the backend by Vite in dev and by nginx in the
 * study container). Every call is also kept in a local backup (localStorage), so a
 * session can be downloaded and entered by hand if the server was unreachable.
 */

const params = new URLSearchParams(window.location.search);
const BASE = (params.get("api") ?? import.meta.env.VITE_STUDY_API ?? "").replace(/\/$/, "");

export interface Session {
  pid: string;
  write_key: string;
  rotation: number;
}

const BACKUP_KEY = "av-hmi-study/backup";

function backup(entry: Record<string, unknown>) {
  try {
    const all = JSON.parse(localStorage.getItem(BACKUP_KEY) ?? "[]");
    all.push({ at: new Date().toISOString(), ...entry });
    localStorage.setItem(BACKUP_KEY, JSON.stringify(all));
  } catch {
    // storage full or disabled: the server copy is the primary one anyway
  }
}

export function downloadBackup() {
  const url = URL.createObjectURL(new Blob([localStorage.getItem(BACKUP_KEY) ?? "[]"], { type: "application/json" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = "study-backup.json";
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function call<T>(method: string, path: string, body: unknown, key?: string, tries = 3): Promise<T> {
  let last: unknown;
  for (let i = 0; i < tries; i++) {
    try {
      const r = await fetch(`${BASE}/api${path}`, {
        method,
        headers: { "Content-Type": "application/json", ...(key ? { "X-Write-Key": key } : {}) },
        body: JSON.stringify(body),
      });
      if (r.ok) return (await r.json()) as T;
      if (r.status < 500) throw new Error(`${r.status} ${await r.text()}`); // no retry on client errors
      last = new Error(`${r.status}`);
    } catch (e) {
      last = e;
      if (e instanceof Error && /^4\d\d /.test(e.message)) break;
    }
    await new Promise((res) => window.setTimeout(res, 500 * (i + 1)));
  }
  throw last;
}

export const api = {
  async createSession(consent: { version: string; items: Record<string, boolean> }, appVersion: string) {
    const s = await call<Session>("POST", "/sessions", { consent, app_version: appVersion });
    backup({ kind: "session", pid: s.pid, rotation: s.rotation, consent });
    return s;
  },
  async demographics(s: Session, d: Record<string, unknown>) {
    backup({ kind: "demographics", pid: s.pid, data: d });
    await call("PUT", `/sessions/${s.pid}/demographics`, d, s.write_key);
  },
  async questionnaire(s: Session, q: { kind: "sts_ad" | "nasa_tlx"; block: number; sat: number; clip?: string;
                                       answers: Record<string, number> }) {
    backup({ kind: "questionnaire", pid: s.pid, data: q });
    await call("POST", `/sessions/${s.pid}/questionnaires`, q, s.write_key);
  },
  async events(s: Session, events: Record<string, unknown>[]) {
    backup({ kind: "events", pid: s.pid, data: events });
    await call("POST", `/sessions/${s.pid}/events`, { events }, s.write_key);
  },
  async complete(s: Session) {
    await call("POST", `/sessions/${s.pid}/complete`, {}, s.write_key);
  },
};
