"""Explainable rolling robust-statistics anomaly detection."""
from collections import deque
from dataclasses import dataclass
from statistics import median, quantiles


@dataclass(frozen=True)
class AnomalyScore:
    baseline_median: float
    baseline_scale: float
    robust_z_score: float


def score_against_baseline(values: list[float], observed: float) -> AnomalyScore:
    """Score one point against prior values using median and MAD/IQR scale."""
    if not values:
        raise ValueError("baseline must contain at least one value")
    center = median(values)
    deviations = [abs(value - center) for value in values]
    mad = median(deviations)
    # MAD is zero for stable/quantized sensors; IQR is a robust fallback.
    quartiles = quantiles(values, n=4, method="inclusive") if len(values) >= 2 else [center] * 3
    iqr_scale = (quartiles[2] - quartiles[0]) / 1.349
    scale = max(1.4826 * mad, iqr_scale, abs(center) * 1e-6, 1e-9)
    return AnomalyScore(
        baseline_median=center,
        baseline_scale=scale,
        robust_z_score=abs(observed - center) / scale,
    )


def detect_sequential_anomalies(
    points: list[tuple[object, float]],
    minimum_baseline_points: int = 20,
    baseline_window: int = 200,
    threshold: float = 3.5,
) -> list[tuple[object, float, AnomalyScore, str]]:
    """Compare each timestamp-ordered point only with earlier points."""
    if minimum_baseline_points < 2:
        raise ValueError("minimum_baseline_points must be at least 2")
    if baseline_window < minimum_baseline_points:
        raise ValueError("baseline_window must be >= minimum_baseline_points")
    if threshold <= 0:
        raise ValueError("threshold must be positive")

    history = deque(maxlen=baseline_window)
    found = []
    for reading, value in points:
        if len(history) >= minimum_baseline_points:
            score = score_against_baseline(list(history), value)
            if score.robust_z_score >= threshold:
                severity = "critical" if score.robust_z_score >= 5.0 else "warning"
                found.append((reading, value, score, severity))
        history.append(value)
    return found
