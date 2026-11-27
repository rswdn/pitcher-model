"""Read-only HTTP API for pitcher outcomes and historical recommendations."""

import logging
import sqlite3
from datetime import date as Date
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, BeforeValidator

from .backtest import PITCHER_MODEL_VERSION, SIT_THRESHOLD, START_THRESHOLD, Tier
from .store import outcomes_for_date, predictions_for_date
from .target import DEFAULT_RULES


logger = logging.getLogger(__name__)


class Outcome(BaseModel):
    game_pk: int
    official_date: Date
    pitcher_id: int
    pitcher_name: str
    team_id: int
    team_name: str
    opponent_id: int
    opponent_name: str
    is_home: bool
    outs_recorded: int
    hits_allowed: int
    earned_runs: int
    walks: int
    strikeouts: int
    pitches_thrown: int
    innings_pitched: str
    era: float | None
    whip: float | None
    workload_met: bool
    era_benchmark_met: bool
    whip_benchmark_met: bool
    strikeout_benchmark_met: bool
    benchmark_count: int
    is_good_start: bool
    target_version: str


class OutcomesResponse(BaseModel):
    date: Date
    outcomes: list[Outcome]


class Prediction(BaseModel):
    game_pk: int
    official_date: Date
    pitcher_id: int
    pitcher_name: str
    team_name: str
    opponent_name: str
    pitcher_prior_starts: int
    good_start_probability: float
    recommendation: Tier


class RecommendationThresholds(BaseModel):
    sit_max: float
    start_min: float


class PredictionsResponse(BaseModel):
    date: Date
    mode: Literal["historical_replay"]
    model_version: str
    target_version: str
    thresholds: RecommendationThresholds
    predictions: list[Prediction]


def _parse_official_date(value: str) -> Date:
    parsed = Date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("expected a date in YYYY-MM-DD format")
    return parsed


OfficialDateQuery = Annotated[
    Date,
    BeforeValidator(_parse_official_date),
    Query(alias="date", description="MLB official game date (YYYY-MM-DD)"),
]


def create_app(database: Path, *, cors_origins: tuple[str, ...] = ()) -> FastAPI:
    app = FastAPI(title="Pitcher Model API")
    if cors_origins:
        app.add_middleware(
            CORSMiddleware, allow_origins=cors_origins, allow_methods=["GET"]
        )

    @app.get("/api/v1/outcomes", response_model=OutcomesResponse)
    def get_outcomes(official_date: OfficialDateQuery) -> dict[str, object]:
        try:
            outcomes = outcomes_for_date(database, official_date)
        except sqlite3.Error as exc:
            logger.exception("Could not read outcomes database")
            raise HTTPException(status_code=503, detail="Outcomes are unavailable") from exc
        return {"date": official_date, "outcomes": outcomes}

    @app.get(
        "/api/v1/predictions",
        response_model=PredictionsResponse,
        responses={503: {"description": "Replay data is unavailable"}},
    )
    def get_predictions(official_date: OfficialDateQuery) -> dict[str, object]:
        """Return pitcher-history scores for the starters who actually pitched."""
        try:
            predictions = predictions_for_date(database, official_date)
        except sqlite3.Error as exc:
            logger.exception("Could not read replay predictions")
            raise HTTPException(status_code=503, detail="Replay predictions are unavailable") from exc
        return {
            "date": official_date,
            "mode": "historical_replay",
            "model_version": PITCHER_MODEL_VERSION,
            "target_version": DEFAULT_RULES.version,
            "thresholds": {"sit_max": SIT_THRESHOLD, "start_min": START_THRESHOLD},
            "predictions": predictions,
        }

    return app
