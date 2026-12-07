# Qualifying and grid forecast backtest

## Sequential MCMC replay

Run on #PC against F1DB v2026.23.0. Reused the previous round’s passed sequential MCMC checkpoint for each race, including driver strength, age effects and team-strength uncertainty. Each simulation used the starting-grid roster, not the eventual finishers. The grid and qualifying adjustments were fitted on earlier races using mean baseline strengths; predictions used joint posterior draws. The complete walk-forward run used 20 races from 2022 and scored all 23 races in 2026:

| Model | Mean absolute position error | Podium Brier score |
| --- | ---: | ---: |
| Sequential baseline | 3.682 | 0.08875 |
| Sequential + grid | 3.446 | 0.07929 |
| Sequential + grid + qualifying | 3.427 | 0.07878 |
| Predict finishing in grid order | 3.530 | 0.11067 |

Qualifying improved position error in 19 of 23 races, but by only 0.019 places on average beyond the grid model. Bahrain 2022 had no preceding checkpoint and Saudi Arabia 2022 had a result-roster mismatch. The 2026 opener uses the frozen preseason state. Three rebuilt checkpoints (through rounds 20–22) passed the sampler diagnostics and supplied predictions for Las Vegas, Qatar and Abu Dhabi, respectively. Final F1DB session tables are retrospective proxies; this is not a prospective test. No production forecast was changed.

Runner: `scripts/backtest-sequential-grid.py`. Detailed output: [per-race results](sequential-grid-complete.json).

## Earlier driver-form pilot

Run on #PC against F1DB v2026.23.0. The database includes race, grid and qualifying rows for Las Vegas, Qatar and Abu Dhabi. The run scored 57 weekends across 2024–2026. The table shows the 17 scored 2026 weekends; coefficients and team retirement rates use only earlier included races. Lower is better for both metrics.

| Model | Mean absolute position error | Podium Brier score |
| --- | ---: | ---: |
| Earlier-race driver form | 4.145 | 0.09594 |
| Form + grid | 3.259 | 0.07056 |
| Form + grid + qualifying | 3.185 | 0.06959 |
| Predict finishing in grid order | 3.230 | 0.11765 |

Qualifying improved mean absolute position error by 0.074 places beyond grid alone in this pilot. That improvement is not a validation of the published sequential model: the pilot uses exponentially weighted driver form, not the sequential model's driver and team strength draws. F1DB contains final session tables rather than timestamped pre-race snapshots. Six 2026 weekends were excluded when rosters differed or a driver did not start, including Las Vegas; the sample therefore does not establish full-schedule performance.

Before switching production, integrate the post-qualifying model into the publishing pipeline, use timestamped qualifying and grid inputs where available, and handle pit-lane starts, late withdrawals and roster mismatches without selecting weekends based on their outcomes. No completed 2026 event should be presented as a live forecast.

Reproduce: `python scripts/backtest-weekend-f1db.py /path/to/f1db.db > backtest.json` (requires NumPy and SciPy).
