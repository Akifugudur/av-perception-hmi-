/**
 * All participant-facing text of the study app in one place.
 *
 * STS-AD: the items must be the verbatim wording of Holthausen, Wintersberger, Walker
 * & Riener (2020), "Situational Trust Scale for Automated Driving (STS-AD):
 * Development and Initial Validation", AutomotiveUI '20, Table 1, p. 41
 * (doi:10.1145/3409120.3410637): no translation, no adaptation. The original paper
 * was not available when this file was written (not open access), so the items
 * below are PLACEHOLDERS. BLOCKING TODO before the pilot: replace every `text`, the
 * scale anchors and `reverse` from the paper, then set STS_AD_VERBATIM = true.
 */

export const STUDY_VERSION = "study-v1";

/** Shown before the practice clip and before every clip, verbatim (preregistration §5). */
export const SPACE_INSTRUCTION = "Press SPACE whenever you would take over control of the car.";

// --- STS-AD (placeholders, see above) ------------------------------------------------

export interface LikertItem {
  id: string;
  text: string;
  reverse: boolean;
}

export const STS_AD_VERBATIM = false;

export const STS_AD_ITEMS: LikertItem[] = [1, 2, 3, 4, 5, 6].map((i) => ({
  id: `sts${i}`,
  text: `[PLACEHOLDER: STS-AD item ${i}, verbatim from Holthausen et al. 2020, Table 1]`,
  reverse: false, // TODO: from the paper
}));

export const STS_AD_SCALE = {
  points: 7,
  // TODO: verbatim anchors from the paper
  low: "[PLACEHOLDER: anchor for 1]",
  high: "[PLACEHOLDER: anchor for 7]",
};

export const STS_AD_INTRO = "Please rate the situation you have just seen.";

// --- NASA-TLX, raw (Hart & Staveland, 1988), 6 subscales, 0-100 in steps of 5 --------------

export interface TlxItem {
  id: string;
  title: string;
  question: string;
  low: string;
  high: string;
}

export const NASA_TLX: TlxItem[] = [
  { id: "mental", title: "Mental Demand", question: "How mentally demanding was the task?", low: "Very Low", high: "Very High" },
  { id: "physical", title: "Physical Demand", question: "How physically demanding was the task?", low: "Very Low", high: "Very High" },
  { id: "temporal", title: "Temporal Demand", question: "How hurried or rushed was the pace of the task?", low: "Very Low", high: "Very High" },
  { id: "performance", title: "Performance", question: "How successful were you in accomplishing what you were asked to do?", low: "Perfect", high: "Failure" },
  { id: "effort", title: "Effort", question: "How hard did you have to work to accomplish your level of performance?", low: "Very Low", high: "Very High" },
  { id: "frustration", title: "Frustration", question: "How insecure, discouraged, irritated, stressed, and annoyed were you?", low: "Very Low", high: "Very High" },
];

export const TLX_INTRO = "Think about the last two clips you watched (this block) and rate the task of watching the car and deciding whether to take over.";

// --- consent (TODO: researcher, institution, contact and ethics details) ----------------

export const CONSENT_VERSION = "consent-v1";

export const CONSENT_TEXT: string[] = [
  "In this study you watch six short video clips (about 20 seconds each) recorded by an automated car. A display shows what the car detects and what it decides to do. After each clip you answer a few questions about it, and after every two clips a short questionnaire about the task. The study takes about 20-25 minutes.",
  "We record your answers, your age, gender and driving experience, and when you press the SPACE key during the clips. We do not record your name, e-mail address, IP address or anything else that identifies you. Your data are stored under a random participant code on a server in the EU and are used only for this research (an MSc thesis) and publications from it.",
  "Participation is voluntary. You can stop at any time by closing the browser tab, without giving a reason; data from an unfinished session are not analysed. Because the data are anonymous, they cannot be deleted after you have finished, since we cannot tell which data are yours.",
  "[TODO: name of the researcher, university, supervisor, contact e-mail]",
];

export const CONSENT_ITEMS: { id: string; text: string }[] = [
  { id: "read", text: "I have read and understood the information above." },
  { id: "adult", text: "I am at least 18 years old and hold a driving licence." },
  { id: "voluntary", text: "I take part voluntarily and know that I can stop at any time." },
  { id: "data", text: "I agree that my anonymous data are stored and used as described." },
];

// --- demographics ------------------------------------------------------------------------

export const GENDER = ["female", "male", "diverse", "prefer not to say"];
export const KM_PER_YEAR = ["less than 5,000 km", "5,000-15,000 km", "more than 15,000 km"];
export const EXPERIENCE = ["never", "a few times", "regularly"];
