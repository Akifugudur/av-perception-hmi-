"""Rule-based longitudinal decision with a probability for each action.

The rules themselves are deliberately simple ("pedestrian in path and TTC < 2 s ->
BRAKE"). What matters for the HMI is that every rule is *soft*: each condition is a
probability, so uncertain inputs (an unsure detection, a noisy distance, an object
near the edge of the lane) lower the decision confidence instead of flipping it.

Per object i:
    p_brake_i   = P(exists) * P(in path)      * P(TTC < 2 s or range < stop distance)
    p_caution_i = max(p_brake_i, P(exists) * P(near path) * P(TTC < 4 s or range < caution distance))
Across objects (independence assumption):
    P(BRAKE)   = 1 - prod(1 - p_brake_i)
    P(CAUTION) = 1 - prod(1 - p_caution_i) - P(BRAKE)
    P(CRUISE)  = 1 - P(BRAKE) - P(CAUTION)
The action is the argmax; its probability is the confidence shown to the driver.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional, Sequence

from .confidence import sigmoid

VRU_LABELS = frozenset({"person", "bicycle"})
VEHICLE_LABELS = frozenset({"car", "truck", "bus", "motorcycle"})
RELEVANT_LABELS = VRU_LABELS | VEHICLE_LABELS

CRUISE, CAUTION, BRAKE = "CRUISE", "CAUTION", "BRAKE"


@dataclass(frozen=True)
class ObjectState:
    """What the decision layer needs to know about one tracked object."""

    id: int
    label: str
    existence_prob: float
    range_m: Optional[float]  # None if no LiDAR support
    range_std_m: float = 0.0
    lateral_m: Optional[float] = None
    range_rate_mps: float = 0.0
    ttc_s: float = math.inf


@dataclass
class DecisionConfig:
    path_half_width_m: float = 1.5  # half ego width + margin
    near_path_extra_m: float = 1.5  # "near path" band for CAUTION
    lateral_sigma_m: float = 0.4
    ttc_brake_s: float = 2.0
    ttc_caution_s: float = 4.0
    ttc_sigma_s: float = 0.3
    stop_distance_m: dict = field(default_factory=lambda: {"vru": 8.0, "vehicle": 5.0})
    caution_distance_m: dict = field(default_factory=lambda: {"vru": 20.0, "vehicle": 12.0})
    projection_horizon_s: float = 2.0


@dataclass
class ObjectAssessment:
    obj: ObjectState
    p_in_path: float
    p_near_path: float
    p_brake: float
    p_caution: float


# An object is only named as the reason for a decision if it carries at least this
# much caution probability; otherwise a parked car beside the road would be "explained"
# as relevant while the vehicle cruises past it.
PRIMARY_MIN_P = 0.2


@dataclass
class Decision:
    action: str
    confidence: float
    p_cruise: float
    p_caution: float
    p_brake: float
    primary: Optional[ObjectState]
    reasons: list[str]
    ttc_s: float
    range_m: Optional[float]
    predicted_range_m: Optional[float]  # SAT level 3: where it will be at the horizon
    assessments: list[ObjectAssessment]


def _kind(label: str) -> str:
    return "vru" if label in VRU_LABELS else "vehicle"


def _p_below(value: float, threshold: float, sigma: float) -> float:
    """Soft indicator P(value < threshold)."""
    if math.isinf(value):
        return 0.0
    return sigmoid((threshold - value) / max(sigma, 1e-3))


def assess(obj: ObjectState, cfg: DecisionConfig) -> ObjectAssessment:
    if obj.label not in RELEVANT_LABELS or obj.range_m is None or obj.lateral_m is None:
        return ObjectAssessment(obj, 0.0, 0.0, 0.0, 0.0)
    kind = _kind(obj.label)
    lat = abs(obj.lateral_m)
    p_in = _p_below(lat, cfg.path_half_width_m, cfg.lateral_sigma_m)
    p_near = _p_below(lat, cfg.path_half_width_m + cfg.near_path_extra_m, cfg.lateral_sigma_m)
    range_sigma = obj.range_std_m + 0.5

    p_brake_cond = max(
        _p_below(obj.ttc_s, cfg.ttc_brake_s, cfg.ttc_sigma_s),
        _p_below(obj.range_m, cfg.stop_distance_m[kind], range_sigma),
    )
    p_caution_cond = max(
        _p_below(obj.ttc_s, cfg.ttc_caution_s, cfg.ttc_sigma_s),
        _p_below(obj.range_m, cfg.caution_distance_m[kind], range_sigma),
    )
    p_brake = obj.existence_prob * p_in * p_brake_cond
    p_caution = max(p_brake, obj.existence_prob * p_near * p_caution_cond)
    return ObjectAssessment(obj, p_in, p_near, p_brake, p_caution)


def _pretty(label: str) -> str:
    return {"person": "Pedestrian"}.get(label, label.capitalize())


def _reasons(action: str, a: Optional[ObjectAssessment], n_no_range: int, cfg: DecisionConfig):
    reasons: list[str] = []
    if a is None:
        reasons.append("No relevant object in or near the driving path")
    else:
        o = a.obj
        where = ("in path" if a.p_in_path >= 0.5
                 else "near path" if a.p_near_path >= 0.5 else "beside path")
        reasons.append(f"{_pretty(o.label)} #{o.id} {where}, {o.range_m:.1f} m ahead")
        if o.range_rate_mps < -0.1:
            reasons.append(f"Closing at {-o.range_rate_mps:.1f} m/s")
        if o.ttc_s > 10.0 and not math.isinf(o.ttc_s):
            reasons.append("Time to collision > 10 s")
        elif not math.isinf(o.ttc_s):
            limit = cfg.ttc_brake_s if action == BRAKE else cfg.ttc_caution_s
            cmp = "<" if o.ttc_s < limit else ">="
            reasons.append(f"Time to collision {o.ttc_s:.1f} s ({cmp} {limit:.0f} s limit)")
        else:
            reasons.append("Not closing in")
        reasons.append(f"Detection certainty {o.existence_prob:.0%}")
    if n_no_range:
        s = "s" if n_no_range > 1 else ""
        reasons.append(f"{n_no_range} detected object{s} without distance measurement")
    return reasons


def decide(objects: Sequence[ObjectState], cfg: Optional[DecisionConfig] = None) -> Decision:
    cfg = cfg or DecisionConfig()
    assessments = [assess(o, cfg) for o in objects]

    no_brake = no_caution = 1.0
    for a in assessments:
        no_brake *= 1.0 - a.p_brake
        no_caution *= 1.0 - a.p_caution
    p_brake = 1.0 - no_brake
    p_caution = max(0.0, (1.0 - no_caution) - p_brake)
    p_cruise = max(0.0, 1.0 - p_brake - p_caution)

    probs = {CRUISE: p_cruise, CAUTION: p_caution, BRAKE: p_brake}
    action = max(probs, key=probs.get)

    primary_a = max(assessments, key=lambda a: a.p_caution, default=None)
    if primary_a is not None and primary_a.p_caution < PRIMARY_MIN_P:
        primary_a = None
    primary = primary_a.obj if primary_a else None

    n_no_range = sum(1 for o in objects if o.label in RELEVANT_LABELS and o.range_m is None)
    predicted = None
    if primary is not None and primary.range_m is not None:
        predicted = max(0.0, primary.range_m + primary.range_rate_mps * cfg.projection_horizon_s)

    return Decision(
        action=action,
        confidence=probs[action],
        p_cruise=p_cruise,
        p_caution=p_caution,
        p_brake=p_brake,
        primary=primary,
        reasons=_reasons(action, primary_a, n_no_range, cfg),
        ttc_s=primary.ttc_s if primary else math.inf,
        range_m=primary.range_m if primary else None,
        predicted_range_m=predicted,
        assessments=assessments,
    )


# --- temporal stabilisation ----------------------------------------------------------

SEVERITY = {CRUISE: 0, CAUTION: 1, BRAKE: 2}


@dataclass
class StabilizerConfig:
    # A lower alert level is only shown once the raw decision has stayed below the
    # current one for this long. 0 disables stabilisation (raw argmax every frame).
    hold_s: float = 1.0
    time_jump_reset_s: float = 0.5


class DecisionStabilizer:
    """Asymmetric hysteresis on the action shown to the driver.

    Measured on nuScenes, the raw argmax flips between CRUISE and CAUTION several
    times per minute whenever P(caution) hovers around 50%. Symmetric smoothing would
    remove that flicker but would also delay a BRAKE, which is not acceptable. So:

    - escalation (CRUISE -> CAUTION -> BRAKE) is shown immediately, never delayed;
    - de-escalation waits until the raw decision has been lower for ``hold_s``.

    Only the label is held. The probabilities are not smoothed, so the HMI still
    shows the real uncertainty ("Caution, 38%" while the hold is active).
    """

    def __init__(self, config: Optional[StabilizerConfig] = None) -> None:
        self.cfg = config or StabilizerConfig()
        self.shown: Optional[str] = None
        self._lower_since: Optional[float] = None
        self._last_t: Optional[float] = None

    def update(self, raw_action: str, t: float) -> str:
        if self._last_t is not None and t < self._last_t - self.cfg.time_jump_reset_s:
            self.shown = None  # looping bag restarted
        self._last_t = t
        if self.shown is None or self.cfg.hold_s <= 0 or SEVERITY[raw_action] >= SEVERITY[self.shown]:
            self.shown = raw_action
            self._lower_since = None
            return self.shown
        if self._lower_since is None:
            self._lower_since = t
        if t - self._lower_since >= self.cfg.hold_s:
            self.shown = raw_action
            self._lower_since = None
        return self.shown
