"""Command-line interface for pitcher-model."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import date
from pathlib import Path

from .mlb import MLBClient, import_outcomes, write_outcomes
from .target import DEFAULT_RULES, TargetRules
from .validation import validate_outcomes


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
    validator = subcommands.add_parser(
        "validate-outcomes", help="validate a categories_v1 outcomes CSV"
    )
    validator.add_argument("--input", required=True, type=Path)

    loader = subcommands.add_parser("load-outcomes", help="publish outcomes to SQLite")
    loader.add_argument("--input", required=True, type=Path)
    loader.add_argument("--database", required=True, type=Path)

    backtest = subcommands.add_parser(
        "backtest", help="evaluate start/sit tiers on historical starter outcomes"
    )
    backtest.add_argument("--input", required=True, type=Path)
    backtest.add_argument(
        "--start-date", required=True, type=_iso_date, help="first date to evaluate"
    )

    predictions = subcommands.add_parser(
        "load-predictions", help="publish pitcher-only historical predictions to SQLite"
    )
    predictions.add_argument("--input", required=True, type=Path)
    predictions.add_argument("--database", required=True, type=Path)
    predictions.add_argument(
        "--start-date", required=True, type=_iso_date, help="first date to publish"
    )

    server = subcommands.add_parser("serve", help="run the read-only pitcher API")
    server.add_argument("--database", required=True, type=Path)
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8000)
    server.add_argument("--cors-origin", action="append", default=[])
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
            from .legacy import print_demo

            print_demo(arguments.input)
            return 0

        if arguments.command == "validate-outcomes":
            report = validate_outcomes(arguments.input)
            print(f"Checked {report.row_count} starter outcomes across {report.game_count} games")
            for error in report.errors:
                print(f"error: {error}", file=sys.stderr)
            if report.errors:
                return 1
            print("Valid categories_v1 outcomes")
            return 0

        if arguments.command == "load-outcomes":
            from .store import load_outcomes

            count = load_outcomes(arguments.input, arguments.database)
            print(f"Published {count} starter outcomes to {arguments.database}")
            return 0

        if arguments.command == "backtest":
            from .backtest import backtest_outcomes

            print(json.dumps(backtest_outcomes(arguments.input, arguments.start_date), indent=2))
            return 0

        if arguments.command == "load-predictions":
            from .store import load_predictions

            count = load_predictions(arguments.input, arguments.database, arguments.start_date)
            print(f"Published {count} replay predictions to {arguments.database}")
            return 0

        if arguments.command == "serve":
            import uvicorn

            from .api import create_app

            app = create_app(arguments.database, cors_origins=tuple(arguments.cors_origin))
            uvicorn.run(app, host=arguments.host, port=arguments.port)
            return 0

        rules = _target_rules(arguments)
        rows = import_outcomes(
            MLBClient(), arguments.start_date, arguments.end_date, rules
        )
        write_outcomes(rows, arguments.output)
        print(f"Wrote {len(rows)} starter outcomes to {arguments.output}")
        return 0
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
