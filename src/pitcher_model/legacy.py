"""The original hand-written scorer, retained only as a synthetic demo."""

from __future__ import annotations

from pathlib import Path

import pandas as pd


def calculate_score(row: pd.Series) -> float:
    return float(
        row["pitcher_k_percent"] * 1.5
        - row["pitcher_bb_percent"] * 1.2
        + row["opp_k_percent"]
        - row["opp_wrc_plus"] * 0.2
        + row["recent_avg_ip"] * 3
        + row["recent_avg_pitches"] * 0.1
    )


def classify_start(score: float) -> str:
    if score >= 70:
        return "Start"
    if score >= 55:
        return "Stream"
    return "Avoid"


def evaluate_demo(path: Path) -> dict[str, tuple[int, float]]:
    frame = pd.read_csv(path)
    frame["score"] = frame.apply(calculate_score, axis=1)
    frame["recommendation"] = frame["score"].apply(classify_start)

    results: dict[str, tuple[int, float]] = {}
    for recommendation in ("Start", "Stream", "Avoid"):
        picks = frame[frame["recommendation"] == recommendation]
        good_rate = float((picks["result"] == "good").mean()) if len(picks) else float("nan")
        results[recommendation] = (len(picks), good_rate)
    return results


def print_demo(path: Path) -> None:
    print("Synthetic legacy demo — illustrative only")
    for recommendation, (count, rate) in evaluate_demo(path).items():
        print(f"{recommendation}: n={count}, good rate={rate:.4f}")
