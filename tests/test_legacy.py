import unittest
from pathlib import Path

from pitcher_model.legacy import evaluate_demo


FIXTURE = Path(__file__).parent / "fixtures" / "legacy_starts.csv"


class LegacyDemoTests(unittest.TestCase):
    def test_original_demo_results_are_preserved(self) -> None:
        self.assertEqual(
            evaluate_demo(FIXTURE),
            {
                "Start": (1, 1.0),
                "Stream": (16, 0.9375),
                "Avoid": (13, 0.0),
            },
        )


if __name__ == "__main__":
    unittest.main()
