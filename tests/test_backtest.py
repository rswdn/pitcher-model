import tempfile
import unittest
from datetime import date
from pathlib import Path

from pitcher_model.backtest import backtest_outcomes, recommendation_for
from pitcher_model.mlb import outcomes_for_game, write_outcomes
from pitcher_model.target import DEFAULT_RULES
from tests.test_mlb import boxscore, game


class BacktestTests(unittest.TestCase):
    def test_tier_boundaries(self) -> None:
        for probability, expected in (
            (0.40, "sit"), (0.401, "coin_flip"), (0.599, "coin_flip"), (0.60, "start")
        ):
            with self.subTest(probability=probability):
                self.assertEqual(recommendation_for(probability), expected)

    def test_scores_both_games_of_a_doubleheader_before_updating_history(self) -> None:
        rows = []
        for game_pk, official_date in ((4, "2026-06-03"), (2, "2026-06-02"),
                                       (1, "2026-06-01"), (3, "2026-06-02")):
            scheduled = game(game_pk)
            scheduled["officialDate"] = official_date
            rows.extend(outcomes_for_game(scheduled, boxscore(), DEFAULT_RULES))

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "outcomes.csv"
            write_outcomes(rows, source)
            report = backtest_outcomes(source, date(2026, 6, 2))

        ranked = report["predictions"]
        self.assertGreater(ranked[1]["good_start_probability"], ranked[2]["good_start_probability"])
        predictions = sorted(ranked, key=lambda row: (row["game_pk"], row["pitcher_id"]))
        self.assertEqual([row["game_pk"] for row in predictions], [2, 2, 3, 3, 4, 4])
        self.assertEqual(
            [row["pitcher_prior_starts"] for row in predictions], [1, 1, 1, 1, 3, 3]
        )
        self.assertEqual(
            [row["opponent_prior_starts"] for row in predictions], [1, 1, 1, 1, 3, 3]
        )
        self.assertEqual(
            predictions[0]["good_start_probability"], predictions[2]["good_start_probability"]
        )
        self.assertGreater(
            predictions[0]["good_start_probability"], predictions[0]["pitcher_probability"]
        )
        self.assertLess(
            predictions[1]["good_start_probability"], predictions[1]["pitcher_probability"]
        )
        self.assertEqual(report["metrics"]["starts"], 6)
