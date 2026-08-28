import unittest

from pitcher_model.cli import _target_rules, build_parser


class CLITests(unittest.TestCase):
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
