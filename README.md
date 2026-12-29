# PickGuide

A local NFL straight-up Pick'em decision-support app (v0.5) with automatic source refresh, injury intelligence, late-season context and historical performance review. No automated wagering.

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
- Review saved predictions in the Forecast selector. To enter results or edit odds, select Working draft. Completed results are retrieved automatically. Exact ties are recorded but excluded from binary-outcome accuracy and confidence point analysis. Manual scores conflicting with source results are flagged. Use **Print picks** for a clean printable entry sheet (saved pregame forecast recommended).
- **Export JSON** preserves inputs and predictions; **Import JSON** accepts the same state schema with a unique regular-season weekId (e.g., 2026-W18). It rejects overwrite of existing weeks. Future regular-season weeks are created automatically on launch when a verified slate is available; missing provider data can be entered manually. A ready-to-use Week 17 sample is seeded only if the DB is empty.
- For backups, close the app/server and copy the SQLite database (or use SQLite's online backup utility). The export is a portable data extract, not a complete database backup.
- The static Replit demo remains temporary; run locally for durable storage.

If you edited the original static demo, export the JSON before you refresh or stop it. The local edition's Import JSON button accepts that legacy Week 17 export and, with confirmation, can replace the untouched sample only. Once changes or snapshots are saved, imports cannot overwrite the week. Changes that were not exported are not recoverable.

## Methodology

Convert both American odds to implied probabilities and normalize away/home to remove bookmaker margin. Blend 60% market, 25% Football Stat Lab and 15% Fantasy Trade Target. Rank by unrounded probability; ties preserve schedule order. Alert on low confidence (under 60%), source disagreement and model spread. Roster and matchup risks remain qualitative, to avoid double-counting market information.

### Clickable pick intelligence (v0.3)

Click any team in the Pick column for the high-level justification, strongest counterarguments, loss probability, source agreement, model weights and market comparison. Expand **Matchup evidence** for comparative scoring, EPA/play, pass and rush yardage, turnover differential, sacks, recent form and venue records. The nine comparisons are deterministic screening rules, not an independently calibrated model. Overlapping statistics do not count as extra probability inputs. The current risk badge still indicates the blend's risk; a review flag identifies adverse qualitative evidence.

**Pregame review** contains eleven actionable checks: quarterback, injuries, matchup, line protection, turnovers, recent form and opponent quality, playoff motivation, home/travel/rest, weather, forecast movement and final inactives. Each item can be pending, preliminary or reviewed, with an affected team, dated finding and a source URL. Reviewed items require a dated finding. Save the review to persist edits. Pending factors remain explicitly unknown; no claim of having checked a factor automatically. Review details and source dates are saved in SQLite and stay with frozen forecasts. Week 17 working drafts from v0.2 receive the profiles and preliminary context without replacing edits or outcomes; old frozen forecasts are never retroactively enriched.

Click **Why?** by the Monday total for the three source totals, range and proposed median. You can keep the manual total or use the median. The median heuristic is not backtested.

The Week 17 starter dataset is dated Dec 29, 2026, with statistics through Week 16 and preliminary contextual information. See data.mjs, profiles.mjs and context.mjs for sources. v0.5 adds the compact football-themed view, injury intelligence and conservative playoff context. Non-Sunday inactives, official tiebreaker scenarios, starter-rest decisions and unreported developments still require manual review. Opponent-adjusted source ratings are contextual only; no unvalidated probability override. New weekly JSON imports can include the same optional profile, review and tiebreaker fields. No claims of outperforming the market.

## Automatic data acquisition (v0.5)

**Refresh data** reloads the selected working week. On launch with Auto refresh enabled the app looks up the current regular-season week when the last refresh is more than 30 minutes old; while the window is open and visible, it refreshes about every 30 minutes when not editing or reviewing an open analysis dialog. A saved forecast remains selected and unchanged when refreshing outcomes. No scheduled background job runs after the window closes. Source requests go directly from the local Python backend; no keys or paid subscriptions are needed.

- **nflverse schedules:** regular-season fixtures, Eastern kickoff, results, two-sided American moneylines, totals, listed quarterbacks, venue, rest. The published schedule feed is an unattributed market reference (not a named bookmaker or a guaranteed real-time quote). The documented nflverse CSV is preferred, with its jsDelivr mirror as a transport fallback. If unavailable, Football Stat Lab's games endpoint can provide fixtures, never substitute invented moneylines. The original William Hill seed inputs remain identified as such until updated.
- **nflverse team stats:** matched by team/game ID to all preceding completed games. Compute record, points, home/road and last five, gross pass/rush yardage (including opponent averages), sacks, EPA proxy (passing + rushing EPA / attempts, carries and sacks), and turnover margin from interceptions and total lost fumbles. Only use weeks strictly prior to the forecast, with no partial-week or post-kickoff results in the profile. Source: https://nflverse.com/data.html (CC BY 4.0). If incomplete, retain an existing statistical profile; new drafts may show partial scoring-only profiles.
- **Football Stat Lab:** documented free /api/v1/games and /api/v1/teams endpoints, one bulk request each, spaced at least one second. Record unrounded away probability (1 minus the returned home probability), projected total and the source build time. Opponent-adjusted ratings are descriptive context only. Credit https://footballstatlab.com/developers.
- **Fantasy Trade Target:** the public weekly straight-up table, only if the site's robots directives allow it. Parse the published percentage and projected score, cross-check both team identities and season/week. No private or undocumented API access. A page/layout or access change can interrupt the feed, in which case retain previous valid inputs without synthesizing a forecast. Source: https://fantasytradetarget.com/terms-of-service.
- **Injuries:** current-week nflverse reports, official NFL league injury page (strict season/week check), and official club week-report pages (explicit selected week, nearby fixture and both team identities). Public HTML only, robots directives checked. The official club date is the latest populated practice-day column, not an independently verified publication timestamp. Practice participation, game designations and confirmed inactives are separate. Estimated walkthrough participation is possible. Reports not yet due are not treated as missing or healthy. Missing/failed sources retain previously acquired evidence marked retained. Official Sunday inactive articles are attempted within 90 minutes of kickoff; other games provide an NFL game-center link and need manual verification. Practice status alone is never treated as inactive.
- **Injury significance:** prior five completed games of PFR/nflverse snap counts, matched by team/player name, identify listed quarterbacks and players with at least 60% mean offensive or defensive snap share in at least two observed active games. The application flags affected high-usage players and multiple concerns within offensive line, skill positions, front or secondary. Name mismatches or missing data imply an unknown role, not backup/healthy status. Rest-only practice absences are not counted as injury concerns. Recent same-unit contributors are listed when available, but replacement quality and actual starter plans are not inferred. Context remains advisory. Reference: https://nflreadr.nflverse.com/reference/load_snap_counts.html.
- **Late season:** from Week 14 onward, evaluate the complete regular-season schedule and results as of retrieval. Conservative record bounds identify mathematically eliminated teams, guaranteed division titles, guaranteed top seeds and some guaranteed playoff berths without guessing tiebreakers. Unresolved teams need official playoff scenario review. Player rest, motivation and effort are not presumed. Click a pick for matchup context.
- **Weather:** National Weather Service hourly forecast at the scheduled venue for mapped US stadiums within the forecast horizon, with indoor venues noted. Unknown/neutral venues, unconfirmed retractable roofs, or missing observations are flagged or left unfilled, not inferred. https://www.weather.gov/documentation/services-web-api.

The status panel shows retrieval and publication times when available, partial or unavailable feeds and substantial confidence changes (2 percentage points or a pick change). Manual changes to odds or a source probability are highlighted and preserved on future updates; use **Use feed values** to release those overrides. The unrounded 60/25/15 blend remains unchanged. Missing numeric inputs are blank; no pick is computed for that game, no confidence ranking is final, and a frozen forecast requires complete inputs and a tiebreaker. Manual results are not overwritten when they conflict with a feed; exact ties are recorded but excluded from binary-outcome accuracy. Automatic updates only change forecasts before kickoff. Older weeks get result-only updates. Frozen forecasts, source inputs and previously saved reviews are never rewritten. Source errors retain the last retrieved data with an explicit status rather than replace them with estimates. All data and source timestamps remain in the same SQLite file.

The Monday total defaults to the rounded median of the nflverse line and model totals, when all three are available. A manual total persists. If no Monday game exists, enter the applicable pool tiebreaker manually.

## Performance and learning (v0.5)

The compact default entry sheet shows picks, confidence points, risk and editable notes; **Show inputs** reveals the four model inputs. Data source details and historical diagnostics expand only when needed. **Print picks** prints the selected forecast, confidence points, estimated win probabilities, tiebreaker and risk labels; working-draft and retrospective forecasts are labeled.

**Verified learning:** latest locally saved pregame snapshot per completed week, matched to source-confirmed outcomes. No duplicate snapshots or retrospective forecasts are used. Season summary includes each model's accuracy and Brier score, confidence points earned, calibration ranges, disagreement and injury-flag cohorts, weekly misses with frozen notes, and tiebreaker absolute error (last Monday game when identifiable). Injury cohorts are descriptive, not causal estimates. Accuracy denominators exclude ties. The learning report is derived from stored immutable forecasts and source-confirmed results, rather than rewriting snapshots.

**Missed weeks:** automatic retrospective market reference uses historical two-sided nflverse schedule prices; capture times are not guaranteed. Separately, the app attempts two completed missed weeks per refresh using Football Stat Lab's documented historical pre-kickoff model and Fantasy Trade Target's public pages describing fixed archived calls. Both archived source slates and historical results must match; incomplete three-source weeks are not replayed. **Backfill up to 6 missed weeks** requests more. Failed weeks retry after six hours. Historical replay is vendor-described archived data, not independently captured or authenticated pregame snapshots. It is reported separately and never counted as verified forecast accuracy.

**Methodology recommendation:** six completed weeks and at least 80 non-tied games are required for the fixed weight candidate list. Earlier weeks select the candidate by Brier score; at least 24 later games test it. A candidate must improve holdout Brier by at least 0.005 without reducing correct picks. Historical replay has its own exploratory review; no automatic weight changes. Prospective verification and approval are required. Current weights remain 60/25/15.

## Tests

```sh
node --test model.test.mjs analysis.test.mjs
python3 -m unittest test_local_app test_data_pull test_intelligence
```

## Roadmap

Optional separately identified bookmaker API, additional official inactive sources, official playoff tiebreaker/scenario updates, approved configurable weights, prospective validation of proposed weight/risk/tiebreaker changes, database backup/restoration, and packaging for additional operating systems.
