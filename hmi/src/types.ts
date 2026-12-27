// Mirrors av_interfaces/msg/* as rosbridge delivers them (JSON).

export interface Stamp {
  sec: number;
  nanosec: number;
}

export interface Header {
  stamp: Stamp;
  frame_id: string;
}

export interface TrackedObject {
  id: number;
  label: string;
  score: number;
  existence_prob: number;
  bbox: number[]; // x1 y1 x2 y2
  has_range: boolean;
  range_m: number;
  range_std_m: number;
  lateral_m: number;
  range_rate_mps: number;
  ttc_s: number; // -1 = not closing
  hits: number;
}

export interface TrackedObjectArray {
  header: Header;
  objects: TrackedObject[];
}

export type Action = "CRUISE" | "CAUTION" | "BRAKE";

export interface Decision {
  header: Header;
  action: Action; // stabilised: what the HMI shows by default
  raw_action?: Action; // this frame's argmax alone (absent in old recordings)
  confidence: number;
  p_cruise: number;
  p_caution: number;
  p_brake: number;
  primary_track_id: number;
  reasons: string[];
  range_m: number;
  ttc_s: number;
  predicted_range_m: number;
  horizon_s: number;
}

export interface CompressedImage {
  header: Header;
  format: string;
  data: string; // base64 (rosbridge encodes uint8[] this way)
}

/** One coherent moment: an image and the tracks/decision computed on it. */
export interface Frame {
  imageUrl: string | null;
  bitmap?: ImageBitmap; // decoded picture (study clips), drawn instead of imageUrl
  width: number;
  height: number;
  tracks: TrackedObject[];
  decision: Decision | null;
  egoSpeedMps?: number; // the car's own speed; replays only
  caption?: string; // where a replayed frame comes from, e.g. "nuScenes scene-0553 replay"
  index?: number; // replay frame index (demo mode only)
  total?: number; // replay length in frames
}

export type SatLevel = 1 | 2 | 3;

export const stampKey = (s: Stamp) => `${s.sec}.${s.nanosec}`;
