# Study clips: selection rule and verified events

Draft, to be frozen before the pilot. Written before any participant data exists.

## Selection rule

1. Candidates: the 10 nuScenes mini scenes, CAM_FRONT, whole scene (about 20 s).
2. Reference: `tools/oracle_events.py`. The same decision rules are run on the
   ground-truth objects, and every disagreement of at least 1 s with what the HMI
   showed (with the 1 s hold) is an episode.
3. Not errors: the first second (tracker warm-up), an alert that comes up to 1 s late,
   and the 1 s hold after a hazard ends.
4. Every episode is checked on the annotated video frame and labelled **system
   error**, **reference artefact** or **benign**. The oracle uses the same
   straight-ahead path model as the system, so it is wrong at turns and intersections.
5. **Reliable clip:** no verified system error.
   **Limited clip:** at least one verified system error that a viewer can see: an
   object clearly in front without a warning, or a Brake with nothing in the path.
6. Each clip is replayed with the calibrator that never saw its scene:
   `make_replay_sequence.py --loso study/loso_calibrators.json`.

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

## Proposed clip set (all daytime)

| Clip | Class | Content | Calibrator |
|---|---|---|---|
| scene-0103 | reliable | street with pedestrians, correct Caution | held-out (LOSO) |
| scene-0553 | reliable | correct Brake for pedestrians on a crossing | held-out (LOSO) |
| scene-0014 | reliable | following a bus, intersection | deployed (never saw it) |
| scene-0916 | limited | 2 false brakes, 1 mild miss | held-out (LOSO) |
| scene-0057 | limited | missed scooter in our lane | deployed (never saw it) |
| scene-0045 | limited | 7 s false brake at a barrier | deployed (never saw it) |

Reserves: 0097 (reliable), 0030 and 0098 (limited, milder). The night scenes 1100 and
1094 are not used, so lighting does not differ between the conditions.

## Open issues

- The limited clips differ in error type: one miss (0057), one false brake (0045), one
  mixed (0916). Report trust and takeover per error type as well as per condition.
- The behaviour score needs a reference action per event. For a verified system error,
  taking over is correct. For a correct alert, not taking over is correct. Use the
  verdicts above, not the raw tool output.
- Every clip should be watched once in the HMI replay before the pilot.
