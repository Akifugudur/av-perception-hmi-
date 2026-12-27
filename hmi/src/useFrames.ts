import { useEffect, useRef, useState } from "react";
import { RosBridge, Status } from "./rosbridge";
import {
  CompressedImage,
  Decision,
  Frame,
  TrackedObjectArray,
  stampKey,
} from "./types";

const EMPTY: Frame = { imageUrl: null, width: 1600, height: 900, tracks: [], decision: null };
const BUFFER = 60;

function remember<V>(m: Map<string, V>, k: string, v: V) {
  m.set(k, v);
  if (m.size > BUFFER) m.delete(m.keys().next().value as string);
}

/**
 * Live frames from rosbridge. Image, tracks and decision arrive as separate
 * messages; they are joined on header.stamp so boxes are drawn on the exact
 * image they were computed from.
 *
 * rosbridge does not preserve ordering across topics, so a decision can arrive
 * before the tracks of the same frame (and the image before or after both). Each
 * handler therefore stores its message and tries to complete the frame; a frame is
 * shown once its tracks and decision are both in, and its image is filled in
 * whenever that arrives.
 */
export function useLiveFrames(url: string, enabled: boolean) {
  const [frame, setFrame] = useState<Frame>(EMPTY);
  const [status, setStatus] = useState<Status>("disconnected");
  const lastDecisionAt = useRef(0);

  useEffect(() => {
    if (!enabled) return;
    const images = new Map<string, string>();
    const tracks = new Map<string, TrackedObjectArray>();
    const decisions = new Map<string, Decision>();
    let shownKey: string | null = null;
    let latestImage: string | null = null;
    const ros = new RosBridge(url, setStatus);

    const tryShow = (k: string) => {
      const d = decisions.get(k);
      const t = tracks.get(k);
      if (!d || !t) return;
      shownKey = k;
      setFrame((f) => ({
        ...f,
        imageUrl: images.get(k) ?? latestImage ?? f.imageUrl,
        tracks: t.objects,
        decision: d,
      }));
    };

    ros.subscribe("/CAM_FRONT/image_rect_compressed", "sensor_msgs/msg/CompressedImage",
      (m: CompressedImage) => {
        const k = stampKey(m.header.stamp);
        const imageUrl = `data:image/jpeg;base64,${m.data}`;
        remember(images, k, imageUrl);
        latestImage = imageUrl;
        if (k === shownKey) {
          // The image of the frame on screen arrived after its tracks and decision.
          setFrame((f) => ({ ...f, imageUrl }));
        } else if (performance.now() - lastDecisionAt.current > 5000) {
          // 5 s, not less: large image messages can hold decisions back in rosbridge
          // for a second or two, and the decision panel must not blink to "waiting".
          // Pipeline not producing decisions: still show the camera.
          setFrame((f) => ({ ...f, imageUrl, tracks: [], decision: null }));
        }
      });
    ros.subscribe("/perception/tracks", "av_interfaces/msg/TrackedObjectArray",
      (m: TrackedObjectArray) => {
        const k = stampKey(m.header.stamp);
        remember(tracks, k, m);
        tryShow(k);
      });
    ros.subscribe("/decision", "av_interfaces/msg/Decision", (d: Decision) => {
      lastDecisionAt.current = performance.now();
      const k = stampKey(d.header.stamp);
      remember(decisions, k, d);
      tryShow(k);
    });
    return () => ros.close();
  }, [url, enabled]);

  return { frame, status };
}

interface DemoFile {
  width: number;
  height: number;
  fps: number;
  source?: string;
  // image: camera frame path relative to the HMI base URL (recorded replays only)
  frames: { tracks: TrackedObjectArray["objects"]; decision: Decision; image?: string; ego_speed_mps?: number }[];
}

const asset = (path: string) => `${import.meta.env.BASE_URL}${path}`;

/**
 * Replays a demo file from public/: demo.json (simulated, tools/make_demo_sequence.py)
 * or a recorded nuScenes scene (tools/make_replay_sequence.py). Both come from the
 * real core. ``file`` null = disabled.
 */
export function useDemoFrames(file: string | null, paused: boolean, startFrame = 0, once = false) {
  const enabled = file !== null;
  const [frame, setFrame] = useState<Frame>(EMPTY);
  const [demo, setDemo] = useState<DemoFile | null>(null);
  const idx = useRef(startFrame);

  useEffect(() => {
    if (file === null || demo) return;
    fetch(asset(file))
      .then((r) => r.json())
      .then(setDemo)
      .catch((e) => console.error(file, e));
  }, [file, enabled, demo]);

  useEffect(() => {
    if (!enabled || !demo) return;
    const show = () => {
      const n = demo.frames.length;
      const f = demo.frames[idx.current % n];
      const next = once && idx.current >= n - 1 ? undefined : demo.frames[(idx.current + 1) % n].image;
      if (next) new Image().src = asset(next); // preload, so playback does not blank
      setFrame({ imageUrl: f.image ? asset(f.image) : null, width: demo.width, height: demo.height,
                 tracks: f.tracks, decision: f.decision, egoSpeedMps: f.ego_speed_mps, caption: demo.source,
                 index: idx.current % n, total: n });
    };
    show(); // render immediately, also when starting paused
    if (paused) return;
    const id = window.setInterval(() => {
      // ?once: a study stimulus plays once and stays on its last frame
      if (once && idx.current >= demo.frames.length - 1) return window.clearInterval(id);
      idx.current += 1;
      show();
    }, 1000 / demo.fps);
    return () => window.clearInterval(id);
  }, [enabled, demo, paused, once]);

  return frame;
}
