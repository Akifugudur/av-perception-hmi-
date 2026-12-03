/**
 * Interaction log for the user study, on only when the URL has ?pid=<participant>.
 *
 * One JSON object per line (JSONL). Every event has ``t`` (ms since the HMI opened,
 * monotonic), ``wall`` (ISO time) and ``type``:
 *
 *   session_start  pid, session, query (the full URL query: the condition link)
 *   condition      sat, confidence, hold, source (demo file or "live"), locked
 *   playback       paused
 *   decision       the shown action changed: action, raw_action, confidence,
 *                  primary_track_id, frame (replay index) or stamp (live header)
 *   takeover       participant pressed Space ("I would take over now"): same fields
 *   visibility     hidden (tab switched away: the trial data may be invalid)
 *   stimulus_end   a ?once replay reached its last frame
 *
 * The log is written to localStorage after every event, so a reload or crash loses
 * nothing; "Export log" downloads it. tools/study_log_summary.py analyses the files.
 */
export interface StudyEvent {
  t: number;
  wall: string;
  type: string;
  [key: string]: unknown;
}

export function readParticipant(v: string | null): string | null {
  return v && /^[A-Za-z0-9_-]{1,32}$/.test(v) ? v : null;
}

export class StudyLogger {
  readonly session = new Date().toISOString().replace(/[:.]/g, "-");
  private readonly t0 = performance.now();
  private readonly events: StudyEvent[] = [];
  private readonly last = new Map<string, string>();

  constructor(readonly pid: string) {}

  get storageKey(): string {
    return `av-hmi-log/${this.pid}/${this.session}`;
  }

  get count(): number {
    return this.events.length;
  }

  log(type: string, data: Record<string, unknown> = {}): void {
    this.events.push({ t: Math.round(performance.now() - this.t0), wall: new Date().toISOString(),
                       type, ...data });
    try {
      localStorage.setItem(this.storageKey, this.jsonl());
    } catch {
      // storage full or disabled: the in-memory log can still be exported
    }
  }

  /** Log unless identical to the last event of this type (React may re-run effects). */
  logChange(type: string, data: Record<string, unknown>): void {
    const key = JSON.stringify(data);
    if (this.last.get(type) === key) return;
    this.last.set(type, key);
    this.log(type, data);
  }

  jsonl(): string {
    return this.events.map((e) => JSON.stringify(e) + "\n").join("");
  }

  download(): void {
    const url = URL.createObjectURL(new Blob([this.jsonl()], { type: "application/x-ndjson" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `${this.pid}_${this.session}.jsonl`;
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
