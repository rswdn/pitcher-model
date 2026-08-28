# Pitcher Model

`pitcher-model` is a small fantasy-baseball project for ranking starting pitchers and evaluating those recommendations against reproducible game outcomes.

The project currently has two deliberately separate workflows:

- An official outcome importer and versioned categories-league target for future modeling.
- The original hand-written scorer, retained only as a synthetic demonstration.

Do not join the legacy fixture to the official outcome data. Its dates, matchups, and labels are illustrative rather than historical records.

## Setup

Python 3.12 and [uv](https://docs.astral.sh/uv/) are expected.

```bash
uv sync
```

## The `categories_v1` target

Every imported starter receives raw game statistics plus a deterministic target. A start is `is_good_start=true` when:

1. The pitcher records at least 15 outs (5 innings); and
2. At least two of these three benchmarks are met:
   - ERA is at most 4.50.
   - WHIP is at most 1.30.
   - Strikeouts are at least 5.

ERA is calculated as `earned_runs * 27 / outs_recorded`. WHIP is `(hits_allowed + walks) * 3 / outs_recorded`. A zero-out start has null ERA and WHIP, fails both rate benchmarks, and cannot be a good start. Comparisons at the thresholds are inclusive.

`benchmark_count` retains the graded 0–3 outcome. `target_version` records which rule generated the target. Wins do not influence the label because they depend strongly on team context.

The public Python interface is:

```python
from pitcher_model import TargetRules, derive_target

target = derive_target(
    {
        "outs_recorded": 18,
        "hits_allowed": 5,
        "earned_runs": 2,
        "walks": 1,
        "strikeouts": 7,
    }
)
```

## Import official outcomes

Import every completed regular-season starter from June 1 through June 15, 2026:

```bash
uv run pitcher-model import-outcomes \
  --start-date 2026-06-01 \
  --end-date 2026-06-15 \
  --output data/outcomes_2026-06-01_2026-06-15.csv
```

The importer reads MLB's public Stats API schedule and box-score endpoints. It only accepts a pitcher explicitly marked with `gamesStarted == 1`; ambiguous games fail the import instead of guessing. The API has no supported public contract, so the integration is isolated in one module and tested with local response fixtures. Community-maintained endpoint documentation is available in the [MLB-StatsAPI endpoint reference](https://github.com/toddrob99/MLB-StatsAPI/wiki/Endpoints).

The output is sorted deterministically and replaced atomically only after every game succeeds. `(game_pk, pitcher_id)` is the unique key. Its columns are:

| Group | Columns |
|---|---|
| Identity | `game_pk`, `official_date`, `pitcher_id`, `pitcher_name` |
| Matchup | `team_id`, `team_name`, `opponent_id`, `opponent_name`, `is_home` |
| Raw outcome | `outs_recorded`, `hits_allowed`, `earned_runs`, `walks`, `strikeouts`, `pitches_thrown` |
| Derived outcome | `innings_pitched`, `era`, `whip`, the workload/benchmark flags, `benchmark_count`, `is_good_start`, `target_version` |

All target thresholds can be overridden through `import-outcomes --help`. Give a changed rule a new `--target-version`; never silently reuse `categories_v1` for different thresholds.

Future pregame feature data should remain in a separate table and be joined to this output only by stable game and pitcher identifiers. Every pregame statistic must reflect information available before that start.

## Synthetic legacy demo

The original 30-row prototype is stored in `tests/fixtures/legacy_starts.csv`:

```bash
uv run pitcher-model demo --input tests/fixtures/legacy_starts.csv
```

Its reported rates are regression outputs for the old formula, not evidence of predictive performance.

## Tests

The test suite uses only local data and does not require network access:

```bash
uv run python -m unittest discover -v
```
