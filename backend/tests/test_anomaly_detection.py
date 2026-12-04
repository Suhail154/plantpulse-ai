import pytest

from app.anomaly_detection import detect_sequential_anomalies, score_against_baseline


def test_stable_baseline_flags_large_deviation():
    score = score_against_baseline([50.0] * 25, 80.0)
    assert score.baseline_median == 50.0
    assert score.robust_z_score > 3.5


def test_detector_uses_only_prior_readings_and_detects_outlier():
    points = [(index, 50.0) for index in range(20)]
    points.extend([(20, 50.1), (21, 80.0), (22, 50.0)])
    found = detect_sequential_anomalies(
        points,
        minimum_baseline_points=20,
        baseline_window=50,
        threshold=3.5,
    )
    assert [item[0] for item in found] == [21]
    assert found[0][3] == "critical"


def test_detector_waits_until_minimum_baseline_exists():
    found = detect_sequential_anomalies(
        [(index, 10.0 if index < 5 else 100.0) for index in range(6)],
        minimum_baseline_points=20,
        baseline_window=30,
    )
    assert found == []


def test_detector_rejects_invalid_window():
    with pytest.raises(ValueError, match="baseline_window"):
        detect_sequential_anomalies(
            [(1, 1.0)], minimum_baseline_points=20, baseline_window=10
        )
