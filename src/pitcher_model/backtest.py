"""Evaluate a start/sit baseline with records from strictly earlier dates."""

from collections import defaultdict, deque
from datetime import date
from itertools import groupby
from math import exp, log
from pathlib import Path
from statistics import mean
from typing import Literal, TypedDict, cast

from .target import DEFAULT_RULES
from .validation import read_validated_outcomes


MODEL_VERSION = "pitcher_opponent_baseline_v1"
PITCHER_MODEL_VERSION = "pitcher_history_baseline_v1"
SIT_THRESHOLD = 0.40
START_THRESHOLD = 0.60
PITCHER_WINDOW = 10
OPPONENT_WINDOW = 30

Tier = Literal["start", "coin_flip", "sit"]


class StartPrediction(TypedDict):
    game_pk: int
    official_date: str
    pitcher_id: int
    pitcher_name: str
    team_name: str
    opponent_name: str
    pitcher_prior_starts: int
    opponent_prior_starts: int
    league_probability: float
    pitcher_probability: float
    good_start_probability: float
    recommendation: Tier
    is_good_start: bool


def recommendation_for(probability: float) -> Tier:
    if probability >= START_THRESHOLD:
        return "start"
    if probability <= SIT_THRESHOLD:
        return "sit"
    return "coin_flip"


def _log_odds(probability: float) -> float:
    return log(probability / (1 - probability))


def _smoothed_rate(samples: deque[bool], prior: float, prior_weight: int) -> float:
    return (sum(samples) + prior_weight * prior) / (len(samples) + prior_weight)


def replay_outcomes(source: Path, evaluation_start: date) -> list[StartPrediction]:
    """Score historical slates in date order, leaving the scoring date out of its history."""
    rows = read_validated_outcomes(source)
    rows.sort(
        key=lambda row: (
            str(row["official_date"]), cast(int, row["game_pk"]), cast(int, row["pitcher_id"])
        )
    )
    start_date = evaluation_start.isoformat()
    if not (str(rows[0]["official_date"]) < start_date <= str(rows[-1]["official_date"])):
        raise ValueError("evaluation requires outcomes both before and on or after --start-date")

    pitcher_history: dict[int, deque[bool]] = defaultdict(
        lambda: deque(maxlen=PITCHER_WINDOW)
    )
    opponent_history: dict[int, deque[bool]] = defaultdict(
        lambda: deque(maxlen=OPPONENT_WINDOW)
    )
    league_good = 0
    league_starts = 0
    predictions: list[StartPrediction] = []

    for day, day_rows in groupby(rows, key=lambda row: str(row["official_date"])):
        starts = list(day_rows)
        if day >= start_date:
            league_rate = (league_good + 1) / (league_starts + 2)
            for row in starts:
                pitcher_id = cast(int, row["pitcher_id"])
                pitcher = pitcher_history[pitcher_id]
                opponent = opponent_history[cast(int, row["opponent_id"])]
                pitcher_rate = _smoothed_rate(pitcher, league_rate, PITCHER_WINDOW)
                opponent_rate = _smoothed_rate(opponent, league_rate, OPPONENT_WINDOW)
                # An opponent with league-average results leaves the pitcher estimate unchanged.
                matchup_log_odds = (
                    _log_odds(pitcher_rate) + _log_odds(opponent_rate) - _log_odds(league_rate)
                )
                matchup_rate = 1 / (1 + exp(-matchup_log_odds))
                predictions.append({
                    "game_pk": cast(int, row["game_pk"]),
                    "official_date": day,
                    "pitcher_id": pitcher_id,
                    "pitcher_name": str(row["pitcher_name"]),
                    "team_name": str(row["team_name"]),
                    "opponent_name": str(row["opponent_name"]),
                    "pitcher_prior_starts": len(pitcher),
                    "opponent_prior_starts": len(opponent),
                    "league_probability": league_rate,
                    "pitcher_probability": pitcher_rate,
                    "good_start_probability": matchup_rate,
                    "recommendation": recommendation_for(matchup_rate),
                    "is_good_start": cast(bool, row["is_good_start"]),
                })

        # Score the entire slate before adding any results from that date.
        for row in starts:
            good_start = cast(bool, row["is_good_start"])
            pitcher_history[cast(int, row["pitcher_id"])].append(good_start)
            opponent_history[cast(int, row["opponent_id"])].append(good_start)
            league_good += good_start
            league_starts += 1

    return predictions


def backtest_outcomes(source: Path, evaluation_start: date) -> dict[str, object]:
    predictions = replay_outcomes(source, evaluation_start)
    predictions.sort(key=lambda row: (row["official_date"], -row["good_start_probability"]))
    tier_results = {}
    for tier in ("start", "coin_flip", "sit"):
        picks = [row for row in predictions if row["recommendation"] == tier]
        tier_results[tier] = {
            "starts": len(picks),
            "mean_probability": (
                mean(row["good_start_probability"] for row in picks) if picks else None
            ),
            "actual_good_start_rate": mean(row["is_good_start"] for row in picks) if picks else None,
        }
    return {
        "model_version": MODEL_VERSION,
        "target_version": DEFAULT_RULES.version,
        "evaluation_start": evaluation_start.isoformat(),
        "thresholds": {"sit_max": SIT_THRESHOLD, "start_min": START_THRESHOLD},
        "metrics": {
            "starts": len(predictions),
            "brier_scores": {
                "league": mean(
                    (row["league_probability"] - row["is_good_start"]) ** 2
                    for row in predictions
                ),
                "pitcher_only": mean(
                    (row["pitcher_probability"] - row["is_good_start"]) ** 2
                    for row in predictions
                ),
                "matchup": mean(
                    (row["good_start_probability"] - row["is_good_start"]) ** 2
                    for row in predictions
                ),
            },
            "by_recommendation": tier_results,
        },
        "predictions": predictions,
    }
