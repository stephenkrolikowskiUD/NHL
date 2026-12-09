# Observation-only SOG ice-time challenger

Policy `nhl-sog-ice-shadow-v1`. No live pick, grade, role or ranking changes.
Runs after normal engine publication and separately in the grader workflow.

## Frozen pregame test

All valid priced SOG candidates are considered, not only current positive-EV
selections. Require a unique roster identity/game, same-day game, price no older
than two hours and capture at least 30 minutes before start. Never backfill.
Inputs and workload classification are frozen per run; same-run repeats preserve
the first input. Ninety days of captures are retained. Report uses the earliest
valid capture per game/player, preventing repeated refreshes from adding bets.
Multiple offers use a deterministic serialized-input tie-break, never outcomes.

Baseline uses the existing market-prior historical clear-rate formula and stable
role date restriction, at the same captured line/best-over odds as the challenger.
The baseline is a numeric candidate comparison, not the capped live portfolio.

Challenger: last ten available same-team/season regular-season games (minimum five),
excluding same-day/future games. Expected TOI is half last-three mean plus half
last-ten mean. Shot rate is total shots / total minutes in that sample. Expected
SOG is shot rate times expected TOI. For probability estimation, individual historic
shots/minute are scaled to expected TOI and passed through the same market-prior
formula. This rate-scaling heuristic is unvalidated; its continuous pseudo-outcomes
are not a fitted count distribution. No injury or PP bonus is invented.

Both hypothetical over portfolios use positive estimated return, with no AI/caps.
Unknown/changing context is included for research and never promoted automatically.
The frozen minutes spread is descriptive, not a calibrated confidence interval.

## Outputs

- SOG_Ice_Captures: frozen JSON inputs, quotes, history and workload reasons.
- SOG_Ice_Capture_Status: newest capture time/count and skipped-input reasons.
- SOG_Ice_Results: paired estimates, actual SOG/TOI and hypothetical over returns.
- SOG_Ice_Summary: ALL/STABLE/CHANGING/UNKNOWN crossed with all tracked, baseline
  overs and challenger overs. Includes settled counts, net units, ROI, TOI and SOG
  mean absolute errors. Empty groups have blank rates, not misleading zero returns.
- SOG_Ice_Status: grading time and ready/waiting/failed state.

Grade only official final box scores with exact game/start/team/player identity.
Pushes return zero; zero ice time, unlisted players and unavailable games remain
unpriced/unresolved rather than invented losses or DNPs. At most 64 game fetches
per report; unavailable older results remain unresolved until a successful retry.
These are hypothetical one-unit returns, not bets placed. Player outcomes within
games are correlated. Judge future slates, workload-group coverage and error before
considering any production change; do not promote based on a small winning sample.

Push and run the engine pregame to capture. Run the grader after games. The separate
role-only observer does not create price snapshots for this study. No new credentials
or paid feeds are required.
