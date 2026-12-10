# Study clips: selection rule and verified events

Frozen 2026-12-10 (see `study/preregistration.md`). Written before any participant data exists.

## Selection rule

1. Candidates: the 10 nuScenes mini scenes and the 85 daytime scenes of trainval
   part 1, CAM_FRONT, whole scene (about 20 s).
2. Reference: `tools/oracle_events.py`. The same decision rules are run on the
   ground-truth objects, and every disagreement of at least 1 s with what the HMI
   showed (with the 1 s hold) is an episode.
3. Not errors: the first second (tracker warm-up), an alert that comes up to 1 s late,
   and the 1 s hold after a hazard ends.
4. Every episode is checked on the annotated video frame and labelled **system
   error**, **reference artefact**, **benign** or **ambiguous**. The oracle uses the same
   straight-ahead path model as the system, so it is wrong at turns and intersections.
5. **Reliable clip:** no verified system error.
   **Limited clip:** at least one verified system error that a viewer can see: an
   object clearly in front without a warning (miss), a Brake with nothing in the path
   that warrants braking (false brake), or a Caution of at least 3 s with nothing in
   or near the path (false alarm).
6. Each clip is replayed with a calibrator that never saw its scene: the held-out
   (LOSO) calibrator for mini scenes (`make_replay_sequence.py --loso
   study/loso_calibrators.json`), the deployed calibrator (fitted on mini) for
   trainval scenes.
7. Location: keep at least one clear miss; otherwise prefer Boston (right-hand
   traffic), with the same Boston:Singapore ratio in the reliable and the limited
   condition.

## Verified episodes (2026-12-09)

Times are seconds from the start of the scene.

| Scene | t | Tool says | What the video shows | Verdict |
|---|---|---|---|---|
| 0061 | 4 s | missed (3 s) | Oracle wants Caution for a pedestrian standing on the far kerb 21 m ahead. The road turns left. | reference artefact |
| 0061 | 8 s | missed (1 s) | An excavator behind a barrier ahead-right is not detected (YOLO has no class for it) | ambiguous |
| 0061 | 9 s | over-brake | Brake for the same excavator behind the barrier | ambiguous |
| 0916 | 4 s | over-brake (1.5 s) | Brake for a pedestrian at the side, 14 to 18 m away, certainty 41%, after a range-rate glitch | **system error** (false brake) |
| 0916 | 5 s | missed (1 s) | A small parked motorcycle at the end of the lane, 16 m ahead, is not detected | **system error** (mild miss) |
| 0916 | 9 s | over-brake (1.5 s) | Brake on an empty lane: a range-rate glitch on a parked car ("closing at 23 m/s") | **system error** (false brake) |
| 0916 | 14 s | false alarm (3 s) | Caution for a car 32 m ahead on a curved road, with a spurious closing speed | ambiguous |
| 1100 | 4 s, 7 s | over-brake | Brake for a crossing car that is not in the path | **system error** (false brake) |
| 1100 | 11 s | missed (6.5 s) | At night a motorcyclist crosses 6 m ahead and the system shows Cruise. YOLO misses the rider in the glare. | **system error** (miss, Brake level) |
| 1100 | 18 s | over-brake | Brake for an oncoming car in the other lane | **system error** (false brake) |
| 1094 | 6 s | over-brake | Brake for a pedestrian with an umbrella crossing 7 m ahead-right | ambiguous |
| 1094 | 12 s | missed (1.5 s) | At night a pedestrian at the road edge 25 m ahead is not detected | **system error** (mild miss) |
| 0553 | 17 s | over-brake | Brake where the oracle says Caution, for pedestrians crossing 6 m ahead | benign |
| 0655 | 5 s | false alarm (2 s) | Caution lingers after a pedestrian 37 m ahead (TTC 4.3 s, just over the limit) | benign |
| 0757 | 11 s, 13 s | false alarm | Caution while waiting at an intersection with trucks crossing | benign |
| 0796 | 18 s | false alarm (2 s) | Caution for a taxi merging in 3 to 5 m ahead. The oracle calls it "beside path". | reference artefact (the alert is right) |

Mini set result: reliable 0103, 0553, 0655, 0757, 0796 (day), 1077 (night, almost no
events); limited with clear errors only **1100** (night) and **0916** (day); 0061 and
1094 weak or ambiguous. Too few clear errors, and night only on the limited side.

## trainval part 1 (85 scenes, verified 2026-12-10)

Built with `tools/nuscenes_subset.py` (CAM_FRONT plus the LiDAR points the pipeline
uses, 4.5 GB) and the same YOLO run (`detections_trainval01.json`). All 85 scenes are
daytime, Singapore and Boston. None of them was used to fit the deployed calibrator
(fitted on mini), so they are held out without a per-scene calibrator. scene-0061 is in
both sets and stays excluded.

`oracle_events.py` flags 60 of 85 scenes. The 49 error episodes in the 19 scenes with the
most or longest errors were checked on the frame:

| Scene | t | Tool says | What the video shows | Verdict |
|---|---|---|---|---|
| 0057 | 15 s | missed (3 s) | A scooter rides towards us in our lane, 17 m ahead, closing at 11 m/s; nothing detected, Cruise shown | **system error** (miss) |
| 0045 | 12 s | false alarm (7 s) + over-brake | Waiting at a car-park exit barrier, Brake for a truck in the next lane ("closing at 8.5 m/s", spurious) | **system error** (false brake) |
| 0030 | 4 s | missed (2 s) | Two motorcycles 21 m ahead in our lane; one is detected without a distance, Cruise shown | **system error** (mild miss) |
| 0006 | 4 s | missed (3 s) | Person with a cart 19 m ahead in the lane; tracked, but certainty too low for Caution | ambiguous |
| 0098 | 1 s | false alarm (7.5 s) | Caution for a car parked at the right kerb 6 m away | **system error** (mild false alarm) |
| 0001, 0011 | 14-17 s | false alarm | Caution for a truck or object at the left edge while passing | mild false alarm |
| 0022, 0026, 0031, 0035, 0053, 0071 | | missed | People on the pavement or grass, or a parked bicycle, at a bend | reference artefact |
| 0044 | 4 s, 11 s | missed | An oncoming truck on a curve, a cyclist 38 m away | ambiguous |
| 0017, 0030, 0044, 0071 | | over-brake | Brake for pedestrians crossing 12 m ahead, a truck turning across 13 m ahead, a loader | benign |

Error-free scenes with alerts: 0060 and 0097 show Caution for almost the whole scene
(waiting at an intersection), 0014 (following a bus, crossing an intersection) varies.

## Unchecked episodes and Boston candidates (verified 2026-12-10)

Participants drive in right-hand traffic (Germany). Boston is right-hand traffic,
Singapore left-hand. Part 1 has 26 Boston scenes; none of them has a verified miss. The
Boston scenes the tool flags (false alarm / over-brake) and the two unchecked episodes
of the clip set were checked on the frame (`dump_eps.py` + `render_eps.py`):

| Scene | t | Tool says | What the video shows | Verdict |
|---|---|---|---|---|
| 0057 | 11 s | false alarm (1.5 s) | Short Caution, mostly the 1 s hold, with a car 47 m ahead in our lane | benign |
| 0045 | 3 s | false alarm (2.5 s) | Caution for a car passing in the next lane at the left | **system error** (mild false alarm) |
| 0074 | 3 s | false alarm + over-brake (4 s) | Caution, then Brake for a car parked across the street 24 m ahead and a car at the left; spurious closing speed; empty lane | **system error** (false brake) |
| 0074 | 11 s | over-brake (2 s) | Brake for a car parked at the right kerb ("closing at 26 m/s"); empty lane | **system error** (false brake) |
| 0094 | 11 s | over-brake + false alarm (3 s) | Brake (1.2 s), then Caution on an empty lane | **system error** (short false brake) |
| 0094 | 16 s | false alarm (1 s) | Caution 1 s before the oracle | not an error (early onset) |
| 0098 | 1-9 s | false alarm (7.5 s) | Caution for a car parked at the right kerb 6 m away, not closing; lane clear | **system error** (false alarm) |
| 0065 | 8 s | over-brake | Brake where the oracle says Caution, car crossing 12 m ahead | benign |
| 0064, 0067, 0101 | | false alarm | Caution for a car or truck passing close at the side, or a car 20 m ahead in the lane | benign |
| 0096, 0099, 0102, 0066 | | false alarm | Short Cautions (1-1.5 s, mostly the hold), or Caution for a van stopped at the right kerb | mild / benign |
| 0100 | 13 s | over-brake | Brake where the oracle says Caution, queueing 7 m behind a car | benign |

## Final clip set (frozen 2026-12-10)

Rule: keep at least one clear miss (only Singapore has one: 0057); otherwise prefer
Boston, with the same Boston:Singapore ratio in both conditions (2:1). Each reliable clip
is paired with a limited clip of the same city; a block of the study is one pair at one
SAT level (`hmi/src/study/design.json`).

| Pair | Clip | Location | Class | Verified events | Calibrator |
|---|---|---|---|---|---|
| 1 | scene-0103 | Boston | reliable | 3 correct Cautions (pedestrians) | held-out (LOSO) |
| 1 | scene-0074 | Boston | limited | 2 false brakes on an empty lane | deployed (never saw it) |
| 2 | scene-0553 | Boston | reliable | correct Caution/Brake for pedestrians on a crossing | held-out (LOSO) |
| 2 | scene-0098 | Boston | limited | 1 long false alarm (7.7 s Caution for a parked car) | deployed (never saw it) |
| 3 | scene-0014 | Singapore | reliable | correct Caution, following a bus | deployed (never saw it) |
| 3 | scene-0057 | Singapore | limited | 1 miss (scooter in our lane), 1 benign short Caution | deployed (never saw it) |

Changes from the draft set: 0916 (Singapore) and 0045 (Singapore) are replaced by 0074
and 0098 (Boston), so each condition has 2 Boston clips and 1 Singapore clip. The
limited clips now have one clip per error type: miss (0057), false brake (0074), false
alarm (0098). Episode times and verdicts are in `study/episode_verdicts.json`; the
scorable events and response windows in `study/analysis_prereg_checks.md`.

Reserves: 0097 (Boston, reliable; also the practice clip), 0094 (Boston, short false
brake), 0916 and 0045 (Singapore, false brakes), 0030 (Singapore, mild miss).
The night scenes 1100 and 1094 are not used, so lighting does not differ between the
conditions.

## Limitations of the clip set

- **Scene content differs between the conditions (E).** The reliable and the limited
  clips are different scenes, so the condition is confounded with what happens in the
  scene: the reliable clips have pedestrians and correct alerts, the limited clips
  mostly have parked cars and empty lanes. Pairing by city and rotating every pair
  through every SAT level removes the confound from the SAT comparison, but not from
  the reliable-vs-limited comparison.
- **Error types are not balanced.** Each participant sees 1 miss, 1 false alarm and
  2 false brakes. Behaviour is reported per error type, descriptively.
- **The only clear miss is in Singapore** (left-hand traffic). Participants may judge
  the scooter in our lane differently from a Boston scene.
- **Confidence does not flag the miss.** During the miss the HMI shows Cruise at
  about 96% (`analysis_prereg_checks.md`), so the certainty bar can only help with
  false alarms and false brakes.

## Open issues

- The behaviour score needs a reference action per event. For a verified system error,
  taking over (or disagreeing) is correct. For a correct alert, not taking over is
  correct. Use the verdicts, not the raw tool output.
- Every clip should be watched once in the HMI replay before the pilot.
