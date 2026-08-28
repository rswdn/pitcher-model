import unittest

from pitcher_model.target import (
    InvalidOutcomeError,
    TargetRules,
    derive_target,
    innings_to_outs,
    outs_to_innings,
)


def outcome(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "outs_recorded": 15,
        "hits_allowed": 5,
        "earned_runs": 2,
        "walks": 1,
        "strikeouts": 5,
    }
    values.update(overrides)
    return values


class TargetTests(unittest.TestCase):
    def test_default_rule_requires_workload_and_two_benchmarks(self) -> None:
        result = derive_target(outcome(hits_allowed=6))
        self.assertTrue(result.workload_met)
        self.assertEqual(result.benchmark_count, 2)
        self.assertTrue(result.is_good_start)
        self.assertEqual(result.target_version, "categories_v1")

    def test_thresholds_are_inclusive(self) -> None:
        # 6 IP, 3 ER = 4.50 ERA; 13 H+BB = 1.30 WHIP in 10 IP.
        era = derive_target(outcome(outs_recorded=18, earned_runs=3, hits_allowed=8, walks=0))
        whip = derive_target(outcome(outs_recorded=30, earned_runs=4, hits_allowed=11, walks=2))
        strikeouts = derive_target(outcome(strikeouts=5))
        self.assertTrue(era.era_benchmark_met)
        self.assertTrue(whip.whip_benchmark_met)
        self.assertTrue(strikeouts.strikeout_benchmark_met)

    def test_values_just_outside_thresholds_fail(self) -> None:
        result = derive_target(
            outcome(outs_recorded=14, earned_runs=3, hits_allowed=5, walks=2, strikeouts=4)
        )
        self.assertFalse(result.workload_met)
        self.assertFalse(result.era_benchmark_met)
        self.assertFalse(result.whip_benchmark_met)
        self.assertFalse(result.strikeout_benchmark_met)
        self.assertFalse(result.is_good_start)

    def test_zero_outs_has_null_rates_and_is_not_good(self) -> None:
        result = derive_target(
            outcome(outs_recorded=0, earned_runs=0, hits_allowed=0, walks=0, strikeouts=5)
        )
        self.assertIsNone(result.era)
        self.assertIsNone(result.whip)
        self.assertEqual(result.benchmark_count, 1)
        self.assertFalse(result.is_good_start)

    def test_custom_rules_are_applied(self) -> None:
        rules = TargetRules(min_outs=12, max_era=9, max_whip=2, min_strikeouts=3, min_benchmarks=3, version="custom")
        result = derive_target(outcome(outs_recorded=12), rules)
        self.assertTrue(result.is_good_start)
        self.assertEqual(result.target_version, "custom")

    def test_innings_conversion_uses_baseball_notation(self) -> None:
        self.assertEqual(innings_to_outs("5.2"), 17)
        self.assertEqual(outs_to_innings(17), "5.2")
        for invalid in ("5.3", "5.20", "-1.0", "abc", None):
            with self.subTest(invalid=invalid), self.assertRaises(InvalidOutcomeError):
                innings_to_outs(invalid)

    def test_missing_negative_and_non_integer_values_fail(self) -> None:
        with self.assertRaises(InvalidOutcomeError):
            derive_target({})
        with self.assertRaises(InvalidOutcomeError):
            derive_target(outcome(earned_runs=-1))
        with self.assertRaises(InvalidOutcomeError):
            derive_target(outcome(strikeouts=4.5))


if __name__ == "__main__":
    unittest.main()
