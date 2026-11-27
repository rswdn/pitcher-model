import csv
import io
import tempfile
import unittest
from datetime import date
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import Mock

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

    def test_malformed_schedule_identifiers_fail_clearly(self) -> None:
        for value in (None, "bad", True, -1, 0, 1.5):
            with self.subTest(value=value):
                malformed = game()
                malformed["gamePk"] = value
                with self.assertRaisesRegex(MLBImportError, "game_pk"):
                    completed_regular_season_games({"dates": [{"games": [malformed]}]})

    def test_missing_schedule_fields_are_not_an_empty_schedule(self) -> None:
        for payload in ({}, {"dates": [{}]}, {"dates": None}):
            with self.subTest(payload=payload), self.assertRaises(MLBImportError):
                completed_regular_season_games(payload)

    def test_missing_game_classification_does_not_silently_drop_game(self) -> None:
        for field in ("gameType", "codedGameState"):
            with self.subTest(field=field):
                malformed = game()
                if field == "gameType":
                    del malformed[field]
                else:
                    del malformed["status"][field]
                with self.assertRaisesRegex(MLBImportError, field):
                    completed_regular_season_games({"dates": [{"games": [malformed]}]})

    def test_missing_boxscore_fields_fail_clearly(self) -> None:
        for name in ("hits", "earnedRuns", "baseOnBalls", "strikeOuts", "pitchesThrown"):
            with self.subTest(field=name):
                box = boxscore()
                del box["teams"]["away"]["players"]["ID101"]["stats"]["pitching"][name]
                with self.assertRaisesRegex(MLBImportError, name):
                    outcomes_for_game(game(), box, DEFAULT_RULES)

    def test_duplicate_schedule_games_fail(self) -> None:
        client = StubClient([game(), game()], {123: boxscore()})
        with self.assertRaisesRegex(MLBImportError, "duplicate schedule game"):
            import_outcomes(client, date(2026, 6, 1), date(2026, 6, 1), DEFAULT_RULES)

    def test_empty_schedule_does_not_fetch_boxscores(self) -> None:
        client = Mock()
        client.schedule.return_value = {"dates": []}
        self.assertEqual(import_outcomes(client, date(2026, 6, 1), date(2026, 6, 1), DEFAULT_RULES), [])
        client.boxscore.assert_not_called()

    def test_exhausted_retries_and_non_retryable_errors(self) -> None:
        for code, expected_attempts in ((503, 3), (429, 3), (404, 1)):
            with self.subTest(code=code):
                opener = Mock(side_effect=lambda *a, **kw: self.raise_http_error(code))
                sleeper = Mock()
                client = MLBClient(opener=opener, sleeper=sleeper)
                with self.assertRaisesRegex(MLBImportError, f"after {expected_attempts} attempt"):
                    client.schedule(date(2026, 6, 1), date(2026, 6, 1))
                self.assertEqual(opener.call_count, expected_attempts)
                self.assertEqual(sleeper.call_count, expected_attempts - 1)

    @staticmethod
    def raise_http_error(code):
        raise HTTPError("https://example.test", code, "failure", {}, None)

    def test_bad_json_and_timeouts_exhaust_retries(self) -> None:
        for opener in (Mock(side_effect=lambda *a, **kw: io.BytesIO(b"{")),
                       Mock(side_effect=TimeoutError("timeout"))):
            with self.subTest(opener=opener):
                client = MLBClient(opener=opener, sleeper=lambda _: None)
                with self.assertRaisesRegex(MLBImportError, "after 3 attempt"):
                    client.schedule(date(2026, 6, 1), date(2026, 6, 1))
                self.assertEqual(opener.call_count, 3)

    def test_non_object_json_fails_clearly(self) -> None:
        client = MLBClient(opener=lambda *a, **kw: io.BytesIO(b"[]"))
        with self.assertRaisesRegex(MLBImportError, "unexpected response"):
            client.schedule(date(2026, 6, 1), date(2026, 6, 1))


if __name__ == "__main__":
    unittest.main()
