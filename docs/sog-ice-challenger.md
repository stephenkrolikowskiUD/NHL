# Observation-only SOG ice-time challenger

## Current: two-sided version 2

Policy `nhl-sog-ice-shadow-v2-two-sided` starts a new prospective study in
`SOG_Ice_V2_Captures`, `SOG_Ice_V2_Capture_Status`, `SOG_Ice_V2_Results`,
`SOG_Ice_V2_Summary` and `SOG_Ice_V2_Status`. Version 1 tabs remain untouched
and are no longer refreshed by this script. No old lower prices are invented and
no old over-only records are retroactively assigned a two-sided decision.

Every qualifying candidate, including Robertson, follows identical rules:

1. Freeze both sides' captured prices/books at the same reference line. Reference
   over/under odds provide the no-vig prior; each side's best captured odds provide
   its own payout. Both sides must have valid quotes. Missing inputs are skipped
   with a capture-status reason, not mislabeled as a model pass.
2. Compute baseline and ice-time-adjusted over/under probabilities and expected
   returns. Conditional under probability complements over; the historical push
   fraction scales expected returns for both sides.
3. Each model chooses the highest positive estimated return. Neither positive,
   or equal estimated returns within numerical tolerance, means PASS. This is an
   unvalidated research rule, not a live betting recommendation.
4. Freeze decisions/reasons before the game. Outcome grading cannot choose the
   winning side afterward. Lower payouts use lower odds, not inverse over returns.

Results expose both counterfactual side returns plus the baseline and challenger's
chosen-side returns. Never add both side returns as a portfolio. Summary groups
SELECTED, OVER, UNDER and PASS are separate for BASE and SHADOW, crossed with
ALL/STABLE/CHANGING/UNKNOWN workload. SELECTED includes each non-pass candidate
once. Passes have zero stakes and blank net return/ROI; their observed outcomes
and prediction errors are still measurable. Do not add overlapping summary groups.

Changing/unknown workload can yield an experimental lower, explicitly observation
only. This does not relax the production lower safety gate. Player detail supports
Robertson review without fitting a Robertson-specific rule. Same timing, history,
final-boxscore, deduplication and missing-data safeguards as version 1 below apply.

After pushing, run the engine at least 30 minutes before a game, then the grader
after it finishes. No new credentials or live-ranking changes are required.

### Final-box grading reliability

Rate-limit update: ordinary reports now reuse validated final boxes BEFORE any
network request. Unresolved games are processed oldest first, with at most 24 new
game requests per run and two-second spacing between games. Retries use exponential
delays (10/20 seconds for 429, 1/2 seconds for other transient failures), honor
numeric or HTTP-date Retry-After, and stop without retrying early when the requested
wait exceeds 60 seconds. A persistent 429 stops remaining new requests for the run;
those rows explicitly say DEFERRED_RATE_LIMIT. Cached finals still grade normally.
Later grader runs resume the remaining backlog without refetching resolved games.

The study now runs before the other grader workflow's box-score consumers, with
continue-on-error so observation failures cannot block normal grading. This reduces
within-workflow competition; it is not a global API limiter across all workflows.
Set NHL_SOG_REFRESH_FINALS=1 only for an intentional final-stat correction refresh;
normal cache-first runs do not automatically discover later official corrections.

Transient HTTP/JSON failures receive three bounded attempts. Results distinguish
NOT_STARTED from fetch failures and retain per-game error type/HTTP status. A
report with fetch errors is DEGRADED rather than silently READY.

`SOG_Ice_V2_Final_Boxes` stores official final box scores only after game/start/
team/player validation succeeds. A temporary unavailable response can reuse that
final evidence, with FINAL_BOX_REUSED and the original ACTUAL_CHECKED_AT exposed.
Cached boxes are revalidated for every candidate. Fresh contradictory identity or
nonfinal responses never fall back silently; fresh final corrections supersede
cached values. Missing players remain unresolved, not invented DNPs or losses.

December 10 read-only replay of the saved December 9-10 captures at the original
report timestamp produced 55 PLAYED, one NOT_LISTED_UNKNOWN and 162 NOT_STARTED.
The prior unavailable fetch was not reproducible locally; diagnostics are needed
to establish its original runtime cause. No historical decisions or prices changed.

## Original version 1 design (retained for provenance)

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
