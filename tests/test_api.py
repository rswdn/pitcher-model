import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from pitcher_model.api import create_app
from pitcher_model.cli import main
from pitcher_model.mlb import outcomes_for_game, write_outcomes
from pitcher_model.target import DEFAULT_RULES
from tests.test_mlb import boxscore, game


class OutcomesAPITests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name) / "outcomes.csv"
        self.database = Path(directory.name) / "outcomes.sqlite3"
        self.origin = "http://localhost:5173"
        self.rows = outcomes_for_game(game(), boxscore(), DEFAULT_RULES)
        write_outcomes(self.rows, self.source)

    async def asyncSetUp(self) -> None:
        app = create_app(self.database, cors_origins=(self.origin,))
        self.client = await self.enterAsyncContext(
            AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
        )

    def load(self) -> int:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return main([
                "load-outcomes", "--input", str(self.source), "--database", str(self.database)
            ])

    async def test_returns_typed_outcomes_for_one_date_with_cors(self) -> None:
        other_game = game(124)
        other_game["officialDate"] = "2026-06-02"
        write_outcomes(
            self.rows + outcomes_for_game(other_game, boxscore(), DEFAULT_RULES), self.source
        )
        self.assertEqual(self.load(), 0)
        response = await self.client.get(
            "/api/v1/outcomes?date=2026-06-01", headers={"Origin": self.origin}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["access-control-allow-origin"], self.origin)
        self.assertEqual(response.json(), {"date": "2026-06-01", "outcomes": self.rows})

    async def test_refresh_replaces_starters_and_rejects_invalid_data(self) -> None:
        self.assertEqual(self.load(), 0)
        self.rows[0]["pitcher_id"] = 102
        write_outcomes(self.rows, self.source)
        self.assertEqual(self.load(), 0)
        self.assertEqual(self.load(), 0)
        self.rows[0]["era"] = 99.0
        write_outcomes(self.rows, self.source)
        self.assertEqual(self.load(), 1)

        response = await self.client.get("/api/v1/outcomes?date=2026-06-01")
        starts = response.json()["outcomes"]
        self.assertEqual([start["pitcher_id"] for start in starts], [102, 202])
        self.assertEqual(starts[0]["era"], 3.6)

    async def test_empty_dates_and_unavailable_database_are_distinct(self) -> None:
        url = "/api/v1/outcomes?date=2026-06-30"
        with self.assertLogs("pitcher_model.api", level="ERROR"):
            self.assertEqual((await self.client.get(url)).status_code, 503)
        self.assertFalse(self.database.exists())
        self.assertEqual(self.load(), 0)
        response = await self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"date": "2026-06-30", "outcomes": []})

    async def test_query_requires_an_iso_calendar_date(self) -> None:
        for query in ("", "?date=2026-02-30", "?date=20260601", "?date=1780272000"):
            with self.subTest(query=query):
                response = await self.client.get(f"/api/v1/outcomes{query}")
                self.assertEqual(response.status_code, 422)

    async def test_predictions_use_pitcher_history_and_rank_same_day_matchups(self) -> None:
        rows = []
        for game_pk, day in ((1, 1), (2, 2), (3, 3), (4, 4), (5, 4), (6, 5)):
            scheduled = game(game_pk)
            scheduled["officialDate"] = f"2026-06-{day:02}"
            rows.extend(outcomes_for_game(scheduled, boxscore(), DEFAULT_RULES))
        write_outcomes(rows, self.source)
        command = [
            "load-predictions",
            "--input", str(self.source),
            "--database", str(self.database),
            "--start-date", "2026-06-04",
        ]
        url = "/api/v1/predictions?date=2026-06-04"
        self.assertEqual(self.load(), 0)
        with self.assertLogs("pitcher_model.api", level="ERROR"):
            self.assertEqual((await self.client.get(url)).status_code, 503)

        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(command), 0)
        response = await self.client.get(url)
        self.assertEqual(response.status_code, 200)
        replay = response.json()
        self.assertEqual(replay["mode"], "historical_replay")
        self.assertEqual(replay["model_version"], "pitcher_history_baseline_v1")
        self.assertEqual(replay["target_version"], "categories_v1")
        self.assertEqual(replay["thresholds"], {"sit_max": 0.4, "start_min": 0.6})
        self.assertEqual(
            [
                (row["game_pk"], row["pitcher_id"], row["recommendation"])
                for row in replay["predictions"]
            ],
            [(4, 101, "start"), (5, 101, "start"), (4, 202, "sit"), (5, 202, "sit")],
        )
        for row in replay["predictions"]:
            self.assertEqual(row["pitcher_prior_starts"], 3)
            self.assertNotIn("is_good_start", row)
        self.assertAlmostEqual(replay["predictions"][0]["good_start_probability"], 8 / 13)
        self.assertAlmostEqual(replay["predictions"][-1]["good_start_probability"], 5 / 13)
        warmup = await self.client.get("/api/v1/predictions?date=2026-06-03")
        self.assertEqual(warmup.json()["predictions"], [])
        invalid = await self.client.get("/api/v1/predictions?date=2026-02-30")
        self.assertEqual(invalid.status_code, 422)

        # Republishing June 4 removes games omitted from that slate, preserving June 5.
        write_outcomes([row for row in rows if row["game_pk"] not in {5, 6}], self.source)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(command), 0)
        refreshed = (await self.client.get(url)).json()["predictions"]
        self.assertEqual([row["game_pk"] for row in refreshed], [4, 4])
        retained = await self.client.get("/api/v1/predictions?date=2026-06-05")
        self.assertEqual(len(retained.json()["predictions"]), 2)
