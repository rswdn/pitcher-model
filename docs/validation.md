# Foundation validation record

## Local checks — September 5, 2026

The locked environment was created with uv 0.12.10 and Python 3.12.14.
All 42 offline tests passed, including the synthetic legacy regression. The
installed `pitcher-model` entry point also accepted the saved outcomes dataset.
GitHub Actions is configured to run these checks; a hosted CI run has not yet
been observed.

The saved June 1–15, 2026 dataset contains 382 starter rows across 191 games,
173 good starts, no duplicate game/pitcher keys, and two opposing starters per
game. Every derived value agrees with `categories_v1` recalculation.

Local setup downloaded uv and managed Python under `/tmp`, and installed project
dependencies in `.venv`. Those temporary tools are not a permanent installation;
if they are removed, install uv and recreate the environment using the README.

## Direct source checks

Responses were retrieved on September 5, 2026, between 11:27:41 and 11:40:45 UTC.
The first attempt stopped after three DNS failures while fetching game 824025.
The audit resumed using the raw responses already downloaded during this session
and fetched the remaining games. No partial CSV replaced the saved dataset.

The completed import contains all 191 eligible games and 382 starter rows. A
comparison by `(game_pk, pitcher_id)` found no missing or added starters and no
field differences. The fresh export is also byte-for-byte identical to the saved
CSV. Both files have SHA-256:

```text
3c8f6e7085c0eb400193d957cd14ce6af7841fd8795771e9319ce1ae7e99ecb3
```

Raw schedule/box-score responses, the fresh CSV, and the machine-readable audit
summary are retained locally under `/tmp/pitcher-model-live-audit/`. These are
temporary audit artifacts; this record preserves the results in the repository.

The [MLB schedule response](https://statsapi.mlb.com/api/v1/schedule?sportId=1&gameTypes=R&startDate=2026-06-01&endDate=2026-06-15)
contains 194 entries: 191 final regular-season games and three postponements.
The postponed entries are game IDs 823539, 824589, and 824424; their official dates
are outside the requested interval. None of the eligible games is marked as a
doubleheader. Doubleheaders are therefore covered by the offline fixture test,
not by this live sample.

Both starters in each of the following three games were checked directly against
the fetched box-score JSON, separately from the importer output. Starter flags,
pitcher/team IDs, home/away sides, innings, hits, earned runs, walks, strikeouts,
and pitch counts all match the saved CSV.

| Game / source | Pitcher | IP | H | ER | BB | K | Pitches |
|---|---|---:|---:|---:|---:|---:|---:|
| [822730](https://statsapi.mlb.com/api/v1/game/822730/boxscore) | Sandy Alcantara | 7.0 | 7 | 3 | 0 | 5 | 95 |
| 822730 | Cade Cavalli | 5.0 | 5 | 2 | 3 | 6 | 89 |
| [823131](https://statsapi.mlb.com/api/v1/game/823131/boxscore) | Austin Warren | 1.0 | 0 | 0 | 0 | 0 | 19 |
| 823131 | Emerson Hancock | 6.0 | 2 | 2 | 0 | 7 | 91 |
| [824510](https://statsapi.mlb.com/api/v1/game/824510/boxscore) | Luinder Avila | 5.0 | 2 | 1 | 4 | 5 | 86 |
| 824510 | Lyon Richardson | 1.0 | 1 | 4 | 2 | 2 | 30 |

Warren's one-inning start meets the ERA and WHIP benchmarks but correctly fails
the workload requirement. Richardson's one-inning start also fails the workload
requirement. These checks exercise short-start handling with real source data.

## Limits

This validates outcome collection and target consistency for the sampled period.
The live comparison uses the same MLB provider as the original import; it does
not independently establish the provider's accuracy. Official scoring corrections
or API changes can alter later results. Validation does not establish predictive
performance, and the synthetic legacy demo remains unsuitable for that purpose.
