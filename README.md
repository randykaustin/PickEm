# PickGuide

A local NFL straight-up Pick'em decision-support prototype. No live feeds or automated wagering.

## Install on Chromebook / Debian Linux

Close PickGuide after saving any edits, then run from the cloned repository:

```sh
cd ~/PickEm
git pull
bash install-local.sh
```

Open **PickGuide** in the Chromebook Linux apps launcher. No terminal window needs to stay open. If the Linux app icon takes time to appear, run `~/.local/bin/pickguide` once. PickGuide opens a standalone Chromium app window when a Linux Chromium/Chrome executable is installed; otherwise, it opens in the system browser. The local server listens only on `127.0.0.1:8765`; the old static port 8000 is not the local edition.

No external Python packages, API keys, or sudo needed. To run without installing: `python3 local_app.py`. For a terminal-hosted instance, use `python3 local_app.py --serve` then open http://127.0.0.1:8765.

## Local data and grading

- The app saves edited odds, probabilities, notes, tiebreaker, and actual winners automatically in SQLite.
- Default DB: `~/.local/share/pickguide/pickguide.sqlite3` (respects XDG_DATA_HOME). Installation/update stops the previous installed server and replaces application code only; it never overwrites the database.
- **Save forecast snapshot** records the original inputs, weights, probabilities, picks and points. The statistical profile, contextual review and source totals are frozen with the snapshot. Snapshot predictions are immutable in the UI/API; actual results come from the working draft. A snapshot saved after any kickoff, without kickoff timestamps, or with any known results is labeled retrospective; never use it as a true pregame forecast.
- Review saved predictions in the Forecast selector. To enter results or edit odds, select Working draft. Accuracy and Brier score compare the blend with market-only picks. Ties are not yet graded; leave tied games pending.
- **Export JSON** preserves inputs and predictions; **Import JSON** accepts the same state schema with a unique regular-season weekId (e.g., 2026-W18). It rejects overwrite of existing weeks. Future fixtures/inputs must be supplied manually. A ready-to-use Week 17 sample is seeded only if the DB is empty.
- For backups, close the app/server and copy the SQLite database (or use SQLite's online backup utility). The export is a portable data extract, not a complete database backup.
- The static Replit demo remains temporary; run locally for durable storage.

If you edited the original static demo, export the JSON before you refresh or stop it. The local edition's Import JSON button accepts that legacy Week 17 export and, with confirmation, can replace the untouched sample only. Once changes or snapshots are saved, imports cannot overwrite the week. Changes that were not exported are not recoverable.

## Methodology

Convert both American odds to implied probabilities and normalize away/home to remove bookmaker margin. Blend 60% market, 25% Football Stat Lab and 15% Fantasy Trade Target. Rank by unrounded probability; ties preserve schedule order. Alert on low confidence (under 60%), source disagreement and model spread. Roster and matchup risks remain qualitative, to avoid double-counting market information.

### Clickable pick intelligence (v0.3)

Click any team in the Pick column for the high-level justification, strongest counterarguments, loss probability, source agreement, model weights and market comparison. Expand **Matchup evidence** for comparative scoring, EPA/play, pass and rush yardage, turnover differential, sacks, recent form and venue records. The nine comparisons are deterministic screening rules, not an independently calibrated model. Overlapping statistics do not count as extra probability inputs. The current risk badge still indicates the blend's risk; a review flag identifies adverse qualitative evidence.

**Pregame review** contains eleven actionable checks: quarterback, injuries, matchup, line protection, turnovers, recent form and opponent quality, playoff motivation, home/travel/rest, weather, forecast movement and final inactives. Each item can be pending, preliminary or reviewed, with an affected team, dated finding and a source URL. Reviewed items require a dated finding. Save the review to persist edits. Pending factors remain explicitly unknown; no claim of having checked a factor automatically. Review details and source dates are saved in SQLite and stay with frozen forecasts. Week 17 working drafts from v0.2 receive the profiles and preliminary context without replacing edits or outcomes; old frozen forecasts are never retroactively enriched.

Click **Why?** by the Monday total for the three source totals, range and proposed median. You can keep the manual total or use the median. The median heuristic is not backtested.

The Week 17 starter dataset is dated Dec 29, 2026, with statistics through Week 16 and preliminary contextual information. See data.mjs, profiles.mjs and context.mjs for sources. Inputs and late-breaking context require manual refresh; there is no live source integration, no automatic injury/weather feed, no opponent-adjusted strength algorithm and no unvalidated probability override. New weekly JSON imports can include the same optional profile, review and tiebreaker fields. No claims of outperforming the market.

## Tests

```sh
node --test model.test.mjs analysis.test.mjs
python3 -m unittest test_local_app
```

## Roadmap

Authorized live data sources, automatic weekly fixtures, configurable and backtested weights, improved risk model and tiebreaker, calibrated probability tracking, tie handling, database backup/restoration, and packaging for additional operating systems.
