"""Command-line interface for pitcher-model."""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from .legacy import print_demo
from .mlb import MLBClient, import_outcomes, write_outcomes
from .target import DEFAULT_RULES, TargetRules


def _iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected a date in YYYY-MM-DD format") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pitcher-model")
    subcommands = parser.add_subparsers(dest="command", required=True)

    importer = subcommands.add_parser(
        "import-outcomes", help="import completed MLB starter outcomes"
    )
    importer.add_argument("--start-date", required=True, type=_iso_date)
    importer.add_argument("--end-date", required=True, type=_iso_date)
    importer.add_argument("--output", required=True, type=Path)
    importer.add_argument("--min-outs", type=int, default=15)
    importer.add_argument("--max-era", type=float, default=4.50)
    importer.add_argument("--max-whip", type=float, default=1.30)
    importer.add_argument("--min-strikeouts", type=int, default=5)
    importer.add_argument("--min-benchmarks", type=int, default=2)
    importer.add_argument("--target-version", default="categories_v1")

    demo = subcommands.add_parser("demo", help="run the synthetic legacy scoring demo")
    demo.add_argument("--input", required=True, type=Path)
    return parser


def _target_rules(arguments: argparse.Namespace) -> TargetRules:
    thresholds = (
        arguments.min_outs,
        arguments.max_era,
        arguments.max_whip,
        arguments.min_strikeouts,
        arguments.min_benchmarks,
    )
    defaults = (
        DEFAULT_RULES.min_outs,
        DEFAULT_RULES.max_era,
        DEFAULT_RULES.max_whip,
        DEFAULT_RULES.min_strikeouts,
        DEFAULT_RULES.min_benchmarks,
    )
    if thresholds != defaults and arguments.target_version == DEFAULT_RULES.version:
        raise ValueError("custom thresholds require a custom --target-version")
    return TargetRules(
        min_outs=arguments.min_outs,
        max_era=arguments.max_era,
        max_whip=arguments.max_whip,
        min_strikeouts=arguments.min_strikeouts,
        min_benchmarks=arguments.min_benchmarks,
        version=arguments.target_version,
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    arguments = parser.parse_args(argv)

    try:
        if arguments.command == "demo":
            print_demo(arguments.input)
            return 0

        rules = _target_rules(arguments)
        rows = import_outcomes(
            MLBClient(), arguments.start_date, arguments.end_date, rules
        )
        write_outcomes(rows, arguments.output)
        print(f"Wrote {len(rows)} starter outcomes to {arguments.output}")
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
