# Preregistration: transparent AV HMI, trust and takeover behaviour

**Version 4, 2026-12-27.** This version replaces version 3 (2026-12-25, tag `prereg-v3`),
version 2 (2026-12-25, tag `prereg-v2`) and version 1 (2026-12-10, tag `prereg-v1`) before
any data collection: no pilot or main-study participant has taken part. Frozen with git tag
`prereg-v4`. Changes after this tag are listed under "Deviations" with a date and a reason.

**Planned dates:** pilot (2-3 people) by 6-8 January 2027, main study 9-25 January 2027.
Neither starts before the university has answered the ethics question. Pilot data are not
part of the analysed sample.

**Changes from version 3** (only the display wording; clips, decisions, alert times, events,
windows, questionnaires and analysis are unchanged):

1. While the car stands still (recorded speed below 0.3 m/s), the display says "Stopped /
   Waiting" with a grey symbol instead of "Cruise / Keeping speed", and "Brake / Holding the
   brake" instead of "Brake / Braking for obstacle". Reason: the car stands still during the
   whole clip scene-0553 and at the start of scene-0014, scene-0074 and the practice clip,
   so the old text was wrong. This affected mainly reliable clips and could have lowered
   trust in them.
2. "Cruise" while driving now says "Driving normally" instead of "Keeping speed", because
   the car also slows down and speeds up during these moments.
3. The instruction page explains "Stopped". The Space instruction is unchanged.

**Changes from version 2 to version 3** (only the trust hypotheses, section 7):

1. H2 is now one contrast with 1 df (trust separation at L3 minus L1), two-sided, with a
   required direction. In version 2 it was the joint interaction test with 2 df.
2. "Trust separation" is defined.
3. H1: pairwise comparisons only after a significant joint test, with Holm correction.
4. Wording on multiplicity and on the interpretation of the results. The trust model is
   called primary, no longer confirmatory.

**Changes from version 1 to version 2** (design, clips, events, windows and instruction are unchanged):

1. Version 1 contradicted itself: section 7 planned a test for behaviour, section 9 called
   behaviour descriptive. Now the trust model is the primary analysis; the workload and behaviour
   models are secondary and exploratory (section 7).
2. Kenward-Roger tests for both linear mixed models instead of unspecified tests; a
   repeated-measures ANOVA as a sensitivity analysis for workload (section 7).
3. Choices that version 1 left open are now fixed: factor coding, position, estimation,
   the logistic model's method, joint tests, missing questionnaires (section 7).
4. Rule for clips played more than once after a page reload (section 7).
5. STS-AD: source of the wording and of the anchors stated separately (section 6).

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

- **STS-AD** after every clip, 7-point scale, no translation or adaptation. Item wording:
  Holthausen et al. (2020), AutomotiveUI '20 Adjunct, Table 1, p. 41
  (doi:10.1145/3409120.3410637). The paper does not print the scale anchors. The anchors
  (1 = completely disagree, 7 = completely agree) and the item order are from Holthausen's
  dissertation (Georgia Institute of Technology, 2020, Appendix J, p. 84). Two items have
  an older wording in the dissertation ("the automation" in item 2, "good enough" in
  item 3); the paper's wording is used. Situational trust = mean of the six items, with
  items 2 (performance), 4 (risk) and 5 (judgement) reverse-scored as 8 - x.
- **NASA-TLX, raw** (no weighting), 6 subscales (mental, physical and temporal demand,
  performance, effort, frustration), 0-100, after every block. Score = mean of the six
  subscales. "Performance" is not flipped: its scale runs from Perfect (0) to Failure (100).
- Demographics: age band, gender, driving licence years, km driven per year, prior
  experience with driver assistance / automated driving.

## 7. Analysis plan

The analysis is `tools/study_analysis.py` as of tag `prereg-v4`.

**Primary: trust** (STS-AD, one score per clip):
`trust ~ sat * reliability + position + (1 | participant)`

- **H1, main effect of SAT level**, non-directional: joint test of the two SAT terms (2 df).
  Only if it is significant, the pairs L2-L1, L3-L1 and L3-L2 are tested as a follow-up,
  with Holm correction. Their estimates and (unadjusted) 95% CIs are always reported.
- **H2, trust separation.** Trust separation = trust score of the reliable clip minus trust
  score of the limited clip, per participant and SAT level. H2 is tested with one contrast
  (1 df): the separation at L3 minus the separation at L1. This is the L3-L1 x
  reliability coefficient of the model. The test is two-sided at .05. H2 is supported only
  if the contrast is significant **and** positive (larger separation at L3).
- L2 is not part of H2. The separation at L2 is reported descriptively, and the joint
  interaction test (2 df) as an additional, exploratory result. If it is significant while
  the H2 contrast is not (for example because the separation is largest at L2), H2 is not
  supported.

H1 and H2 are each tested at alpha = .05 (two-sided) without correction for multiplicity.
The study is small (N = 18) and exploratory, and a correction would further reduce power.
The familywise error rate of the two tests can therefore reach about 10%, and significant
results are interpreted as indications, not as confirmation. Non-significant results are
not interpreted as absence of an effect.

Results are reported with the estimate, effect size and 95% CI first and the p value after them.

**Secondary:** estimates with 95% CIs. p values are reported, but single significant
results are not interpreted as support for a hypothesis.

- **Workload (H3)** (NASA-TLX raw, one score per block): `tlx ~ sat + position + (1 | participant)`.
  Sensitivity: repeated-measures ANOVA over SAT with Greenhouse-Geisser correction.
- **Behaviour, event level:** mixed logistic model, one row per participant x event:
  `responded ~ sat * event_class + position + (1 | participant)`, event_class =
  system error vs correct alert. A response to an error is appropriate, a response to a
  correct alert is not. If a cell has only presses or no presses (separation), the model
  is not reported, only the descriptive rates.
- Reaction times: median per participant x event type, descriptive.

**Coding and estimation:**

- SAT is a factor (L2-L1, L3-L1), not a linear trend. All predictors are centred, so each
  coefficient is an average over the other factor, not a simple effect.
- position = block position (1-3), linear, centred.
- Linear mixed models: REML; F tests, CIs and p values with the Kenward-Roger correction.
- Mixed logistic model: maximum likelihood with Gauss-Hermite quadrature (40 nodes), Wald
  tests and CIs.
- Effect sizes: b divided by the total SD (participant and residual) for the linear
  models, odds ratios for the logistic model.
- A model needs at least 6 participants.

**Check of the tests before data.** Simulated data with N = 18 and no SAT effect, share of
runs with p < .05. Linear models with Kenward-Roger, 3000 runs (Monte Carlo SE 0.4 points):
trust H1 4.7%, trust H2 contrast 4.8% (joint interaction test 4.8%), workload SAT 4.8% (5.6% when participants do
not differ at all in workload), workload ANOVA 4.2-4.4%. The version 1 script used Wald
tests, which gave 7.8% for workload (600 runs). Behaviour with Wald tests, 600 runs:
4.4% and 4.2%. The Kenward-Roger results agree with the R package pbkrtest on two
unbalanced simulated data sets. With a simulated separation that grows evenly from L1 to L3,
the H2 contrast was significant in 78% of the runs and the joint interaction test in 67%. The
size and noise of that effect are made up, so this compares the two tests; it is not a
power estimate for the study.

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

**Exclusions and replayed clips:**

- Unfinished sessions are not analysed.
- A page reload during a clip plays it again from the start. The **first complete
  playback** is the one that counts. The app records interrupted playbacks too.
- A clip is excluded when no playback reached the end, or when the tab was hidden during
  the first complete playback (visibility event). A participant is excluded when more than
  2 of 6 clips are excluded.
- A clip that was started more than once gets **no behaviour score** (events, RT and
  unprompted takeovers), because a second viewing is not comparable to a first one. Its
  trust score stays in the primary model; a sensitivity analysis repeats the trust
  model without these clips. Such a clip does not count as excluded in the 2-of-6 rule.
- NASA-TLX is kept for a block with an excluded or replayed clip.
- A questionnaire with a missing item is not scored.
- Exclusions, replayed clips and reloads are reported.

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
- N = 15-18: power only for large effects. The behaviour and workload models are
  secondary, and behaviour by error type is descriptive.
- The clips are 12 frames per second, the rate of the nuScenes camera, so the motion is
  less smooth than in normal video. This is the same in all conditions.

## 10. Data and privacy

Random participant IDs, no names, no IP addresses stored, EU-hosted server,
questionnaires inside the app. Export only with a server token.

## Deviations

None (version 4, 2026-12-27).
