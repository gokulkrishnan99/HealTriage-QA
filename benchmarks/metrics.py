"""Evaluation metrics: healing rates, threshold sweep, classification P/R/F1, and ECE."""

from __future__ import annotations

from collections.abc import Sequence

from benchmarks.schemas import (
    CalibrationBin,
    CategoryClassificationMetrics,
    ClassificationMetrics,
    HealingCaseOutcome,
    ThresholdSweepPoint,
)

DEFAULT_THRESHOLDS: tuple[float, ...] = (
    0.50,
    0.55,
    0.60,
    0.65,
    0.70,
    0.75,
    0.80,
    0.85,
    0.90,
    0.95,
)


def compute_healing_metrics(outcomes: Sequence[HealingCaseOutcome]) -> dict[str, float | int]:
    """Compute heal success, false-heal, and abstention rates over outcomes."""
    total = len(outcomes)
    if total == 0:
        return {
            "total_cases": 0,
            "valid_sanity_cases": 0,
            "heal_success_rate": 0.0,
            "false_heal_rate": 0.0,
            "abstention_rate": 0.0,
            "avg_latency_ms": 0.0,
            "avg_cost_usd": 0.0,
        }

    valid_cases = sum(1 for o in outcomes if o.sanity_valid)
    heals = sum(1 for o in outcomes if o.healed)
    false_heals = sum(1 for o in outcomes if o.false_heal)
    abstentions = sum(1 for o in outcomes if o.abstained)
    avg_latency = sum(o.latency_ms for o in outcomes) / total
    avg_cost = sum(o.cost_usd for o in outcomes) / total

    return {
        "total_cases": total,
        "valid_sanity_cases": valid_cases,
        "heal_success_rate": round(heals / total, 4),
        "false_heal_rate": round(false_heals / total, 4),
        "abstention_rate": round(abstentions / total, 4),
        "avg_latency_ms": round(avg_latency, 2),
        "avg_cost_usd": round(avg_cost, 6),
    }


def compute_threshold_sweep(
    outcomes: Sequence[HealingCaseOutcome],
    thresholds: Sequence[float] = DEFAULT_THRESHOLDS,
) -> list[ThresholdSweepPoint]:
    """Sweep confidence thresholds from 0.50 to 0.95 and measure heal vs. false-heal."""
    total = len(outcomes)
    points: list[ThresholdSweepPoint] = []
    for raw_t in thresholds:
        t = round(float(raw_t), 2)
        if total == 0:
            points.append(
                ThresholdSweepPoint(
                    threshold=t,
                    total_cases=0,
                    attempted_heals=0,
                    heal_success_rate=0.0,
                    false_heal_rate=0.0,
                    abstention_rate=0.0,
                )
            )
            continue

        attempted = [o for o in outcomes if o.confidence >= t and not o.abstained]
        healed = sum(1 for o in attempted if o.healed)
        false_healed = sum(1 for o in attempted if o.false_heal)
        abstained = total - len(attempted)
        points.append(
            ThresholdSweepPoint(
                threshold=t,
                total_cases=total,
                attempted_heals=len(attempted),
                heal_success_rate=round(healed / total, 4),
                false_heal_rate=round(false_healed / total, 4),
                abstention_rate=round(abstained / total, 4),
            )
        )
    return points


def compute_classification_metrics(
    y_true: Sequence[str],
    y_pred: Sequence[str],
    labels: Sequence[str] | None = None,
) -> ClassificationMetrics:
    """Compute accuracy, per-category precision/recall/F1, macro F1, and confusion matrix."""
    if len(y_true) != len(y_pred):
        raise ValueError(f"y_true and y_pred lengths must match ({len(y_true)} != {len(y_pred)})")

    label_list = (
        list(labels)
        if labels is not None
        else sorted({str(x) for x in y_true} | {str(x) for x in y_pred})
    )
    total = len(y_true)
    if total == 0:
        return ClassificationMetrics(
            total=0,
            accuracy=0.0,
            macro_f1=0.0,
            labels=label_list,
            per_category=[],
            confusion_matrix=[[0] * len(label_list) for _ in label_list],
        )

    idx_map = {lbl: idx for idx, lbl in enumerate(label_list)}
    matrix = [[0] * len(label_list) for _ in label_list]
    correct = 0
    for truth, pred in zip(y_true, y_pred, strict=True):
        if truth == pred:
            correct += 1
        if truth in idx_map and pred in idx_map:
            matrix[idx_map[truth]][idx_map[pred]] += 1

    per_cat: list[CategoryClassificationMetrics] = []
    f1_sum = 0.0
    for lbl in label_list:
        i = idx_map[lbl]
        tp = matrix[i][i]
        fn = sum(matrix[i]) - tp
        fp = sum(matrix[r][i] for r in range(len(label_list))) - tp
        support = sum(matrix[i])

        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
        f1_sum += f1
        per_cat.append(
            CategoryClassificationMetrics(
                category=lbl,
                support=support,
                precision=round(precision, 4),
                recall=round(recall, 4),
                f1=round(f1, 4),
            )
        )

    macro_f1 = f1_sum / len(label_list) if label_list else 0.0
    return ClassificationMetrics(
        total=total,
        accuracy=round(correct / total, 4),
        macro_f1=round(macro_f1, 4),
        labels=label_list,
        per_category=per_cat,
        confusion_matrix=matrix,
    )


def compute_calibration_ece(
    confidences: Sequence[float],
    correct_flags: Sequence[bool],
    num_bins: int = 10,
) -> tuple[float, list[CalibrationBin]]:
    """Compute Expected Calibration Error (ECE) and reliability diagram bins."""
    if len(confidences) != len(correct_flags):
        raise ValueError(
            f"confidences and correct_flags must match ({len(confidences)} != {len(correct_flags)})"
        )
    if num_bins < 1:
        raise ValueError("num_bins must be >= 1")

    total = len(confidences)
    bins: list[CalibrationBin] = []
    ece = 0.0

    for b in range(num_bins):
        lower = round(b / num_bins, 4)
        upper = round((b + 1) / num_bins, 4)
        indices = [
            idx
            for idx, conf in enumerate(confidences)
            if (lower <= conf < upper) or (b == num_bins - 1 and conf == 1.0)
        ]
        if not indices:
            continue
        avg_conf = sum(confidences[i] for i in indices) / len(indices)
        emp_acc = sum(1 for i in indices if correct_flags[i]) / len(indices)
        ece += (len(indices) / total) * abs(emp_acc - avg_conf)
        bins.append(
            CalibrationBin(
                bin_lower=lower,
                bin_upper=upper,
                count=len(indices),
                avg_confidence=round(avg_conf, 4),
                empirical_accuracy=round(emp_acc, 4),
            )
        )

    return round(ece, 4), bins
