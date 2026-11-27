"""Publish validated outcomes and historical replay predictions to SQLite."""

import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from .backtest import PITCHER_MODEL_VERSION, recommendation_for, replay_outcomes
from .mlb import OUTCOME_FIELDS
from .target import DEFAULT_RULES
from .validation import read_validated_outcomes


_CREATE_OUTCOMES = """
CREATE TABLE IF NOT EXISTS outcomes (
    game_pk INTEGER NOT NULL,
    official_date TEXT NOT NULL,
    pitcher_id INTEGER NOT NULL,
    pitcher_name TEXT NOT NULL,
    team_id INTEGER NOT NULL,
    team_name TEXT NOT NULL,
    opponent_id INTEGER NOT NULL,
    opponent_name TEXT NOT NULL,
    is_home INTEGER NOT NULL,
    outs_recorded INTEGER NOT NULL,
    hits_allowed INTEGER NOT NULL,
    earned_runs INTEGER NOT NULL,
    walks INTEGER NOT NULL,
    strikeouts INTEGER NOT NULL,
    pitches_thrown INTEGER NOT NULL,
    innings_pitched TEXT NOT NULL,
    era REAL,
    whip REAL,
    workload_met INTEGER NOT NULL,
    era_benchmark_met INTEGER NOT NULL,
    whip_benchmark_met INTEGER NOT NULL,
    strikeout_benchmark_met INTEGER NOT NULL,
    benchmark_count INTEGER NOT NULL,
    is_good_start INTEGER NOT NULL,
    target_version TEXT NOT NULL,
    PRIMARY KEY (game_pk, pitcher_id)
)
"""

_CREATE_REPLAY_PREDICTIONS = """
CREATE TABLE IF NOT EXISTS replay_predictions (
    game_pk INTEGER NOT NULL,
    official_date TEXT NOT NULL,
    pitcher_id INTEGER NOT NULL,
    pitcher_name TEXT NOT NULL,
    team_name TEXT NOT NULL,
    opponent_name TEXT NOT NULL,
    pitcher_prior_starts INTEGER NOT NULL,
    good_start_probability REAL NOT NULL,
    recommendation TEXT NOT NULL,
    model_version TEXT NOT NULL,
    target_version TEXT NOT NULL,
    PRIMARY KEY (model_version, target_version, game_pk, pitcher_id)
)
"""


def load_outcomes(source: Path, database: Path) -> int:
    """Replace both starter rows for each imported game in one transaction."""
    rows = read_validated_outcomes(source)
    database.parent.mkdir(parents=True, exist_ok=True)
    columns = ", ".join(OUTCOME_FIELDS)
    parameters = ", ".join("?" for _ in OUTCOME_FIELDS)
    games = {(row["game_pk"],) for row in rows}
    with closing(sqlite3.connect(database, autocommit=False)) as connection, connection:
        connection.execute(_CREATE_OUTCOMES)
        connection.execute(
            "CREATE INDEX IF NOT EXISTS outcomes_by_date ON outcomes (official_date, game_pk)"
        )
        connection.executemany("DELETE FROM outcomes WHERE game_pk = ?", games)
        connection.executemany(
            f"INSERT INTO outcomes ({columns}) VALUES ({parameters})",
            (tuple(row[name] for name in OUTCOME_FIELDS) for row in rows),
        )
    return len(rows)


def load_predictions(source: Path, database: Path, evaluation_start: date) -> int:
    """Replace predictions in the evaluated date range, keeping other slates."""
    predictions = replay_outcomes(source, evaluation_start)
    version = (PITCHER_MODEL_VERSION, DEFAULT_RULES.version)
    games = {row["game_pk"] for row in predictions}
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database, autocommit=False)) as connection, connection:
        connection.execute(_CREATE_REPLAY_PREDICTIONS)
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS replay_predictions_by_date ON replay_predictions
            (model_version, target_version, official_date, good_start_probability DESC, game_pk, pitcher_id)
            """
        )
        connection.execute(
            """
            DELETE FROM replay_predictions
            WHERE model_version = ? AND target_version = ? AND official_date BETWEEN ? AND ?
            """,
            (*version, evaluation_start.isoformat(), predictions[-1]["official_date"]),
        )
        connection.executemany(
            "DELETE FROM replay_predictions WHERE model_version = ? AND target_version = ? AND game_pk = ?",
            ((*version, game_pk) for game_pk in games),
        )
        connection.executemany(
            """
            INSERT INTO replay_predictions (
                game_pk, official_date, pitcher_id, pitcher_name, team_name, opponent_name,
                pitcher_prior_starts, good_start_probability, recommendation, model_version,
                target_version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                (
                    row["game_pk"], row["official_date"], row["pitcher_id"], row["pitcher_name"],
                    row["team_name"], row["opponent_name"], row["pitcher_prior_starts"],
                    row["pitcher_probability"], recommendation_for(row["pitcher_probability"]),
                    *version,
                )
                for row in predictions
            ),
        )
    return len(predictions)


def _read_rows(
    database: Path, query: str, parameters: tuple[str, ...]
) -> list[dict[str, object]]:
    uri = database.resolve().as_uri()
    with closing(sqlite3.connect(f"{uri}?mode=ro", uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute(query, parameters)]


def outcomes_for_date(database: Path, official_date: date) -> list[dict[str, object]]:
    return _read_rows(
        database,
        "SELECT * FROM outcomes WHERE official_date = ? ORDER BY game_pk, pitcher_id",
        (official_date.isoformat(),),
    )


def predictions_for_date(database: Path, official_date: date) -> list[dict[str, object]]:
    return _read_rows(
        database,
        """
        SELECT game_pk, official_date, pitcher_id, pitcher_name, team_name, opponent_name,
               pitcher_prior_starts, good_start_probability, recommendation
        FROM replay_predictions
        WHERE model_version = ? AND target_version = ? AND official_date = ?
        ORDER BY good_start_probability DESC, game_pk, pitcher_id
        """,
        (PITCHER_MODEL_VERSION, DEFAULT_RULES.version, official_date.isoformat()),
    )
