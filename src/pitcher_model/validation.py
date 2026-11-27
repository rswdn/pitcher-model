"""Read-only validation of exported categories_v1 outcomes."""

from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .mlb import OUTCOME_FIELDS
from .target import DEFAULT_RULES, _non_negative_int, derive_target


@dataclass
class ValidationReport:
    row_count: int = 0
    game_count: int = 0
    errors: list[str] = field(default_factory=list)


def validate_outcomes(path: Path) -> ValidationReport:
    """Check structure, raw values, targets, and opposing starter pairs.

    File access errors propagate to the caller. Content errors are collected with
    line numbers; an empty dataset is rejected because it cannot establish coverage.
    """
    return _inspect_outcomes(path)


def read_validated_outcomes(path: Path) -> list[dict[str, object]]:
    """Read typed outcomes from the same CSV content that was validated."""
    rows: list[dict[str, object]] = []
    report = _inspect_outcomes(path, rows)
    if report.errors:
        raise ValueError("\n".join(report.errors))
    return rows


def _inspect_outcomes(
    path: Path, rows: list[dict[str, object]] | None = None
) -> ValidationReport:
    report = ValidationReport()
    games: dict[int, list[tuple[int, dict[str, object]]]] = defaultdict(list)
    keys: set[tuple[int, int]] = set()
    integer_fields = (
        "game_pk", "pitcher_id", "team_id", "opponent_id", "outs_recorded",
        "hits_allowed", "earned_runs", "walks", "strikeouts", "pitches_thrown",
    )
    identity_fields = {"game_pk", "pitcher_id", "team_id", "opponent_id"}
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle, strict=True)
        try:
            headers = reader.fieldnames or []
            missing = sorted(set(OUTCOME_FIELDS) - set(headers))
            if missing:
                report.errors.append(f"missing columns: {', '.join(missing)}")
            if len(headers) != len(set(headers)):
                report.errors.append("duplicate column names")
            if report.errors:
                return report
            for row in reader:
                report.row_count += 1
                line = reader.line_num
                try:
                    if None in row or any(value is None for value in row.values()):
                        raise ValueError("row has a different number of fields than the header")
                    if row["target_version"] != DEFAULT_RULES.version:
                        raise ValueError(f"unsupported target_version: {row['target_version']!r}")
                    normalized: dict[str, object] = {name: row[name] for name in OUTCOME_FIELDS}
                    for name in integer_fields:
                        number = _non_negative_int(name, row[name])
                        if name in identity_fields and number == 0:
                            raise ValueError(f"{name} must be positive")
                        normalized[name] = number
                    official_date = date.fromisoformat(row["official_date"])
                    if official_date.isoformat() != row["official_date"]:
                        raise ValueError("official_date must use YYYY-MM-DD")
                    for name in ("pitcher_name", "team_name", "opponent_name"):
                        if not row[name].strip():
                            raise ValueError(f"{name} must not be empty")
                    if row["is_home"] not in {"True", "False"}:
                        raise ValueError("is_home must be True or False")
                    normalized["is_home"] = row["is_home"] == "True"
                    if normalized["team_id"] == normalized["opponent_id"]:
                        raise ValueError("team_id and opponent_id must differ")
                    game_pk = int(row["game_pk"])
                    key = (game_pk, int(row["pitcher_id"]))
                    if key in keys:
                        report.errors.append(f"line {line}: duplicate (game_pk, pitcher_id): {key}")
                    keys.add(key)
                    games[game_pk].append((line, normalized))
                    derived = derive_target(normalized).as_dict()
                    for name, expected in derived.items():
                        actual = row[name]
                        if isinstance(expected, float):
                            try:
                                matches = float(actual) == expected
                            except ValueError:
                                matches = False
                        else:
                            matches = actual == ("" if expected is None else str(expected))
                        if not matches:
                            report.errors.append(
                                f"line {line}: {name} is {actual!r}; expected {expected!r}"
                            )
                    if rows is not None:
                        rows.append({**normalized, **derived})
                except (ValueError, TypeError) as exc:
                    report.errors.append(f"line {line}: {exc}")
        except (csv.Error, UnicodeError) as exc:
            report.errors.append(f"line {reader.line_num}: invalid CSV: {exc}")

    report.game_count = len(games)
    if report.row_count == 0:
        report.errors.append("dataset contains no starter outcomes")
    for game_pk, entries in games.items():
        if len(entries) != 2:
            report.errors.append(f"game {game_pk}: expected two starter rows, found {len(entries)}")
            continue
        (_, first), (_, second) = entries
        if (
            first["is_home"] == second["is_home"]
            or first["team_id"] != second["opponent_id"]
            or first["opponent_id"] != second["team_id"]
            or first["team_name"] != second["opponent_name"]
            or first["opponent_name"] != second["team_name"]
            or first["official_date"] != second["official_date"]
        ):
            report.errors.append(f"game {game_pk}: starters must be home/away opponents on the same date")
    return report
