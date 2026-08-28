import csv
import io
import tempfile
import unittest
from datetime import date
from pathlib import Path
from urllib.error import HTTPError

from pitcher_model.mlb import (
    MLBClient,
    MLBImportError,
    completed_regular_season_games,
    import_outcomes,
    outcomes_for_game,
    write_outcomes,
)
from pitcher_model.target import DEFAULT_RULES


def game(game_pk: int = 123, status: str = "Final", game_type: str = "R") -> dict:
    return {
        "gamePk": game_pk,
        "officialDate": "2026-06-01",
        "gameType": game_type,
        "status": {
            "abstractGameState": "Final" if status in {"Final", "Postponed"} else status,
            "codedGameState": "F" if status == "Final" else "D" if status == "Postponed" else "P",
            "detailedState": status,
        },
        "teams": {
            "away": {"team": {"id": 10, "name": "Away Club"}},
            "home": {"team": {"id": 20, "name": "Home Club"}},
        },
    }


def pitcher(player_id: int, name: str, innings: str = "5.0", started: int = 1) -> dict:
    return {
        "person": {"id": player_id, "fullName": name},
        "stats": {
            "pitching": {
                "gamesStarted": started,
                "inningsPitched": innings,
                "hits": 4,
                "earnedRuns": 2,
                "baseOnBalls": 1,
                "strikeOuts": 6,
                "pitchesThrown": 88,
            }
        },
    }


def boxscore() -> dict:
    return {
        "teams": {
            "away": {"players": {"ID101": pitcher(101, "Away Starter")}},
            "home": {"players": {"ID202": pitcher(202, "Home Starter", "0.0")}},
        }
    }


class StubClient:
    def __init__(self, games: list[dict], boxes: dict[int, dict]) -> None:
        self.games = games
        self.boxes = boxes

    def schedule(self, start_date: date, end_date: date) -> dict:
        return {"dates": [{"games": self.games}]}

    def boxscore(self, game_pk: int) -> dict:
        return self.boxes[game_pk]


class MLBImporterTests(unittest.TestCase):
    def test_schedule_keeps_only_final_regular_season_games(self) -> None:
        payload = {
            "dates": [
                {
                    "games": [
                        game(3, "Preview"),
                        game(2, "Final", "S"),
                        game(4, "Postponed"),
                        game(1),
                    ]
                }
            ]
        }
        self.assertEqual([item["gamePk"] for item in completed_regular_season_games(payload)], [1])

    def test_extracts_both_starters_and_derives_targets(self) -> None:
        rows = outcomes_for_game(game(), boxscore(), DEFAULT_RULES)
        self.assertEqual({row["pitcher_id"] for row in rows}, {101, 202})
        away = next(row for row in rows if row["pitcher_id"] == 101)
        home = next(row for row in rows if row["pitcher_id"] == 202)
        self.assertTrue(away["is_good_start"])
        self.assertFalse(home["is_good_start"])
        self.assertIsNone(home["era"])

    def test_missing_or_multiple_starters_fail_instead_of_guessing(self) -> None:
        missing = boxscore()
        missing["teams"]["away"]["players"]["ID101"]["stats"]["pitching"]["gamesStarted"] = 0
        with self.assertRaises(MLBImportError):
            outcomes_for_game(game(), missing, DEFAULT_RULES)

        multiple = boxscore()
        multiple["teams"]["away"]["players"]["ID102"] = pitcher(102, "Another Starter")
        with self.assertRaises(MLBImportError):
            outcomes_for_game(game(), multiple, DEFAULT_RULES)

    def test_doubleheaders_have_unique_game_pitcher_keys(self) -> None:
        first_box = boxscore()
        second_box = boxscore()
        client = StubClient([game(123), game(124)], {123: first_box, 124: second_box})
        rows = import_outcomes(client, date(2026, 6, 1), date(2026, 6, 1), DEFAULT_RULES)  # type: ignore[arg-type]
        keys = {(row["game_pk"], row["pitcher_id"]) for row in rows}
        self.assertEqual(len(rows), 4)
        self.assertEqual(len(keys), 4)

    def test_future_makeup_date_returned_by_schedule_is_ignored(self) -> None:
        postponed = game(125)
        postponed["officialDate"] = "2026-08-29"
        client = StubClient([postponed], {})
        rows = import_outcomes(client, date(2026, 6, 1), date(2026, 6, 15), DEFAULT_RULES)  # type: ignore[arg-type]
        self.assertEqual(rows, [])

    def test_atomic_writer_has_stable_schema(self) -> None:
        rows = outcomes_for_game(game(), boxscore(), DEFAULT_RULES)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "nested" / "outcomes.csv"
            write_outcomes(rows, output)
            with output.open(newline="", encoding="utf-8") as handle:
                saved = list(csv.DictReader(handle))
            self.assertEqual(len(saved), 2)
            self.assertEqual(saved[0]["target_version"], "categories_v1")
            self.assertEqual(saved[0]["game_pk"], "123")
            self.assertNotIn("\r\n", output.read_text(encoding="utf-8"))

    def test_atomic_writer_preserves_existing_file_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "outcomes.csv"
            output.write_text("existing\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                write_outcomes([{"unexpected": "field"}], output)
            self.assertEqual(output.read_text(encoding="utf-8"), "existing\n")

    def test_client_retries_retryable_http_errors(self) -> None:
        attempts = 0

        def opener(request, timeout):
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise HTTPError(request.full_url, 503, "unavailable", {}, None)
            return io.BytesIO(b'{"dates": []}')

        client = MLBClient(opener=opener, sleeper=lambda _: None)
        self.assertEqual(client.schedule(date(2026, 6, 1), date(2026, 6, 1)), {"dates": []})
        self.assertEqual(attempts, 3)

    def test_import_rejects_reversed_dates(self) -> None:
        client = StubClient([], {})
        with self.assertRaises(ValueError):
            import_outcomes(client, date(2026, 6, 2), date(2026, 6, 1), DEFAULT_RULES)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
