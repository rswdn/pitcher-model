"""Import official pitching outcomes from MLB's public Stats API."""

from __future__ import annotations

import csv
import json
import os
import tempfile
import time
from collections.abc import Callable, Iterable, Mapping
from datetime import date
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .target import TargetRules, derive_target, innings_to_outs


BASE_URL = "https://statsapi.mlb.com/api/v1"
OUTCOME_FIELDS = (
    "game_pk",
    "official_date",
    "pitcher_id",
    "pitcher_name",
    "team_id",
    "team_name",
    "opponent_id",
    "opponent_name",
    "is_home",
    "outs_recorded",
    "hits_allowed",
    "earned_runs",
    "walks",
    "strikeouts",
    "pitches_thrown",
    "innings_pitched",
    "era",
    "whip",
    "workload_met",
    "era_benchmark_met",
    "whip_benchmark_met",
    "strikeout_benchmark_met",
    "benchmark_count",
    "is_good_start",
    "target_version",
)


class MLBImportError(RuntimeError):
    """Raised when official outcomes cannot be imported safely."""


def _integer(name: str, value: object) -> int:
    if isinstance(value, bool):
        raise MLBImportError(f"invalid {name}: {value!r}")
    try:
        converted = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError) as exc:
        raise MLBImportError(f"invalid {name}: {value!r}") from exc
    if isinstance(value, float) and not value.is_integer():
        raise MLBImportError(f"invalid {name}: {value!r}")
    if isinstance(value, str) and value.strip() != str(converted):
        raise MLBImportError(f"invalid {name}: {value!r}")
    if converted < 0:
        raise MLBImportError(f"invalid {name}: {value!r}")
    return converted


def _text(name: str, value: object) -> str:
    converted = str(value if value is not None else "").strip()
    if not converted:
        raise MLBImportError(f"missing or invalid {name}")
    return converted


def _mapping(value: object, context: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise MLBImportError(f"missing or invalid {context}")
    return value


class MLBClient:
    """Small, injectable client for the two Stats API endpoints we use."""

    def __init__(
        self,
        *,
        base_url: str = BASE_URL,
        timeout: float = 15.0,
        attempts: int = 3,
        opener: Callable[..., Any] = urlopen,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        if attempts < 1:
            raise ValueError("attempts must be at least 1")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.attempts = attempts
        self._opener = opener
        self._sleeper = sleeper

    def _get_json(self, path: str, parameters: Mapping[str, object] | None = None) -> dict[str, Any]:
        query = f"?{urlencode(parameters)}" if parameters else ""
        url = f"{self.base_url}/{path.lstrip('/')}{query}"
        request = Request(url, headers={"User-Agent": "pitcher-model/0.1"})
        last_error: Exception | None = None

        for attempt in range(self.attempts):
            try:
                with self._opener(request, timeout=self.timeout) as response:
                    payload = json.load(response)
                if not isinstance(payload, dict):
                    raise MLBImportError(f"unexpected response from {url}")
                return payload
            except HTTPError as exc:
                last_error = exc
                exc.close()
                if exc.code not in {429, 500, 502, 503, 504}:
                    break
            except (URLError, TimeoutError, json.JSONDecodeError) as exc:
                last_error = exc

            if attempt + 1 < self.attempts:
                self._sleeper(0.25 * (2**attempt))

        raise MLBImportError(f"request failed after {attempt + 1} attempt(s): {url}") from last_error

    def schedule(self, start_date: date, end_date: date) -> dict[str, Any]:
        return self._get_json(
            "schedule",
            {
                "sportId": 1,
                "gameTypes": "R",
                "startDate": start_date.isoformat(),
                "endDate": end_date.isoformat(),
            },
        )

    def boxscore(self, game_pk: int) -> dict[str, Any]:
        return self._get_json(f"game/{game_pk}/boxscore")


def completed_regular_season_games(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return final regular-season games from a schedule response."""

    games: list[dict[str, Any]] = []
    dates = payload.get("dates")
    if not isinstance(dates, list):
        raise MLBImportError("invalid schedule dates")

    for date_group in dates:
        group = _mapping(date_group, "schedule date")
        group_games = group.get("games")
        if not isinstance(group_games, list):
            raise MLBImportError("invalid schedule games")
        for raw_game in group_games:
            game = _mapping(raw_game, "schedule game")
            status = _mapping(game.get("status"), "game status")
            game_type = _text("gameType", game.get("gameType"))
            game_state = _text("codedGameState", status.get("codedGameState"))
            # Postponed games can misleadingly report abstractGameState=Final.
            # codedGameState=F is the stable indicator that a box score is final.
            if game_type != "R" or game_state != "F":
                continue
            validated = dict(game)
            validated["gamePk"] = _integer("game_pk", game.get("gamePk"))
            if validated["gamePk"] == 0:
                raise MLBImportError("game_pk must be positive")
            games.append(validated)

    return sorted(games, key=lambda game: (str(game.get("officialDate", "")), int(game["gamePk"])))


def _starter_for_side(
    game: Mapping[str, Any], boxscore: Mapping[str, Any], side: str
) -> dict[str, object]:
    teams = _mapping(game.get("teams"), "schedule teams")
    team_entry = _mapping(teams.get(side), f"schedule {side} team")
    team = _mapping(team_entry.get("team"), f"schedule {side} team details")
    other_side = "away" if side == "home" else "home"
    opponent_entry = _mapping(teams.get(other_side), f"schedule {other_side} team")
    opponent = _mapping(opponent_entry.get("team"), f"schedule {other_side} team details")

    box_teams = _mapping(boxscore.get("teams"), "boxscore teams")
    box_team = _mapping(box_teams.get(side), f"boxscore {side} team")
    players = _mapping(box_team.get("players"), f"boxscore {side} players")

    starters: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []
    for raw_player in players.values():
        player = _mapping(raw_player, f"boxscore {side} player")
        stats = _mapping(player.get("stats", {}), "player stats")
        pitching = stats.get("pitching")
        if not isinstance(pitching, Mapping):
            continue
        if _integer("gamesStarted", pitching.get("gamesStarted", 0)) == 1:
            starters.append((player, pitching))

    if len(starters) != 1:
        raise MLBImportError(
            f"game {game.get('gamePk')} has {len(starters)} starters for the {side} team"
        )

    player, pitching = starters[0]
    person = _mapping(player.get("person"), "starter identity")
    outs = innings_to_outs(pitching.get("inningsPitched"))
    pitches = pitching.get("pitchesThrown", pitching.get("numberOfPitches"))
    official_date = _text("official_date", game.get("officialDate"))
    try:
        date.fromisoformat(official_date)
    except ValueError as exc:
        raise MLBImportError(f"invalid official_date: {official_date!r}") from exc

    return {
        "game_pk": _integer("game_pk", game.get("gamePk")),
        "official_date": official_date,
        "pitcher_id": _integer("pitcher_id", person.get("id")),
        "pitcher_name": _text("pitcher_name", person.get("fullName")),
        "team_id": _integer("team_id", team.get("id")),
        "team_name": _text("team_name", team.get("name")),
        "opponent_id": _integer("opponent_id", opponent.get("id")),
        "opponent_name": _text("opponent_name", opponent.get("name")),
        "is_home": side == "home",
        "outs_recorded": outs,
        "hits_allowed": _integer("hits", pitching.get("hits")),
        "earned_runs": _integer("earnedRuns", pitching.get("earnedRuns")),
        "walks": _integer("baseOnBalls", pitching.get("baseOnBalls")),
        "strikeouts": _integer("strikeOuts", pitching.get("strikeOuts")),
        "pitches_thrown": _integer("pitchesThrown", pitches),
    }


def outcomes_for_game(
    game: Mapping[str, Any], boxscore: Mapping[str, Any], rules: TargetRules
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for side in ("away", "home"):
        raw = _starter_for_side(game, boxscore, side)
        raw.update(derive_target(raw, rules).as_dict())
        rows.append(raw)
    return rows


def import_outcomes(
    client: MLBClient, start_date: date, end_date: date, rules: TargetRules
) -> list[dict[str, object]]:
    if end_date < start_date:
        raise ValueError("end date must not be before start date")

    games = completed_regular_season_games(client.schedule(start_date, end_date))
    outcomes: list[dict[str, object]] = []
    seen_games: set[int] = set()
    for game in games:
        try:
            official_date = date.fromisoformat(str(game.get("officialDate")))
        except ValueError as exc:
            raise MLBImportError(
                f"game {game.get('gamePk')} has an invalid official date"
            ) from exc
        # Schedule results may include a postponed game's future makeup date.
        if not start_date <= official_date <= end_date:
            continue
        if game["gamePk"] in seen_games:
            raise MLBImportError(f"duplicate schedule game: {game['gamePk']}")
        seen_games.add(game["gamePk"])
        outcomes.extend(outcomes_for_game(game, client.boxscore(int(game["gamePk"])), rules))

    outcomes.sort(key=lambda row: (str(row["official_date"]), int(row["game_pk"]), int(row["pitcher_id"])))
    keys = [(row["game_pk"], row["pitcher_id"]) for row in outcomes]
    if len(keys) != len(set(keys)):
        raise MLBImportError("duplicate (game_pk, pitcher_id) outcome key")
    return outcomes


def write_outcomes(rows: Iterable[Mapping[str, object]], output: Path) -> None:
    """Atomically replace ``output`` with a deterministic outcomes CSV."""

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", newline="", dir=output.parent, delete=False
        ) as handle:
            temporary_path = Path(handle.name)
            writer = csv.DictWriter(
                handle,
                fieldnames=OUTCOME_FIELDS,
                extrasaction="raise",
                lineterminator="\n",
            )
            writer.writeheader()
            for row in rows:
                writer.writerow(row)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, output)
    except Exception:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise
