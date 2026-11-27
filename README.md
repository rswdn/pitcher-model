# Pitcher Model

`pitcher-model` is a small fantasy-baseball project for ranking starting pitchers and evaluating those recommendations against reproducible game outcomes.

The project currently has two deliberately separate workflows:

- An official outcome importer and versioned categories-league target for future modeling.
- The original hand-written scorer, retained only as a synthetic demonstration.

Do not join the legacy fixture to the official outcome data. Its dates, matchups, and labels are illustrative rather than historical records.

## Setup

Python 3.12 and [uv](https://docs.astral.sh/uv/) are expected.

```bash
uv sync --locked --python 3.12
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

## Query outcomes from a website

Load the included dataset into SQLite, then start the API:

```bash
uv run --locked pitcher-model load-outcomes \
  --input data/outcomes_2026-06-01_2026-06-15.csv \
  --database data/outcomes.sqlite3
uv run --locked pitcher-model serve --database data/outcomes.sqlite3
```

Call `GET /api/v1/outcomes?date=2026-06-15` on the API server. It returns
`{ "date": "2026-06-15", "outcomes": [...] }` with completed starters ordered by
game ID and pitcher ID. Rates are JSON numbers or `null` for zero-out starts.
`innings_pitched` is a string in baseball notation. A date with no stored games
returns an empty array. Invalid or missing dates return HTTP 422. If the database
is unavailable, the API returns HTTP 503.

The local server provides [interactive docs](http://127.0.0.1:8000/docs) and the
OpenAPI contract at `/openapi.json`. For a frontend on a different origin, add
`--cors-origin http://localhost:5173` to the serve command, using the frontend's
actual scheme, host, and port. Repeat the flag to allow multiple origins.

Run `load-outcomes` again after an import. It validates the CSV, then replaces the
starter rows for each included game in one transaction and retains the other games.
The API reads the database on each request, so a successful load is visible without
a server restart.

## Query historical start/sit recommendations

Publish a historical replay to the same database used by `serve`:

```bash
uv run --locked pitcher-model load-predictions \
  --input data/outcomes_2026-06-01_2026-06-15.csv \
  --start-date 2026-06-08 \
  --database data/outcomes.sqlite3
```

Pass a validated historical outcomes CSV, with at least one date before
`--start-date` for warm-up. Load each season separately if you want the same
season-local history as the backtests. The publish command can run while the API
is serving. It replaces predictions in the evaluated date range in one
transaction and retains slates from other ranges. After correcting historical
inputs, include any later slates you want to recompute in the CSV.

```bash
curl -fsS 'http://127.0.0.1:8000/api/v1/predictions?date=2026-06-15'
```

The response includes `mode: "historical_replay"`, model and target versions,
the tier thresholds, and a `predictions` array ordered by descending
`good_start_probability` (0–1). Each row includes pitcher and matchup details,
the number of prior starts used, and a `recommendation` of `start`, `coin_flip`,
or `sit`. Use that field for the heat map color and label. To compare a
recommendation with an actual result, join to `/api/v1/outcomes` on
`(game_pk, pitcher_id)`.

The replay uses the pitcher-only baseline from the backtest and scores the
starters who actually pitched using outcomes from earlier official dates.
Show the replay date and mode in the website. Dates without a published slate
return an empty array. Invalid or missing dates return HTTP 422, and an
unavailable replay table returns HTTP 503.

## Backtest start/sit tiers

```bash
uv run --locked pitcher-model backtest \
  --input data/outcomes_2026-06-01_2026-06-15.csv \
  --start-date 2026-06-08 > backtest.json
```

The JSON report contains an estimated good-start probability and recommendation
for each historical matchup, ordered by date and strongest recommendation first.
Use a green **Start** at 60% or higher, amber
**Coin Flip** between 40% and 60%, and red **Sit** at 40% or lower. Use the
returned recommendation directly and keep the text label visible alongside the
color. The thresholds are provisional.

The scorer uses the pitcher's last 10 starts and the last 30 starts against the
opponent. Both samples are weighted toward the league rate when history is
sparse. Each date is scored using outcomes from strictly earlier official dates.
The Brier score measures the squared error of the predicted probability
(lower is better). The report compares the matchup estimate with league-rate and
pitcher-only baselines and reports sample size and observed results by tier.

This replay uses the starters who actually pitched. The CSV records the official
game date, so the replay cannot verify when earlier outcomes were first available
or which starters were expected at the time. The included 15-day dataset is
suitable for a smoke test. Live publication needs a larger evaluation with
point-in-time data and probable starters.

## Tests

The test suite uses only local data and does not require network access:

```bash
uv run --locked python -m unittest discover -v
```

GitHub Actions runs the same suite and validates the saved dataset on every push
and pull request, using Python 3.12 and locked dependencies. Dependency setup
requires network access; the tests themselves do not. The workflow uses
[setup-uv](https://github.com/astral-sh/setup-uv) and
[checkout](https://github.com/actions/checkout).

## Validate an outcomes dataset

```bash
uv run --locked pitcher-model validate-outcomes \
  --input data/outcomes_2026-06-01_2026-06-15.csv
```

The validator reads the file without modifying it. It checks required columns,
non-negative integer statistics, positive identifiers, dates, unique game/pitcher
keys, and exactly two opposing home/away starters per game. Every derived field is
recalculated from the raw statistics using `categories_v1`.

It prints row/game counts and errors with line numbers or game identifiers.
Exit status is 0 for valid data, 1 for invalid data or file-access errors, and 2
for invalid command syntax. Empty datasets and unsupported target versions fail
validation. Additional columns are allowed; duplicate headers and malformed rows
are rejected. Numerically equivalent ERA/WHIP formatting is accepted; booleans use
the exporter's `True`/`False` notation, and undefined zero-out rates must be blank.

The Python interface is `pitcher_model.validation.validate_outcomes(Path(...))`,
returning a `ValidationReport` with `row_count`, `game_count`, and `errors`.
Game counts include rows whose identity and raw fields pass validation; they can
be incomplete when the input is invalid. File-access errors propagate to callers.

Validation establishes internal consistency, not agreement with MLB or completeness
of a date range. The importer can legitimately export a header-only CSV when no
eligible games exist; that file does not pass dataset validation.

## Manual live verification

Keep live checks separate from CI. Import into a fresh temporary directory so the
saved dataset is preserved:

```bash
audit_dir=$(mktemp -d /tmp/pitcher-model-audit.XXXXXX)
date -u +%Y-%m-%dT%H:%M:%SZ
uv run --locked pitcher-model import-outcomes \
  --start-date 2026-06-01 --end-date 2026-06-15 \
  --output "$audit_dir/outcomes.csv"
uv run --locked pitcher-model validate-outcomes --input "$audit_dir/outcomes.csv"
diff -u data/outcomes_2026-06-01_2026-06-15.csv "$audit_dir/outcomes.csv"
date -u +%Y-%m-%dT%H:%M:%SZ
```

Compare eligible regular-season games in the schedule with distinct imported game
IDs, and investigate each changed statistic or missing/added starter. Check both
starters in three games against their raw box scores, including a doubleheader
and a short start when available. Record the retrieval time, coverage, changes,
and source URLs; a later official scoring correction can cause a valid difference.

See [the validation record](docs/validation.md) for the latest local results and
live comparison. This milestone validates outcome collection; predictive
performance still requires historical pregame features and chronological backtests.
