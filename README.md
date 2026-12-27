# AV Perception + Transparent HMI

[![CI](https://github.com/Akifugudur/av-perception-hmi-/actions/workflows/ci.yml/badge.svg)](https://github.com/Akifugudur/av-perception-hmi-/actions/workflows/ci.yml)
![ROS 2 Jazzy](https://img.shields.io/badge/ROS%202-Jazzy-22314E)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB)

A ROS 2 pipeline that detects road users in nuScenes camera data, measures their
distance with LiDAR, tracks them and decides to **cruise, slow down or brake**. Each
decision comes with a **probability**. A React HMI then shows what the vehicle sees,
why it is acting and what it expects to happen next. It does this at the three
**Situation-Awareness-based Transparency (SAT)** levels.

This is the working prototype for my MSc thesis on transparent HMIs and trust
calibration in automated driving.

![HMI replaying nuScenes scene-0553 (Boston): stopped at a red light, caution and brake while pedestrians cross ahead, then easing off, SAT level 3](docs/hmi-replay-nuscenes.gif)

*nuScenes scene-0553, 13 s at half frame rate: waiting at a crosswalk while people
cross. Real camera, LiDAR and YOLO11n detections, run through the same tracker,
calibrated confidence, decision and 1 s alert hold as the ROS nodes. Note the
"Easing off · waiting" line when the last pedestrian has left the path.*

## What it does

| Stage | Node | Output |
|---|---|---|
| Detection | `detector_node`: YOLO11n on `CAM_FRONT` | `vision_msgs/Detection2DArray` |
| Fusion + tracking | `fusion_tracker_node` (C++/rclcpp, Python twin): LiDAR → camera projection, nearest-dense-cluster range, IoU tracker, alpha-beta range filter | `av_interfaces/TrackedObjectArray` (range, lateral offset, range rate, **TTC**, existence probability) |
| Decision | `decision_node`: soft rules → P(cruise / caution / brake) | `av_interfaces/Decision` (action, confidence, reasons, projection) |
| HMI | React, via rosbridge | SAT 1/2/3 views, toggleable uncertainty display |

```mermaid
flowchart LR
  bag[(nuScenes scene<br/>rosbag2 / MCAP)] -->|CompressedImage| det[detector_node<br/>YOLO11n]
  bag -->|PointCloud2| fus
  bag -->|CameraInfo, /tf_static| fus
  det -->|Detection2DArray| fus[fusion_tracker_node · C++<br/>range · tracking · TTC]
  fus -->|TrackedObjectArray| dec[decision_node<br/>P cruise/caution/brake]
  dec -->|Decision| rb[rosbridge :9090]
  fus --> rb
  bag -->|CompressedImage| rb
  rb -->|WebSocket JSON| hmi[React HMI :8080]
```

### Transparency levels in the HMI

| SAT level | Question it answers | Shown |
|---|---|---|
| **1: Perception** | *What does it see, what is it doing?* | Boxes and labels, the action (Cruise / Caution / Brake; "Stopped" instead of Cruise while the car stands still) |
| **2: Comprehension** | *Why?* | Distance per object, a plain-language list of reasons, probability of each action |
| **3: Projection** | *What happens next?* | Time to collision, gap after 2 s, bird's-eye view with predicted positions |

| Demo mode, SAT 3: braking for a crossing pedestrian | Demo mode, SAT 2: slowing down and explaining why |
|---|---|
| ![Demo mode, SAT 3](docs/hmi-brake.png) | ![Demo mode, SAT 2](docs/hmi-caution-sat2.png) |

The **Show confidence** switch works independently of the SAT level. It turns on
the certainty bar with a verbal anchor ("Fairly sure, 84%"), dashed boxes for
uncertain detections, and box opacity based on existence probability. The SAT level,
the confidence setting and the alert hold live in the URL (`?sat=2&conf=0&hold=1`), so every condition of a
user study has its own reproducible link.

## Quick start

**HMI only, no ROS, no dataset** (about 1 minute):

```bash
cd hmi && npm install && npm run dev
# open http://localhost:5173/?demo=1
```

Demo mode replays `hmi/public/demo.json`. That file is a closed-loop scenario that
`tools/make_demo_sequence.py` runs through the **real** tracker, confidence and
decision code. Only the sensor input is simulated, and the simulated car reacts to
the decisions.

**Full pipeline on real nuScenes data:**

1. Download **nuScenes mini** (`v1.0-mini.tgz`, about 4 GB) from
   [nuscenes.org](https://www.nuscenes.org/nuscenes#download). The download section
   only appears after you sign in with a free account, and the licence is
   non-commercial. Extract it to `data/nuscenes/`, so that
   `data/nuscenes/v1.0-mini/scene.json` exists.
2. Convert a scene to a ROS 2 bag (scene-0061 takes about 5 s and produces 234 MB):
   ```bash
   docker compose --profile tools run --rm convert            # scene-0061 by default
   SCENE=scene-0103 docker compose --profile tools run --rm convert
   # or without Docker:
   python tools/nuscenes_to_rosbag2.py --dataroot data/nuscenes --scene scene-0061 --out data/bags/scene-0061
   ```
3. Run it:
   ```bash
   docker compose up --build        # HMI: http://localhost:8080
   ```
   With an NVIDIA GPU: `DEVICE=0 RATE=1.0 docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build`

`RATE` slows the bag down so CPU inference keeps up (default `0.5`). The detector
always processes the newest frame and drops older ones, so it never falls behind.

![HMI on real nuScenes data (scene-0061, Singapore): caution for a van just ahead, SAT level 3](docs/hmi-live-nuscenes.png)

*Live pipeline on nuScenes scene-0061. YOLO11n runs on a laptop CPU at about 75–80 ms per frame.*

**Replay a recorded scene in the HMI, frame-exact** (how the GIF above is made). Live
playback drops frames on a CPU; a replay shows every camera frame with the result the
pipeline computes for it, and can be paused on any frame (`&frame=150&pause`):

```bash
docker compose --profile tools run --rm calibrate   # runs YOLO once, caches the detections
python tools/make_replay_sequence.py --dataroot data/nuscenes --summary   # actions per scene
python tools/make_replay_sequence.py --dataroot data/nuscenes --scene scene-0553
# open http://localhost:5173/?demo=replay/scene-0553.json
python tools/record_hmi_gif.py --url "http://localhost:5173/?demo=replay/scene-0553.json&sat=3"     --frames 84 237 --step 2 --fps 6 --width 800 --out docs/hmi-replay-nuscenes.gif   # Chrome + ffmpeg
```

The replay (images included) is written to `hmi/public/replay/`, which git ignores:
the nuScenes licence does not allow redistributing the dataset.

## Design decisions

- **Range comes from LiDAR, not from box size.** A 2D box has no distance, and
  "pedestrian ahead → brake" means nothing without one. I project the LiDAR points
  into the image and take the *nearest dense cluster* inside the shrunken box. The
  median of all points would include the background behind a pedestrian, and the
  minimum would let a single stray point win.
- **TTC from an alpha-beta filter on range.** It gives a smooth range rate without
  a full Kalman filter. Time to collision is `range / closing speed`, and it is only
  defined while the object is closing in.
- **Soft rules instead of hard thresholds.** Each condition (in path, TTC < 2 s,
  object exists) is a probability, so uncertain input lowers the confidence instead
  of flipping the decision. A pedestrian on the lane edge halves the brake
  probability compared with one in the lane centre (there is a unit test for this).
- **The tracker node runs in C++, checked against the Python reference.**
  `av_perception_cpp` is an rclcpp port of the fusion and tracking node: projection,
  range estimation, tracker and existence confidence, as a ROS-free library plus the
  node. The launch file runs it by default (`tracker:=py` switches back). Same topics,
  parameters and messages. The Python core stays the reference, because calibration
  and the analysis tools use it. `test_ros/test_cpp_parity.py` runs random scenarios
  through both: several objects, missed detections, car/truck label flips, ghost
  boxes, missing LiDAR support and a bag loop. Every reported field must agree. The
  largest difference is about 3e-17, and the test fails if one filter gain changes
  by 1e-7. The ROS integration test runs against both nodes.
- **Confidence has to be calibrated before it is shown.** A YOLO score is not a
  probability. `core/confidence.py` builds an existence logit and maps it through a
  Platt calibrator fitted on nuScenes ground truth (see
  [Is the shown confidence right?](#is-the-shown-confidence-right)). For a
  trust-calibration HMI, a displayed "84%" has to mean right 84% of the time.
- **Tracks coast for 2 frames.** Without this, one missed detection made a crossing
  pedestrian vanish and the HMI jumped to "Cruise 100%". The demo scenario exposed
  this bug, and there is now a regression test for it.
- **A pure-Python core with thin ROS nodes.** All logic is in
  `av_perception/core` and does not import ROS. It runs in about 0.5 s of unit
  tests on any machine. The nodes only adapt messages, and they have their own
  in-process integration tests in a ROS container.
- **No NaN or Inf in messages.** rosbridge sends JSON, and `Infinity` breaks
  `JSON.parse`, so "unknown" is encoded as `-1` or `has_range=false`.
- **The HMI matches frames by timestamp.** Boxes are drawn on the exact image they
  were computed from, not on whatever image arrived last.
- **A custom nuScenes → rosbag2 converter.** The existing converters target ROS 1 or
  write Foxglove protobuf. Mine reads the nuScenes JSON tables directly with
  `rosbags`, needs neither ROS nor nuscenes-devkit, and has tests on a synthetic
  dataset.
- **Known simplifications:** extrinsics are static, ego motion between the LiDAR
  sweep and the camera exposure (≤ 25 ms) is ignored, there is only the front
  camera, and the decision is longitudinal only.

### What real data broke

The unit tests and the simulated demo passed. The first run on real nuScenes footage
still found four problems, and each one now has a fix and a test:

| Symptom on scene-0061 | Cause | Fix |
|---|---|---|
| Two overlapping boxes on the same van in about 50% of frames | YOLO's NMS runs per class, so the same vehicle came out as both a `car` box and a `truck` box | Class-agnostic NMS in the detector (measured: 36 of 47 frames before, 0 of 126 after) |
| A vehicle switched track ID when its class flickered | The tracker only matched detections of the same class | Matching within class *groups* (vehicle / two-wheeler / person), with a majority-vote label |
| No boxes in the HMI even though tracks were published | rosbridge does not keep message order across topics, so a frame's decision could arrive before its tracks | The HMI joins image, tracks and decision on the stamp, whatever order they arrive in |
| `TF_OLD_DATA` warnings, and stale tracks after each bag loop | Stamps jump back when a looping bag restarts | Read only `/tf_static` (a small static transform tree in the core), and reset the tracker when time goes backwards |

### Is the shown confidence right?

The HMI's certainty number is the track's existence probability. To check whether
it means what it says, `tools/calibrate_existence.py` runs YOLO and the real fusion
and tracker code over all 10 nuScenes mini scenes (2,342 frames). It then labels
every reported track at the annotated key frames. A track counts as a real object
if its box matches a ground-truth box projected into the camera (IoU ≥ 0.5,
compatible class, one-to-one, so a duplicate box counts as not real). This gives
2,198 labelled tracks, 62% of them real. All numbers below come from
**leave-one-scene-out** cross-validation, so each scene is scored by a calibrator
that never saw it.

| Shown confidence | ECE ↓ | Brier ↓ | Log-loss ↓ |
|---|---|---|---|
| YOLO score as is | 0.073 | 0.198 | 0.580 |
| Existence logit, uncalibrated (what the HMI showed before) | 0.102 | 0.185 | 0.569 |
| **Platt-calibrated existence** | **0.021** | **0.177** | **0.534** |

<img src="docs/reliability.svg" alt="Reliability diagram: the uncalibrated existence probability is overconfident, the Platt-calibrated one follows the diagonal" width="420">

The hand-tuned existence logit ranks tracks better than the raw YOLO score (lower
Brier score), but it was **overconfident**. Of the tracks it called about 85% certain,
only about 73% were real. Platt scaling (`p = σ(0.76·z − 0.45)`) fixes the
calibration without changing the ranking. The fitted calibrator is in
`config/existence_platt.json`, and the pipeline loads it by default.

```bash
docker compose --profile tools run --rm calibrate   # about 5 min on a laptop CPU
```

Writing this tool also found a bug: the Platt fit (plain Newton) diverged when the
starting point was far off, and the old unit test had not covered that case. It now
uses a line search, and there is a regression test for it.

Limits: nuScenes mini is small (10 scenes, Boston and Singapore). Matching boxes in
the image plane counts a correct detection of a heavily occluded object as not
real, because its full projected box is much larger than the visible part. The
calibrator also covers whether an object exists, not whether its distance is
correct.

### Holding alerts without hiding uncertainty

On real footage the raw decision flickers. Whenever P(caution) is near 50%, the
argmax flips between Cruise and Caution from frame to frame. `tools/decision_flicker.py`
replays all 10 mini scenes (3.3 minutes) through the full stack and measures how
often that happens:

| Shown action | Switches / min | Alerts shorter than 1 s / min | Max. added delay to an escalation | Frames held above raw |
|---|---|---|---|---|
| Raw argmax | 31.1 | 14.7 | 0 s | 0% |
| Hold 0.5 s | 18.0 | 4.6 | 0 s | 8.3% |
| **Hold 1.0 s** (default) | **16.2** | **1.2** | **0 s** | 13.6% |
| Hold 2.0 s | 13.4 | 0.6 | 0 s | 22.0% |

Symmetric smoothing would also delay a Brake, so `DecisionStabilizer` is
**asymmetric**. Escalation (Cruise → Caution → Brake) is shown at once, and a lower
level only appears after the raw decision has stayed lower for `hold_s`. This cuts
alerts that blink for less than a second by 92%, and the measured delay to an
escalation stays at exactly zero. Holds longer than 1 s barely help.

Only the label is held. The probabilities are never smoothed, so while the hold is
active the HMI says so: "Brake · Easing off · now caution · Very unsure 17%". A
silent hold would put "Brake" next to "17%", which reads as a contradiction.

Whether drivers calibrate their trust better with the steady label or with the raw,
flickering one is an empirical question. It is a study condition (`?hold=0`) next
to the SAT level and the confidence display.

## The user study app

The planned study (preregistered, tag [`prereg-v3`](https://github.com/Akifugudur/av-perception-hmi-/releases/tag/prereg-v3),
[`study/preregistration.md`](study/preregistration.md)) runs in the browser: six
recorded nuScenes clips, three SAT levels within subjects, reliable vs limited clips
within subjects. `?study` opens it:

consent → demographics → instructions → practice clip → 3 blocks (one SAT level, two
clips, STS-AD after each clip, NASA-TLX raw after the block) → done.

| Part | Where |
|---|---|
| Clip set, verified errors, selection rule | [`study/clips.md`](study/clips.md), [`study/episode_verdicts.json`](study/episode_verdicts.json) |
| Counterbalancing (3 rotations, Graeco-Latin square of SAT level × clip pair × position) | [`hmi/src/study/design.json`](hmi/src/study/design.json) |
| Scorable events, response windows, shown confidence at errors | `tools/study_events.py` → [`study/analysis_prereg_checks.md`](study/analysis_prereg_checks.md) |
| Participant flow, questionnaires, logging | `hmi/src/study/` (all wording in `questionnaires.ts`) |
| Preregistered analysis: exclusions, scores, mixed models, report | `tools/study_analysis.py` |
| Backend: random participant IDs, consent, answers, Space log, token-protected export | `backend/study_api.py` (FastAPI + SQLite) |
| Second rater for the episode verdicts, Cohen's kappa | [`study/second_rater/`](study/second_rater/), `tools/rater_kappa.py` |

Every Space press is stored with the replay frame on screen, so it can be placed in
the preregistered response windows (`study_events.score_clip`). The backend stores no
IP address: uvicorn runs without an access log, nginx has `access_log off` and strips
the forwarding headers.

```bash
# development: backend on :8000, Vite proxies /api to it
STUDY_EXPORT_TOKEN=dev-token uvicorn --app-dir backend study_api:create_app --factory --port 8000 --no-access-log
cd hmi && npm run dev            # http://localhost:5173/?study

# deployment (EU server): replays must exist in hmi/public/replay/ (make_replay_sequence.py)
STUDY_EXPORT_TOKEN=... docker compose --profile study up -d study-web    # http://<host>:8090/?study
curl -H "Authorization: Bearer $STUDY_EXPORT_TOKEN" "http://<host>:8090/api/export"            # all data, JSON
curl -H "Authorization: Bearer $STUDY_EXPORT_TOKEN" "http://<host>:8090/api/export?format=csv&table=events"

python tools/study_e2e.py --url "http://localhost:5173/?study" --api http://localhost:8000 --token dev-token
# one full scripted participant in headless Chrome, then checks the export

python tools/study_analysis.py data/study/export.json --out data/study/results   # report.md + scored tables
python tools/study_analysis.py --simulate 18 --out data/study/simulated          # the same with made-up data
```

The STS-AD items are worded as in Table 1 of Holthausen et al. (2020,
[AutomotiveUI '20](https://doi.org/10.1145/3409120.3410637)); the scale anchors and reverse scoring
are from Appendix J of Holthausen's dissertation
([Georgia Tech, 2020](https://repository.gatech.edu/entities/publication/a8f22f1f-c0bb-49a1-b0f9-c7486199ef1c)).
Desktop only: small windows and touch-only devices are blocked.

## Running a single study trial by link

The HMI logs what a participant sees and does when the link has a participant id.
One link holds one complete trial condition:

```
http://localhost:5173/?demo=replay/scene-0553.json&sat=2&conf=1&hold=0&pid=P07&lock&once
```

| Parameter | Effect |
|---|---|
| `pid=P07` | Turns the interaction log on. Without it nothing is recorded. |
| `lock` | Hides the condition controls, so the participant cannot change SAT, confidence or hold |
| `once` | Plays the replay once and stops on the last frame |
| `sat`, `conf`, `hold`, `demo` | The condition: transparency level, confidence display, alert hold, stimulus |

The participant presses **Space** whenever they would take over. The log is JSONL, one
event per line, with milliseconds since the page opened:

```json
{"t":383,"type":"decision","action":"CAUTION","raw_action":"CAUTION","confidence":0.587,"primary_track_id":19,"frame":99,...}
{"t":3179,"type":"takeover","action":"BRAKE","confidence":0.959,"frame":132,...}
```

It also records the condition, pause and play, changes of the shown action, the end of
the stimulus, and when the tab loses focus. Every event is saved to `localStorage` at
once, so a reload loses nothing. **Export log** downloads the file. The log holds no
personal data beyond the pseudonymous id. `tools/study_log_summary.py` turns the logs
into one CSV row per session for R or SPSS:

```bash
python tools/study_log_summary.py logs/ --window 3 --out study.csv
```

| Column | Meaning |
|---|---|
| `escalations` | How often the shown action went up |
| `response_rate`, `median_rt_s` | Share of escalations answered within the window, and how fast |
| `unprompted_takeovers` | Takeovers outside every response window |
| `takeovers_shown_cruise` | Takeovers while the HMI showed Cruise (a sign of distrust) |
| `hidden_s` | Time the tab was in the background (a trial to check or drop) |

Because the replay is frame-exact, every participant sees the same stimulus. Each
response comes with the frame and the decision on screen at that moment. Trust
questionnaires such as Jian et al.'s trust scale are given separately; the log covers
behaviour.

## Tests

```bash
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest                                   # core, converter, study tools and backend, no ROS needed

# ROS node integration tests (inside ROS 2 Jazzy):
cd ros2_ws && colcon build && cd .. && source ros2_ws/install/setup.bash
python3 -m pytest ros2_ws/src/av_perception/test_ros       # node tests (py + cpp), C++/Python parity
cd ros2_ws && colcon test --packages-select av_perception_cpp && colcon test-result --verbose  # gtest
```

CI runs four jobs: core tests, the `colcon build` plus gtest, parity and node tests in
`ros:jazzy-ros-base`, the HMI type-check and build, and `docker compose build`.

## Repository layout

```
ros2_ws/src/av_interfaces/     TrackedObject, TrackedObjectArray, Decision messages
ros2_ws/src/av_perception_cpp/ C++ core (geometry, tracker, confidence) + rclcpp fusion_tracker_node, gtest
ros2_ws/src/av_perception/
  av_perception/core/          geometry, tracker, confidence, decision (ROS-free)
  av_perception/nodes/         detector, fusion_tracker, decision nodes
  launch/pipeline.launch.py    bag playback + nodes + rosbridge
  test/  test_ros/             unit tests / in-process ROS integration tests
tools/                         nuScenes → rosbag2 converter, existence calibration, demo/replay generators, GIF recorder, study log analysis
hmi/                           React + TypeScript HMI (Vite), minimal rosbridge client
study/                         clip set and selection rule, verified episodes, preregistration, second-rater kit
backend/                       study backend (FastAPI + SQLite): sessions, questionnaires, interaction log, export
docker/                        ROS image (Jazzy + YOLO)
```

## Status and roadmap

- [x] Detection → LiDAR range → tracking → TTC → probabilistic decision
- [x] HMI with SAT 1/2/3 and an uncertainty toggle, demo mode
- [x] Docker Compose, unit and integration tests, CI
- [x] Runs end to end on real nuScenes data (scene-0061)
- [x] Frame-exact replay of recorded scenes in the HMI, demo GIF on real footage
- [x] Fusion/tracker node in C++ (rclcpp), output identical to the Python core
- [x] Study mode: per-participant interaction log (takeover key, condition, shown decisions) and CSV analysis
- [x] Platt calibrator fitted on nuScenes annotations, ECE 0.102 → 0.021 on held-out scenes
- [ ] Re-fit on the full nuScenes trainval split and test on its val scenes
- [x] Asymmetric decision hysteresis: short alerts −92%, zero added delay to escalation
- [x] Study design preregistered (`prereg-v1`, replaced by `prereg-v3` before data collection): clip set, event definitions, response windows, analysis plan
- [x] Study app: consent, demographics, 6 clips, STS-AD, NASA-TLX, takeover log, FastAPI backend with export
- [ ] Pilot and data collection (January 2027, after the ethics answer)

## Disclaimer and licences

This is a research prototype and not a safety system. Code: MIT. The nuScenes data is
CC BY-NC-SA 4.0 and is not included. The Docker image installs
[Ultralytics YOLO](https://github.com/ultralytics/ultralytics) (AGPL-3.0), so a
redistributed image is covered by AGPL-3.0.
