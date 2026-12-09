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

## Result

| Class | Scenes |
|---|---|
| Reliable | 0103, 0553, 0655, 0757, 0796 (day), 1077 (night, almost no events) |
| Limited, clear errors | **1100** (night: 1 miss, 3 false brakes), **0916** (day: 2 false brakes, 1 mild miss) |
| Limited, weak or ambiguous | 0061 (day), 1094 (night: 1 mild miss) |

Proposed set: reliable **0103, 0553, 0796**; limited **1100, 0916** and one of 0061 or 1094.

## Open issues

- Only two scenes have clear, visible errors. A third limited clip from the mini set is
  weak. One nuScenes trainval blob (about 85 scenes) would give more choice through the
  same pipeline.
- Night appears only on the limited side, so reliability is confounded with lighting
  unless 1077 (a night scene with no errors) is used as a reliable clip.
- The behaviour score needs a reference action per event. For a verified system error,
  taking over is correct. For a correct alert, not taking over is correct. Use the
  table above, not the raw tool output.
