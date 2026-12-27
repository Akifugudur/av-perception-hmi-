import { useEffect, useRef, useState } from "react";
import { Decision, Frame, TrackedObject } from "../types";

/**
 * Playback of a study clip. The whole clip is downloaded before "Play" is enabled, the
 * pictures are decoded a few frames ahead, and a clock (not a timer per frame) picks
 * the frame. So the network cannot stall a stimulus, and the picture on screen, the
 * boxes and the logged frame index always belong together.
 */

interface ReplayFile {
  width: number;
  height: number;
  fps: number;
  source?: string;
  frames: { tracks: TrackedObject[]; decision: Decision; image: string; ego_speed_mps?: number }[];
}

interface LoadedClip {
  replay: ReplayFile;
  images: Blob[];
}

interface Entry {
  promise: Promise<LoadedClip>;
  progress: number; // 0..1
  ready: boolean;
}

const PARALLEL = 6;
const AHEAD = 12; // decoded pictures kept ready: 1 s, about 70 MB
const cache = new Map<string, Entry>();

const asset = (path: string) => `${import.meta.env.BASE_URL}${path}`;

async function get(url: string): Promise<Response> {
  for (let attempt = 1; ; attempt++) {
    try {
      const r = await fetch(url);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r;
    } catch (e) {
      if (attempt === 4) throw e;
      await new Promise((ok) => setTimeout(ok, 500 * attempt));
    }
  }
}

/** Download a clip (once); keeps the last two in memory. */
export function loadClip(clip: string): Entry {
  const hit = cache.get(clip);
  if (hit) return hit;
  const entry: Entry = { progress: 0, ready: false, promise: Promise.resolve(null as never) };
  entry.promise = (async () => {
    const replay: ReplayFile = await (await get(asset(`replay/${clip}.json`))).json();
    const images: Blob[] = new Array(replay.frames.length);
    let next = 0, done = 0;
    await Promise.all(Array.from({ length: PARALLEL }, async () => {
      while (next < images.length) {
        const i = next++;
        images[i] = await (await get(asset(replay.frames[i].image))).blob();
        entry.progress = ++done / images.length;
      }
    }));
    entry.ready = true;
    return { replay, images };
  })();
  entry.promise.catch(() => cache.delete(clip)); // the next attempt starts again
  cache.set(clip, entry);
  while (cache.size > 2) cache.delete(cache.keys().next().value as string);
  return entry;
}

/** Download state for the "Play" button. */
export function useClipLoad(clip: string) {
  const [state, setState] = useState({ progress: 0, ready: false, failed: false });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const entry = loadClip(clip);
    let live = true;
    const update = () => live && setState({ progress: entry.progress, ready: entry.ready, failed: false });
    update();
    const id = window.setInterval(update, 200);
    entry.promise.then(update, () => live && setState({ progress: 0, ready: false, failed: true }))
      .finally(() => window.clearInterval(id));
    return () => { live = false; window.clearInterval(id); };
  }, [clip, attempt]);
  return { ...state, retry: () => setAttempt((n) => n + 1) };
}

export interface PlaybackStats {
  frames_shown: number;
  max_gap_ms: number; // longest time one picture stayed on screen
}

/** Plays the clip once and stays on its last frame. */
export function useClipPlayer(clip: string) {
  const [frame, setFrame] = useState<Frame>({ imageUrl: null, width: 1600, height: 900, tracks: [], decision: null });
  const stats = useRef<PlaybackStats>({ frames_shown: 0, max_gap_ms: 0 });

  useEffect(() => {
    let live = true, raf = 0;
    const decoded = new Map<number, ImageBitmap | null>(); // null = being decoded
    stats.current = { frames_shown: 0, max_gap_ms: 0 };

    loadClip(clip).promise.then(async ({ replay, images }) => {
      const n = images.length, frameMs = 1000 / replay.fps;
      let shown = -1, t0 = 0, last = 0;

      const decode = async (i: number) => {
        if (i >= n || decoded.has(i)) return;
        decoded.set(i, null);
        const b = await createImageBitmap(images[i]);
        if (live && i > shown) decoded.set(i, b);
        else b.close();
      };
      const decodeFrom = (i: number) => Promise.all(Array.from({ length: AHEAD }, (_, k) => decode(i + k)));

      const tick = (now: number) => {
        if (!live) return;
        if (shown < 0) t0 = last = now;
        const due = Math.min(n - 1, Math.floor((now - t0) / frameMs + 0.05));
        // the newest decoded picture that is due; frames are skipped, never delayed
        let i = due;
        while (i > shown && !decoded.get(i)) i--;
        if (i > shown) {
          const f = replay.frames[i];
          for (const [k, b] of decoded) {
            if (k < i) { b?.close(); decoded.delete(k); }
          }
          stats.current.frames_shown += 1;
          stats.current.max_gap_ms = Math.max(stats.current.max_gap_ms, Math.round(now - last));
          last = now;
          shown = i;
          setFrame({ imageUrl: null, bitmap: decoded.get(i) ?? undefined, width: replay.width, height: replay.height,
                     tracks: f.tracks, decision: f.decision, egoSpeedMps: f.ego_speed_mps, caption: replay.source, index: i, total: n });
        }
        if (shown === n - 1) return;
        void decodeFrom(Math.max(shown + 1, due));
        raf = requestAnimationFrame(tick);
      };

      await decodeFrom(0);
      if (live) raf = requestAnimationFrame(tick);
    }).catch((e) => console.error(clip, e));

    return () => {
      live = false;
      cancelAnimationFrame(raf);
      decoded.forEach((b) => b?.close());
    };
  }, [clip]);

  return { frame, stats };
}
