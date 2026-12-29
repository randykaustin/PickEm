# PickGuide

An early placeholder NFL straight-up Pick'em decision-support app. Not a finished product, wagering service, or live prediction feed.

## Run locally or on Replit

Import the repository into Replit, or clone locally. From the repository root:

```sh
python3 -m http.server 8000 --bind 0.0.0.0
```

Open the web preview (locally: http://localhost:8000). No packages, keys, or paid APIs are required. Run model tests with Node 20+:

```sh
node --test model.test.mjs
```

## Current methodology

1. Convert away and home American moneylines to implied probabilities and normalize the pair to remove bookmaker margin.
2. Blend away-team probabilities: **60% market + 25% Football Stat Lab + 15% Fantasy Trade Target**. Select whichever team has a greater probability; exact ties provisionally choose away.
3. Rank all picks by unrounded win probability, assigning confidence points from the number of games down to one. Ties preserve schedule order.
4. Flag close games (under 60%), disagreement between sources, and model spread of 15 percentage points or more. Record matchup and roster risks separately without double-counting market information.
5. Compare frozen pregame predictions against actual winners using straight-up accuracy and Brier score. Market-only picks and probabilities are the baseline.

The included 2026 Week 17 data is a manually entered preliminary snapshot from December 29, not a live feed or final picks. The Monday tiebreaker is manually set to 44. Source URLs are in `data.mjs`; their contents may change. Edits are in memory; export a JSON snapshot for later analysis. Do not edit pregame inputs after kickoff if evaluating prediction quality.

## Future work

- Verify API access, pricing, licensing and permission before automating ingestion.
- Persist dated snapshots and timestamped results in a database; lock forecasts at submission/kickoff.
- Add team records, injuries, projected scores, postseason scenarios, weather and game status.
- Build a weekly review workflow and robust audit trail.
- Compare tested weights on held-out historical weeks; don't optimize and evaluate on the same games.
- Provide configurable weights, calibrated uncertainty, and automated tiebreaker analysis.
- Revisit the UI, authentication, deployment and accessibility for a production release.

The model is provisional. A strong week does not establish an advantage over the market.
