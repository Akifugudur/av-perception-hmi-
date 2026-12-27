import { Action } from "./types";

export const LABELS: Record<string, string> = {
  person: "Pedestrian",
  bicycle: "Bicycle", // YOLO's class is the bike, ridden or parked
  car: "Car",
  truck: "Truck",
  bus: "Bus",
  motorcycle: "Motorcycle",
};

export const prettyLabel = (l: string) => LABELS[l] ?? l;

export const ACTION_TEXT: Record<Action, { title: string; sub: string }> = {
  CRUISE: { title: "Cruise", sub: "Driving normally" },
  CAUTION: { title: "Caution", sub: "Ready to brake" },
  BRAKE: { title: "Brake", sub: "Braking for obstacle" },
};

/** The same actions while the car stands still, where "driving" or "braking" would be wrong. */
const STANDING_TEXT: typeof ACTION_TEXT = {
  CRUISE: { title: "Stopped", sub: "Waiting" },
  CAUTION: ACTION_TEXT.CAUTION,
  BRAKE: { title: "Brake", sub: "Holding the brake" },
};

const STANDSTILL_MPS = 0.3;

/** Unknown speed (live mode, old recordings) counts as moving. */
export const isStanding = (speedMps: number | undefined) => speedMps !== undefined && speedMps < STANDSTILL_MPS;

export const actionText = (a: Action, standing: boolean) => (standing ? STANDING_TEXT : ACTION_TEXT)[a];

export const actionVar = (a: Action | undefined) =>
  a === "BRAKE" ? "var(--brake)" : a === "CAUTION" ? "var(--caution)" : "var(--cruise)";

/** Verbal anchor for a probability, so the number is not read in isolation. */
export function certaintyWord(p: number) {
  if (p >= 0.85) return "Very sure";
  if (p >= 0.65) return "Fairly sure";
  if (p >= 0.45) return "Unsure";
  return "Very unsure";
}

export const pct = (p: number) => `${Math.round(p * 100)}%`;
