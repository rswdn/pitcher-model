import unittest
import io
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pitcher_model.cli import _target_rules, build_parser, main
from pitcher_model.mlb import outcomes_for_game, write_outcomes
from pitcher_model.target import DEFAULT_RULES
from tests.test_mlb import StubClient, boxscore, game


class CLITests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "outcomes.csv"

    def run_cli(self, arguments):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(arguments)
        return code, stdout.getvalue(), stderr.getvalue()

    def import_arguments(self):
        return ["import-outcomes", "--start-date", "2026-06-01",
                "--end-date", "2026-06-01", "--output", str(self.path)]

    def test_import_success_and_validation(self) -> None:
        with patch("pitcher_model.cli.MLBClient", return_value=StubClient([game()], {123: boxscore()})):
            code, stdout, stderr = self.run_cli(self.import_arguments())
        self.assertEqual(code, 0)
        self.assertIn("Wrote 2", stdout)
        self.assertEqual(stderr, "")
        code, stdout, stderr = self.run_cli(["validate-outcomes", "--input", str(self.path)])
        self.assertEqual(code, 0)
        self.assertIn("2 starter outcomes across 1 games", stdout)
        self.assertEqual(stderr, "")

    def test_later_game_failure_preserves_existing_file(self) -> None:
        self.path.write_text("existing\n")
        client = StubClient([game(), game(124)], {123: boxscore(), 124: {}})
        with patch("pitcher_model.cli.MLBClient", return_value=client):
            code, stdout, stderr = self.run_cli(self.import_arguments())
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("error:", stderr)
        self.assertEqual(self.path.read_text(), "existing\n")

    def test_malformed_schedule_id_returns_clean_error(self) -> None:
        malformed = game()
        del malformed["gamePk"]
        with patch("pitcher_model.cli.MLBClient", return_value=StubClient([malformed], {})):
            code, _, stderr = self.run_cli(self.import_arguments())
        self.assertEqual(code, 1)
        self.assertIn("game_pk", stderr)
        self.assertFalse(self.path.exists())

    def test_validation_errors_and_missing_file_return_one(self) -> None:
        code, _, stderr = self.run_cli(["validate-outcomes", "--input", str(self.path)])
        self.assertEqual(code, 1)
        self.assertIn("error:", stderr)
        rows = outcomes_for_game(game(), boxscore(), DEFAULT_RULES)
        rows[0]["is_good_start"] = False
        write_outcomes(rows, self.path)
        before = self.path.read_bytes()
        code, stdout, stderr = self.run_cli(["validate-outcomes", "--input", str(self.path)])
        self.assertEqual(code, 1)
        self.assertIn("Checked 2", stdout)
        self.assertIn("line 2: is_good_start", stderr)
        self.assertEqual(self.path.read_bytes(), before)

    def test_invalid_dates_are_usage_errors(self) -> None:
        arguments = self.import_arguments()
        arguments[2] = "not-a-date"
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            main(arguments)
        self.assertEqual(raised.exception.code, 2)

    def test_custom_thresholds_require_a_custom_version(self) -> None:
        arguments = build_parser().parse_args(
            [
                "import-outcomes",
                "--start-date",
                "2026-06-01",
                "--end-date",
                "2026-06-02",
                "--output",
                "out.csv",
                "--max-era",
                "5.0",
            ]
        )
        with self.assertRaisesRegex(ValueError, "custom --target-version"):
            _target_rules(arguments)

    def test_custom_thresholds_and_version_are_accepted(self) -> None:
        arguments = build_parser().parse_args(
            [
                "import-outcomes",
                "--start-date",
                "2026-06-01",
                "--end-date",
                "2026-06-02",
                "--output",
                "out.csv",
                "--max-era",
                "5.0",
                "--target-version",
                "categories_v2",
            ]
        )
        self.assertEqual(_target_rules(arguments).version, "categories_v2")


if __name__ == "__main__":
    unittest.main()
