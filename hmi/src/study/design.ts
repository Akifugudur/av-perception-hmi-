import { SatLevel } from "../types";
import design from "./design.json";

export type ClipClass = "reliable" | "limited";

export interface Trial {
  clip: string;
  cls: ClipClass;
}

export interface Block {
  position: number; // 1..3
  sat: SatLevel;
  pair: number;
  trials: Trial[];
}

export const FPS: number = design.fps;
export const PRACTICE_CLIP: string | null = design.practice_clip;

/**
 * Blocks of rotation r (3x3 Graeco-Latin square, see design.json). Mirrors
 * tools/study_events.py rotation_plan(), which has the tests.
 */
export function rotationPlan(r: number): Block[] {
  return [0, 1, 2].map((b) => {
    const pairIdx = (2 * r + b) % 3;
    const pair = design.pairs[pairIdx];
    const trials: Trial[] = [
      { clip: pair.reliable, cls: "reliable" },
      { clip: pair.limited, cls: "limited" },
    ];
    if ((r + b) % 2 === 1) trials.reverse();
    return { position: b + 1, sat: (((r + b) % 3) + 1) as SatLevel, pair: pairIdx, trials };
  });
}

export type Step =
  | { kind: "consent" }
  | { kind: "demographics" }
  | { kind: "instructions" }
  | { kind: "practice"; clip: string }
  | { kind: "block_intro"; block: number; sat: SatLevel }
  | { kind: "clip"; block: number; sat: SatLevel; clip: string; cls: ClipClass; index: number }
  | { kind: "sts"; block: number; sat: SatLevel; clip: string; cls: ClipClass; index: number }
  | { kind: "tlx"; block: number; sat: SatLevel }
  | { kind: "done" };

/** The whole session after consent, in order. */
export function sessionSteps(rotation: number): Step[] {
  const steps: Step[] = [{ kind: "demographics" }, { kind: "instructions" }];
  if (PRACTICE_CLIP) steps.push({ kind: "practice", clip: PRACTICE_CLIP });
  let index = 0;
  for (const b of rotationPlan(rotation)) {
    steps.push({ kind: "block_intro", block: b.position, sat: b.sat });
    for (const t of b.trials) {
      index += 1;
      steps.push({ kind: "clip", block: b.position, sat: b.sat, clip: t.clip, cls: t.cls, index });
      steps.push({ kind: "sts", block: b.position, sat: b.sat, clip: t.clip, cls: t.cls, index });
    }
    steps.push({ kind: "tlx", block: b.position, sat: b.sat });
  }
  steps.push({ kind: "done" });
  return steps;
}
