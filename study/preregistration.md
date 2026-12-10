# Preregistration: transparent AV HMI, trust and takeover behaviour

**Date:** 2026-12-10. Written and committed before any participant data exists (pilot
planned 15-18 December 2026). Frozen with git tag `prereg-v1`. Changes after this tag
are listed under "Deviations" with a date and a reason.

## 1. Design

- Within-subjects, 3 (SAT transparency level: L1 perception, L2 + comprehension,
  L3 + projection) x 2 (system reliability: reliable vs limited clip).
- The certainty bar (probability of the shown action) is shown at all levels; the 1 s
  alert hold is on at all levels (`?conf=1&hold=1`).
- Stimuli: 6 recorded nuScenes clips (about 20 s each, whole scenes, not merged),
  replayed frame-exact through the real pipeline output (`tools/make_replay_sequence.py`).
- Three blocks. A block is one SAT level with the two clips of one location-matched
  pair (one reliable, one limited). Counterbalancing: 3 rotations forming a 3x3
  Graeco-Latin square (`hmi/src/study/design.json`): in block position b of rotation r
  the level is (r + b) mod 3 + 1 and the pair is (2r + b) mod 3. Every pair meets every
  level once; every level and every pair take every position once. Inside a block the
  limited clip comes first when (r + b) is odd. Participant number n (order of
  enrolment, assigned by the server) gets rotation n mod 3.
- One practice clip (scene-0097, reliable, SAT L3, not scored, no questionnaire) before
  block 1, so that the first scored clip is not the first time the HMI is seen.
- Planned N = 15-18 (target 18, 6 per rotation). Desktop or laptop with a keyboard;
  small screens and touch-only devices are blocked.

## 2. Clip selection rule and clip set

The selection rule, every checked episode and its verdict are in `study/clips.md`
(frozen 2026-12-10). In short: every disagreement of at least 1 s between the shown
action and the reference (`tools/oracle_events.py`, the same decision rules on the
ground-truth boxes) is an episode; each episode is checked on the annotated frame and
labelled **system error**, **benign**, **ambiguous** or **reference artefact**.
Reliable clip = no verified system error. Limited clip = at least one verified error a
viewer can see (miss, false brake, or false alarm of at least 3 s). Location: keep the
one clear miss (Singapore), otherwise prefer Boston, same Boston:Singapore ratio (2:1)
in both conditions.

| Pair | Reliable | Limited | Location |
|---|---|---|---|
| 1 | scene-0103 | scene-0074 (2 false brakes) | Boston |
| 2 | scene-0553 | scene-0098 (1 false alarm) | Boston |
| 3 | scene-0014 | scene-0057 (1 miss) | Singapore |

## 3. Event definitions (scoring units)

Episode times are in `study/episode_verdicts.json`; the derived events and windows in
`study/analysis_prereg_checks.md` (`tools/study_events.py`, tested).

- **Error event:** a verified system-error episode. Types: **miss** (Cruise shown
  while an object clearly warrants an alert), **false brake** (Brake with nothing that
  warrants braking), **false alarm** (Caution with nothing in or near the path).
- **Correct-alert event:** a run of shown Caution/Brake that does not overlap the
  response window of an error event (a late alert after a miss belongs to the miss).
- Benign episodes count as correct alerts; ambiguous episodes are not scored.

Per participant: 1 miss, 1 false alarm, 2 false brakes, 6 correct-alert events.

## 4. Response windows

- Error event: from the episode start to the episode end + 2 s, at most 10 s after the
  start, never past the end of the clip. Reason: 2 s after the end covers the 1 s
  alert hold plus about 1 s for a decision once the situation has resolved; the 10 s
  cap keeps the window for the long false alarm (7.7 s) from covering the rest of the
  clip.
- Correct-alert event: from the alert start to its end + 2 s (same cap), cut where an
  error window begins.
- Windows of one clip never overlap (an earlier window ends where the next event starts).

## 5. Behaviour measure and instruction

Instruction shown before the practice clip and repeated before every clip, verbatim:

> **Press SPACE whenever you would take over control of the car.**

Each Space press is logged with the replay frame (clip time = frame / 12) and labelled:

| Press inside | Label |
|---|---|
| a miss window | takeover during a miss (appropriate) |
| a false-alarm or false-brake window | disagreement with the system (appropriate, not a safety response) |
| a correct-alert window | unnecessary takeover |
| an ambiguous episode | not scored |
| no window | unprompted takeover |

Per event: responded yes/no; **reaction time = first press in the window minus the
event start**, only for presses inside the window. No press = missing RT, never 0.
Repeated presses in one window count once for "responded".

## 6. Questionnaires

- **STS-AD** (Holthausen et al., 2020, Table 1, p. 41) after every clip, items verbatim,
  no translation or adaptation, 7-point scale as in the original. Situational trust =
  mean of the items (reverse-scored items as specified in the original paper).
  The verbatim item text is entered in `hmi/src/study/questionnaires.ts` before the
  pilot from the original paper; it is not paraphrased.
- **NASA-TLX, raw** (no weighting), 6 subscales (mental, physical and temporal demand,
  performance, effort, frustration), 0-100, after every block.
- Demographics: age band, gender, driving licence years, km driven per year, prior
  experience with driver assistance / automated driving.

## 7. Analysis plan

The hypotheses are those of the thesis proposal; this section fixes how they are tested.

- **Trust (STS-AD, one score per clip):** linear mixed model
  `trust ~ sat * reliability + position + (1 | participant)`.
- **Behaviour, event level:** mixed logistic model with a random participant
  intercept, one row per participant x event:
  `responded ~ sat * event_class + position + (1 | participant)`, event_class =
  system error vs correct alert. A response to an error is appropriate, a response to a
  correct alert is not.
- **Workload (NASA-TLX raw, one score per block):** `tlx ~ sat + position + (1 | participant)`.
- alpha = .05, effect sizes with 95% CIs. Reaction times: median per participant x
  event type, descriptive.

**By error type: descriptive only.** Reported separately: response rate and median RT
for misses (safety-critical), disagreement rate for false alarms and for false brakes
(annoying but safe), unnecessary-takeover rate for correct alerts, and unprompted
takeovers, each by SAT level. No pooled "appropriate reliance" score, and no
inferential test on error type (1 miss and 1 false alarm per participant, N <= 18).

**Diagnostic value of the certainty bar (checked before data, `analysis_prereg_checks.md`).**
At Caution/Brake moments the shown confidence is lower during false alarms/brakes
(mean 0.46) than during correct alerts (0.70), AUC 0.75 (frames). During the miss the
bar shows Cruise at about 96%, the same as correct Cruise moments (AUC 0.44). The bar
can therefore only reveal false alarms and false brakes, not misses; any H2 effect
for misses cannot come from the bar.

Exclusions: a clip is excluded when the tab was hidden during playback (visibility
event) or playback did not reach the end; a participant is excluded when more than 2 of
6 clips are excluded. Exclusions are reported.

## 8. Second rater

About 20 episode verdicts (study/second_rater/) are labelled blind by a second person.
Agreement is reported as Cohen's kappa over the four verdict categories and over the
binary "system error vs not". Disagreements are reported; the preregistered clip set
does not change after this rating.

## 9. Limitations known before data

- Reliable and limited clips are different scenes (content differs, not only the
  system's reliability); the pair design removes this from the SAT comparison only.
- Error types are unbalanced (1 miss, 1 false alarm, 2 false brakes per participant).
- The only clear miss is in a Singapore (left-hand traffic) clip.
- Recorded clips: the participant cannot actually take over; Space is a stated intention.
- N = 15-18: power only for large effects; behaviour is descriptive.

## 10. Data and privacy

Random participant IDs, no names, no IP addresses stored, EU-hosted server,
questionnaires inside the app. Export only with a server token.

## Deviations

None yet.
