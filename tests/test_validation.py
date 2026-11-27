import csv
import tempfile
import unittest
from pathlib import Path

from pitcher_model.mlb import OUTCOME_FIELDS, outcomes_for_game, write_outcomes
from pitcher_model.target import DEFAULT_RULES
from pitcher_model.validation import validate_outcomes
from tests.test_mlb import boxscore, game


class ValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "outcomes.csv"
        self.rows = outcomes_for_game(game(), boxscore(), DEFAULT_RULES)

    def validate(self):
        write_outcomes(self.rows, self.path)
        return validate_outcomes(self.path)

    def test_valid_rows_including_zero_outs(self) -> None:
        report = self.validate()
        self.assertEqual(report.errors, [])
        self.assertEqual((report.row_count, report.game_count), (2, 1))

    def test_saved_dataset(self) -> None:
        path = Path(__file__).parents[1] / "data/outcomes_2026-06-01_2026-06-15.csv"
        report = validate_outcomes(path)
        self.assertEqual(report.errors, [])
        self.assertEqual((report.row_count, report.game_count), (382, 191))

    def test_corrupted_values_are_rejected_with_line_numbers(self) -> None:
        changes = {
            "target_version": "custom", "outs_recorded": -1, "hits_allowed": "1.2",
            "pitches_thrown": "", "pitcher_id": 0, "official_date": "2026-02-30",
            "pitcher_name": " ", "is_home": "yes", "era": "nan", "whip": 99,
            "is_good_start": False, "benchmark_count": 0, "innings_pitched": "5.1",
            "workload_met": False, "era_benchmark_met": False,
            "whip_benchmark_met": False, "strikeout_benchmark_met": False,
        }
        for name, value in changes.items():
            with self.subTest(field=name):
                self.rows = outcomes_for_game(game(), boxscore(), DEFAULT_RULES)
                self.rows[0][name] = value
                report = self.validate()
                self.assertTrue(report.errors)
                self.assertIn("line 2:", report.errors[0])

    def test_duplicate_keys_and_missing_starter(self) -> None:
        self.rows[1]["pitcher_id"] = self.rows[0]["pitcher_id"]
        self.assertIn("duplicate (game_pk, pitcher_id)", " ".join(self.validate().errors))
        self.rows.pop()
        self.assertIn("expected two starter rows", " ".join(self.validate().errors))

    def test_opponent_pair_must_agree(self) -> None:
        for name, value in (("is_home", False), ("opponent_id", 30),
                            ("official_date", "2026-06-02"), ("team_name", "Wrong")):
            with self.subTest(field=name):
                self.rows = outcomes_for_game(game(), boxscore(), DEFAULT_RULES)
                self.rows[1][name] = value
                self.assertIn("home/away opponents", " ".join(self.validate().errors))

    def test_empty_dataset_is_not_validation_success(self) -> None:
        self.rows = []
        self.assertIn("no starter outcomes", " ".join(self.validate().errors))

    def test_bad_headers_and_row_lengths(self) -> None:
        cases = [
            ("game_pk\n123\n", "missing columns"),
            (",".join((*OUTCOME_FIELDS, "game_pk")) + "\n", "duplicate column"),
            (",".join(OUTCOME_FIELDS) + "\n123\n", "number of fields"),
        ]
        for content, message in cases:
            with self.subTest(message=message):
                self.path.write_text(content)
                self.assertIn(message, " ".join(validate_outcomes(self.path).errors))

    def test_malformed_csv_and_encoding(self) -> None:
        self.path.write_text(",".join(OUTCOME_FIELDS) + '\n"unterminated')
        self.assertIn("invalid CSV", " ".join(validate_outcomes(self.path).errors))
        self.path.write_bytes(b"\xff")
        self.assertIn("invalid CSV", " ".join(validate_outcomes(self.path).errors))

    def test_equivalent_numeric_rates_and_extra_columns_are_accepted(self) -> None:
        self.rows[0]["era"] = "3.6000"
        with self.path.open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=(*OUTCOME_FIELDS, "note"))
            writer.writeheader()
            writer.writerows(self.rows)
        self.assertEqual(validate_outcomes(self.path).errors, [])


if __name__ == "__main__":
    unittest.main()
