# NHL DFS Dashboard

## Prediction audit archives

Engine Actions runs now retain input and selection snapshots for 90 days.
See [archive contents and verification](docs/ACCURACY_ARCHIVE.md). This begins
after deployment, does not backfill history, and changes no pick rules.
Archives are separate from publication receipts and contain no credentials.

## Standardized comparison reporting

The grader writes Comparison_Performance and Comparison_Audit under the shared [cross-sport counting policy](docs/COMPARISON_POLICY.md). The dashboard performance page reads these standardized totals from Comparison_Performance: first pregame selections, original captured odds, exact Eastern game-date windows, and explicit publication evidence. Research-feed and public-board results remain labeled separately. Missing reports do not fall back to legacy totals. Push and refresh the page; if the comparison tabs are already populated, no grader or engine rerun is needed.

## Publication evidence (2026-11-13)

### Matching reporting windows

The grader and dashboard now use exactly 7, 30, or 90 calendar dates including today in Eastern time. Previously the grader included an extra day. On November 13, its 30-day summary included October 14 (21 decisive picks: 7 wins and 14 losses), while the dashboard correctly began October 15. That explains the 516 versus 495 decisive-pick discrepancy. Invalid and future dates are excluded consistently, including all-time results.

The dashboard flags publication-cohort totals that differ from the loaded ledger instead of silently presenting them as comparable. Push this update, rerun the NHL grader, and refresh the dashboard to rebuild the summaries. No engine run or Odds API credits are needed. This corrects reporting boundaries, not grades or pick selection.

### Historical reconstruction

The grader now reads Run_Log to classify older picks as RECONSTRUCTED_PREGAME_FEED when one matching engine run succeeded (OK/WARN, no error), logged a positive Daily_Picks write count, and finished before the stored game start. Matching uses run/publication ID first, then a unique explicit-timezone RUN_TIME interval for legacy rows. Ambiguous, missing, failed, or late evidence never becomes a pregame success. A failed or altered direct receipt cannot be rescued by reconstruction.

Publication_Audit records each row's cohort, source run, completion time, and reason. This is inference from retained logs, not a claim that historical selections were read back or viewed. It does not rewrite Daily_Picks or Publication_Ledger, alter grades, or relax performance eligibility. Run the updated grader to reconstruct available history; no engine run or Odds API credits are required for this classification. Coverage depends on retained run logs and game start times, and has not yet been measured against live Sheets.

The engine assigns each emitted pick a publication ID and verifies its saved player, market, side, line, captured price, and game start against Daily_Picks. After feed/status readback it appends a snapshot to Publication_Ledger and verifies that receipt. Failed verification fails the run and marks the slate failed.

The grader reports publication_cohort separately: VERIFIED_PREGAME_FEED, RECONSTRUCTED_PREGAME_FEED, UNVERIFIED_CAPTURE, and LATE_OR_UNVERIFIED. Stats shows these groups without relabeling the existing overall record. Research labels and selection rules are unchanged. Direct receipts verify availability in the research feed; reconstructed rows infer it from successful run logs. Neither proves a browser impression, dynamic shortlist selection, or predictive validation. Repeated publications are not independent bets; existing sport-specific performance eligibility/deduplication remains in effect.

Deployment: push the helper, grader, and frontend updates together. The updated grader can reconstruct historical evidence from retained Run_Log records without rerunning the engine. The updated engine creates direct receipts going forward. Historical rows are never retroactively marked directly verified. Missing evidence leaves captures unverified; unexpected ledger or run-log read errors stop grading rather than silently downgrade evidence.

Validation: offline publication fixtures cover readback mismatch, late publication, numeric round trips, immutable selection snapshots, and retry identity. Live Sheets publication and physical-device verification are still required after deployment.

A personal NHL player-prop research dashboard for turning daily hockey data, live prop markets, engine picks, and grader feedback into one mobile-first view.

This repo is the GitHub Pages frontend for the NHL system. The engine writes data to Google Sheets, the grader closes the loop after games, and `index.html` + `app.js` + `styles.css` read the workbook through public Sheets CSV endpoints.

## What It Does

### Mobile Streaks fix (2026-11-12)

- Fixed mismatched filter tags that could nest the Streaks cards inside the horizontally scrolling filter row.
- Filters now use real buttons with selected-state accessibility; long player and matchup details wrap without pushing the streak count offscreen.
- Frontend-only change: deploy GitHub Pages and refresh the phone. No engine run or API credits required.

- Shows skater and goalie context for tonight's slate: game logs, home/away splits, starter status, opponent context, props, and engine picks.
- Supports both skater and goalie workflows, including save props, shots, hits, points, and related boards.
- Surfaces best bets, smart slips, streaks, due spots, props, Stats, and Game Entry views.
- Displays Pick Performance analytics so confidence tiers, prop types, leans, CLV buckets, and ROI can be judged from graded history.
- Surfaces multi-book best-price routing when the engine has current prop data.

## How It Works

1. `NHLEngine5-4.py` pulls NHL schedule data, player logs, goalie context, live props, and Gemini picks.
2. The engine writes dashboard tabs to the NHL Google Sheet.
3. `index.html` loads those tabs through Google Sheets CSV endpoints.
4. `NHLGrader5-4.py` grades completed picks and writes `HIT`, `ACTUAL_STAT`, and `RESULT` back to `Daily_Picks`.
5. Pick Performance turns that graded history into the Stats tab.

## Key Tabs

- **Dash**: selected-player or goalie context, matchup, props, splits, and logs.
- **Log**: game-log focused view.
- **Picks**: Engine Picks, Historical Signals, Slips, streaks, due spots, props, and parlay helpers.
- **Stats**: captured-price returns, hit rate, and breakdowns by market, side, book and confidence.
- **Game Builder**: editable single-game selections and saved entries.
- **Info**: method notes and glossary.

## Run Mode

NHL is automated through GitHub Actions. The engine runs during the day, and the grader runs after games to update the feedback loop.

## Data Sources

- Google Sheets workbook: `1OpER7aRmMFWyxMONdg_LqiyQ47cA3dWRSR8UEQH8FIM`
- NHL API
- The Odds API
- Gemini output from the engine

## Current Experiments

- Pick Performance driven prompt tuning.
- Multi-book best-price routing.
- NHL UNDER monitoring after early Pick Performance showed a stronger UNDER signal.
- Game Entry, a fast single-game entry builder.

## Important Notes

- Keep the dashboard file named `index.html`; GitHub Pages depends on it.
- No private API keys live in this repo or in the HTML.
- Public Sheet IDs are identifiers, not secrets.
- This is a personal research tool, not betting advice.


## October 2026 refresh

The frontend now follows NFLDesktop's workspace layout: compact navigation,
a daily matchup strip, a player-analysis hero, responsive research cards, and
shared theme colors. It retains NHL's skater/goalie, picks, logs, performance,
and game-builder calculations. Sample averages describe the selected season and game type;
they are not a new-season projection model.

While visible, the page checks Sheets every five minutes and when returning
after five minutes away. Refresh preserves the player, metric, line, and tab;
a failed refresh retains the previous data and shows a notice.

The engine writes a `Slate_Status` tab with `SLATE_DATE`, `GAME_COUNT`,
`LAST_UPDATED`, `STATUS`, and (for ready slates) `PROP_COUNT`. A verified off day
publishes `NO_GAMES` and exits before odds/AI requests. An unverified schedule
fails without claiming there are no games. Empty current props are hidden even
if Sheets still contains a prior market snapshot. Current player rows include
`COMMENCE_TIME` and `SLATE_DATE`; schedule and odds dates use America/New_York.

Daily GitHub Actions schedules are restored in the workflow files:

- Engine: 05:45, 15:00, 19:00, and 22:30 UTC.
- Grader: 06:00 and 10:00 UTC.

UTC schedules shift by one local hour when daylight saving time changes.
These schedules take effect after the workflow changes reach the default branch.
The frontend and engine should be published together; until an updated engine
run, the frontend uses existing row timestamps to identify older data.

### Local validation

```sh
node --check app.js
node tests/dashboard.cjs
python3 tests/test_daily_dates.py
```

These checks use fixtures and isolated engine helpers: they do not spend API
credits or write to Sheets. A complete authenticated engine/grader run still
requires the existing GitHub repository secrets.

## NHL research expansion

The daily workspace now includes:

- **Dash:** current/prior regular-season and current-playoff samples, recent-game windows, over/under charts, home/away averages, ice time, goalie context and back-to-back status.
- **Picks → Tonight’s Shortlist:** open engine selections and their captured prices in published order. Saved picks from the current board appear here.
- **Picks → Historical Signals:** wider market history with sample and market filters, positive price gaps, and the full saved tray. At least three measured games are required. Historical returns are observations, not forecasts.
- **Lookup:** search all players in the loaded logs, including players off tonight’s slate.
- **Leaders:** daily skater/goalie results and the pick ledger. Same-day records require a final schedule state. Coverage is limited to collected logs.
- **Game Builder:** editable selections, captured book/price, overlap warnings, start-time locks, and locally saved entries. It does not calculate a combined same-game price.
- **Stats:** units and ROI from each pick’s captured odds, with market, side, book and confidence breakdowns. Unpriced legacy picks are excluded from returns; pushes return the stake and DNPs are excluded.

`research.js` supplies these views alongside `app.js`. `nhl_research.py` contains shared season and pricing helpers for the engine and grader; publish both new files with the existing files.

The engine tags logs with season/game type, separates current and prior samples, retains new players with no current games, and captures the exact matching pick line, side, book and odds. Legacy goalie records are tagged only when matched to authoritative API logs; unknown records remain available under All loaded history. The grader retains legacy flat-price metrics for existing consumers and adds captured-price metrics.

Line assignments and power-play units display “Not provided” unless the data source supplies them. A roster appearance does not establish a confirmed starting goalie. Quotes are daily snapshots, not live sportsbook feeds. Saved trays and entries stay in this browser’s local storage and do not sync across devices.

Publish the frontend, engine, grader and helpers together. New fields and priced pick history begin with subsequent engine/grader runs; old unpriced history is not retroactively assigned prices.

Additional fixture validation:

```sh
node --check research.js
node tests/dashboard.cjs
python3 -m unittest discover -s tests -p 'test_*.py'
python3 -m py_compile NHLEngine5-4.py NHLGrader5-4.py nhl_research.py
```
## November 2: Dashboard Team Logos

Daily slate matchups and player-analysis headers now display NHL-hosted team
logos beside the abbreviations. Missing images fall back to the retained text;
unknown teams display TBD. This is frontend-only: push and refresh the page,
with no engine rerun or Odds API usage required.
## Matchup start-time labels

Matchup time displays include the weekday and Eastern timezone, using existing
feed timestamps. This distinguishes games on different days without changing
sorting or model logic. Unavailable times are not invented. Push and refresh the
dashboard; no engine or grader run is required for this display update.

## NBA-aligned research layout

The active `rrAnalysis` view now ports the NBA research structure, not just its
styling: compact player identity and research line, a hockey-stat strip, equal
desktop columns with chart left and average cards right, H2H and home/away below
the chart, matchup context on the right, and markets in the next left grid cell.
Mobile stacks these panels.
The NHL schedule stays above research; existing fonts and theme colors remain.
Chart and averages are unboxed sections; only the individual average cards have
backgrounds. Desktop averages are one row: Season, L10, L5, Last (mobile: 2x2).
All loaded history labels its aggregate Sample rather than implying one season.
Two side-by-side split cards show H2H versus Season and Home versus Away mini
bars, with measured/game counts for each value. Missing values have no bar.
The player header uses a plain name and context without a research eyebrow.
Its small metric/direction label sits above the large numeric research line.
The stat strip follows the header directly; scope and lean controls sit in a
compact second controls row inside the chart section.

Range, Opponent and Venue filter the chart, outcome counts and game-log table.
Opponent/venue filtering happens before the recent-game limit. Averages and
splits use the full selected season/game-type scope, unaffected by chart filters.
The chart displays at most 20 games and explicitly labels truncation; outcomes
and the table use the full selected range. Counts distinguish scoped, matching,
selected and measured games. Missing metric values are excluded, not made zero;
save percentages retain three decimal places. H2H requires a verified current
opponent and uses only loaded records in the selected scope.

Missing-history views keep the same layout with a concise chart empty state.
Unclassified games remain available only under All loaded history; no unknown
history is reclassified as current-season regular-season data. Missing markets,
line assignments and goalie confirmations retain their existing safeguards.
This is frontend-only: deploy and refresh; no engine run or API credits required.

Validation commands (offline fixtures; no Sheet writes):

```sh
node --check app.js
node --check research.js
node tests/dashboard.cjs
node tests/research_layout.cjs
node tests/test_comparison_dashboard.cjs
python3 -m unittest discover -s tests -p 'test_*.py'
```

For static rendered browser QA, run `NHL_RESEARCH_PREVIEW=1 node tests/research_layout.cjs`.
It exports `/tmp/nhl-research-preview.html` (12 synthetic logs, known BOS/NYR
matchup) and `/tmp/nhl-research-empty-preview.html` (unclassified history), with
the stylesheet inline. These are labeled synthetic fixtures, not real statistics
or prices. Controls are static in the exports; their behavior is tested in the
VM harness. Desktop/mobile browser visual verification remains a separate step.

### Selection safety (November 30)

New selections require an exact player/market/line match with valid captured
odds, a current roster identity and a verified future game start. The same gate
runs before diversity caps and immediately before publication. Missing lines
are never replaced by averages or another market's line. All new selections
are labeled LEAN.
There is no required pick count, star quota, goalie quota or under quota.
Historical market win-rate claims no longer steer the prompt.

The engine now evaluates every supported quoted market without Gemini. The
`nhl-market-prior-research-v1` baseline uses same-season, same-game-type history
strictly before the slate date, excluding missing values and duplicate dates.
Both reference prices are required. Twenty no-vig market-prior observations
shrink the historical clear rate; at least five decisive games are required.
Estimated return uses the captured side price and includes pushes as zero profit.
Only positive estimated returns qualify. These are explicit initial research
rules, not tuned thresholds or validated probabilities.

Candidates sort by estimated return, sample count, then stable market identity.
The existing maximums (three per market, ten total) apply afterward, with no
minimum number of picks. `nhl-numeric-ranked-cap-v1` and numeric estimates are
saved with selections and pre-cap audit artifacts. Missing Gemini credentials
or AI outages cannot affect selection.

Tonight's Shortlist, Slips and Engine Picks use the same open rows from
`Picks_Current` matched to `Slate_Status`. The engine's rank, side, line, book
and price stay together. Slips combine distinct players, at most two per team,
without filling gaps from other markets. Historical Signals contains the wider
market-history filters, historical price gaps and the full saved tray.

H2H and role prediction weights are unchanged. Injury effects, line assignments,
power-play roles and confirmed goalie starts are not modeled. No legacy picks or
grades are rewritten. Offline regression: `python3 -m unittest discover -s tests -p 'test_market_eligibility.py'`.
Run `python3 -m unittest discover -s tests -p 'test_numeric_ranking.py'` for
numerical ordering, price/side symmetry, push handling, missing history, caps,
date isolation, and the engine selection block without network or AI calls.

### Lower workload protection (November 30)

Numerical candidates now carry `WORKLOAD_STATUS` and a specific reason.
Only stable-workload unders may pass the ranking caps. Changing or unknown
unders remain `RESEARCH_ONLY` in `Under_Research` and candidate audit artifacts;
they are not written as new Daily_Picks or included in publication receipts.
The research tab is cleared when empty. Existing grades are not changed.

The dashboard shows a collapsible list of withheld lower markets. Ranked picks,
historical signals, market suggestions, and entry additions reject those
lowers. Saved entries are rechecked against current workload evidence and
labeled research-only when no longer eligible. No automatic flip to OVER occurs.

`workload-stability-v2` compares the last three same-season, same-game-type
pregame appearances with five to ten earlier games. A minutes difference of
at least 2 minutes or 15% triggers review, as do team, line, power-play unit,
starter-role changes, returning/restricted players, and new teammate absences.
Missing assignments or measurements remain unknown, never inferred from points.
These are conservative review rules, not validated prediction adjustments.

Verified context contract: `LINEUP_VERIFIED`, `LINEUP_DATE`, timezone-aware
`LINEUP_CHECKED_AT`, `LINEUP_SOURCE`, `TEAMMATE_CONTEXT_VERIFIED`, and
`TEAMMATE_ABSENCES`. Skaters need explicit current and historical `LINE` and
`PP_UNIT` (use NONE for a verified non-PP assignment); goalies need explicit
current and historical `STARTER_STATUS`. Context expires after six hours.
`nhl_roles.py` connects SportsDataIO's documented LinesBySeason, Players and
StartingGoaltendersByDate endpoints. It needs a licensed, non-scrambled NHL
subscription; no account was purchased or activated. Daily Faceoff blocked
the automated access check and is not scraped or bypassed.

To activate, add the GitHub Actions secret `SPORTSDATAIO_NHL_KEY` and repository
variable `SPORTSDATAIO_NHL_LIVE=true` only after verifying that the plan includes
those three feeds with real data. Never put the key in code, a Sheet or chat.
Requests use an authentication header, fixed provider URLs and bounded timeouts;
error logs exclude credentials. Missing keys, unconfirmed live access, failed
requests or incomplete fields fail closed. BALLDONTLIE is not wired: its
documented projected-lineup response does not supply the PP assignments needed
by this policy. Provider documentation:
https://sportsdata.io/developers/api-documentation/nhl
https://sportsdata.io/developers/data-dictionary/nhl

Skater roles are labeled DEPTH_CHART, not confirmed game lineups. The source
does not expose a line update timestamp, so OBSERVED_AT means retrieval time,
not source confirmation time. Goalies require explicit starter confirmation;
depth-chart ordering is never used as proof. Missing PP coverage is unknown,
not NONE. Only a complete two-unit PP list establishes a non-PP assignment.

Each run retains pregame observations in `Role_History` for 90 days and
publishes `Role_Feed_Status`, including activation and coverage warnings.
Failed history reads do not overwrite saved records. Historical roles join
only on player, team and game date. Today's assignments are never backfilled
onto old games. NHL needs at least eight captured, comparable appearances to
establish a baseline; adding a key does not instantly unlock every lower.

A long-term absence no longer automatically blocks a player when the most
recent eight or more consecutive games share today's role, PP unit and sourced
teammate availability, and measured ice time is stable. The comparison stops
at the first mismatch or missing record. New absences, returns, uncertainty
or workload changes still block lowers. `WORKLOAD_BASELINE_SINCE` records this
stretch (up to 13 games); engine and dashboard market rankings use it instead
of mixing in older roles. Historical results, charts and H2H remain unchanged.

### Live selection quality (December 16)

`nhl-live-workload-quality-v3` replaces `nhl-numeric-workload-gated-v2` for
new selections only. It does not change modeled probabilities or grades.
The engine applies the checks before the existing per-market and overall caps:

- Both sides require eight or more same-team games with measured ice time in
  the workload window (last three versus five to ten earlier games). Missing
  minutes, conflicting records or a changing workload mean research only.
  The existing RETURNING screen is a production-dip proxy, not injury news.
- Ordinary overs may pass with an unknown current lineup if those checks pass.
  Lowers still require fresh, verified stable context. Power-play point overs
  also require that verification and a PP1 or PP2 assignment. Without verified
  assignments they stay off the board. Saves require a confirmed starter.
- No automatic reversals or minimum pick count. The free role feed and both
  shots-on-goal studies stay observation only. Held candidates retain their
  reason in the pre-cap audit artifact, not the first-selection grading ledger.

Run the **engine** after deploy to populate the new roster checks for the
dashboard shortlist and entry builder. Check the `Quality holds` counts in
the engine log and `SELECTION_POLICY` on nonempty `Picks_Current` rows.
Judge results prospectively; historical splits motivated these checks and
are not an independent test.

Run `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_*.py'`
and `node --test tests/*.cjs`. Workload, adapter, ranking and UI tests cover
changed/unknown/stable roles, stale proof, missing samples, teammates and no-flip behavior.

### Did the quality checks help?

Run the engine before the games, then the grader after final scores. This
study starts with the first successful capture after deployment. No historical
replay is counted. It never writes to the picks, publication or ranking tabs.

- `Quality_Captures`: pregame observations recorded after board readback.
  PUBLISHED is the actual board. PRIOR_RULES replays the previous workload
  filter (stable lowers only), with the same prices and limits of three per
  market and ten total. Both use today's identity-safe candidate pool.
  HELD contains all research-only candidates, including previously blocked
  lowers. A ranking cutoff by itself is not a quality rejection.
- `Quality_Results`: final stat, outcome and one-unit net return at each
  group's first line and price per game/player/market/side. Reruns do not
  add stakes. A held player can later qualify, and each group keeps its own
  first observation. IMPACT shows membership across runs: BOTH_BOARDS,
  REMOVED (prior only), ADDED (published only), or OFF_BOTH. Don't add
  groups together. Unverified results remain pending.
- `Quality_Summary`: start with COMPLETE_SLATES. Only past Eastern slates
  with at least one board selection and no pending results on either board
  count. NET_DELTA_UNITS and ROI_DELTA_PP are published minus prior rules;
  positive means the change did better, not necessarily that it earned a
  profit. Net includes the effect of fewer selections. ROI is net divided
  by settled stakes, blank with no stakes. Pushes return the stake; DNPs
  don't count. Hit rate uses wins and losses only. ALL and breakdowns by
  impact, slate, market/side and hold reason also show incomplete data.

The groups overlap and same-game results are correlated. Check sample sizes,
pending counts and CHECKED_AT before drawing conclusions. Capture or grading
failures emit workflow warnings without affecting normal publication.

## Free NHL Role Observations (December 1)

`nhl_free_roles.py` reads NHL.com's official
[game preview index](https://www.nhl.com/news/topic/game-previews/) and dated
matchup reports. It needs no subscription or API key. This is **observation
only**, not an alternative source of recommendation eligibility yet.

The engine runs the observer after pick publication, using the already-loaded
schedule and roster. It creates three separate Sheet tabs:

- `Free_Role_Status`: capture time, team coverage, identity matches, PP coverage and errors.
- `Free_Role_Coverage`: one row per team/report, with missing, stale, conflicting or late coverage identified.
- `Free_Role_Observations`: reported player names, exact roster matches, projected lines/pairs, scratches, injuries and suspensions.

Each run also saves `free-role-observations.json.gz` in the existing 90-day
Actions audit artifact. The Sheet tabs are current snapshots, not the retained
history; the per-run artifacts preserve observations for later comparison.
No full article text is saved, only structured observations, source URLs,
source publication/modification times, retrieval times and a content hash.
An off day or failed fetch clears obsolete current observations rather than
showing yesterday's rows as new. Archive/Sheet failures are logged separately
and cannot abort or change the production pick path.

Important boundaries:

- No observations are passed to `attach`, `Role_History`, workload assessment,
  ranking, entries, grading or publication receipts. The role-history loader
  also rejects `MODE=OBSERVATION_ONLY` rows if accidentally misrouted.
- Projected lines remain projected. Goalie listing order never confirms a
  starter. Being listed as injured does not establish a confirmed OUT status.
- PP units are extracted only from explicit unit headings and five-player
  lists. Missing units stay blank, not NONE; incomplete/conflicting coverage
  is flagged. Status-report prose is not used to invent roles or PP units.
- Names match exactly after case/accent/punctuation normalization within the
  scheduled team. Unknown and ambiguous names stay unresolved; no fuzzy
  matching or inferred IDs. Repeated names/sections are flagged.
- Report URL date and the two team sections must match one scheduled game.
  Source timestamps must not be in the future. Missing or older-than-36-hour
  timestamps are labeled stale. Collection after start is marked late, not
  backfilled as pregame evidence.
- Requests are limited to the official host, at most 16 dated reports plus
  the index, with timeouts and a 90-second request-start budget. Redirects,
  blocked pages and changed formats are reported, never bypassed.

Run a **read-only** check without Google credentials or engine/odds requests:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 nhl_free_roles.py --date 2026-12-01 --output /tmp/nhl-free-role-observations.json
```

The December 1 smoke check covered all 18 teams across 9 games: 455 listed
observations, 442 exact roster matches, 13 unresolved/conflicting records,
and zero explicitly reported PP assignments. These are extraction/coverage
counts, not verified lineup accuracy or evidence of a betting edge.

Review the source links, unresolved identities, projected roles, timing and
missing PP data across several slates before any proposed promotion. Compare
later ice-time records only as workload evidence, not proof that a projected
line was confirmed. There is **no automatic promotion switch**. Enabling the
free feed for recommendations requires a separate reviewed code change.
The paid connector remains optional/inactive; its `Role_Feed_Status` is
separate from these new free-feed tabs.

Identity matching now supports reviewed NHL-ID-bound aliases for Savoie,
Montembeault, Mahura, Ritchie and Kessel. Team membership and the canonical
roster name must still match. Known roster positions can distinguish namesakes
in projected skater groups; an ambiguous injury-list name remains unresolved.
Missing roster identities are not guessed, and all verification/recommendation
flags remain false. Identity resolution does not confirm the reported role.

New numerical selections write `CONSENSUS_COUNT=1`, `CONSENSUS_RUNS=1` and a
blank `CONSENSUS_TAG`: one deterministic selection pass, not multi-model
agreement. Existing historical selections are not backfilled or re-ranked.

### Daily free-role verification (observation only)

After the next engine run, `Free_Role_History` and
`Free_Role_Coverage_History` retain per-run observations for up to 90 days.
Late captures and missing-report coverage remain visible; they cannot replace
an earlier pregame snapshot. `Free_Role_Status.HISTORY_STATUS` reports whether
retention succeeded. A failed history read never triggers a replacement write.
This starts collecting on deployment: old overwritten snapshots are not
reconstructed or silently imported from the current tab.

The scheduled **NHL Grader** workflow also runs `nhl_role_verification.py`,
even if the grading step fails. It writes only these additional tabs:

- `Free_Role_Verification_Daily`: seven Eastern slate dates of coverage,
  earliest captured run's pregame availability, unique identities, exclusions,
  participation observations and unresolved actuals. No history means unknown,
  not a successful zero-game slate.
- `Free_Role_Verification`: earliest eligible pregame observation per
  game/team/player, source and content hash, official final-box-score ice time,
  and discrepancies such as an injury-listed player actually playing.
- `Free_Role_Verification_Status`: build timestamp and READY, WAITING_FOR_HISTORY
  or FAILED. READY means the report was built, not that the feed was validated.

The verifier queries at most 64 games per run with a 120-second request-start
budget. Failures, live games, missing players and incomplete box scores remain
explicitly unavailable; absence is never inferred to be DNP. Zero ice time is
reported separately. Duplicate capture identities fail closed. Reruns rebuild
the seven-day report without multiplying player samples; all original runs stay
in retained history. Source freshness and pregame timing are checked separately
from identity resolution. More detailed evidence remains in the engine's
existing 90-day audit artifacts.

**Limits:** source extraction still needs human review against the linked
report; matched IDs are not a source-accuracy score. Minutes measure workload,
not exact linemates, power-play units or goalie starter confirmation. These
checks are explicitly NOT_MEASURED, and ranking changes are NOT_SIMULATED.
No automatic promotion, ranking changes, grade changes, lower approvals or
production `Role_History` writes are performed. All output recommendation flags
remain false. A shadow-ranking experiment requires a separately specified
policy and frozen pregame prices/inputs; this report does not claim one exists.

After pushing: run the **NHL engine** once to begin retention, then run the
**NHL Grader** workflow to build the report (or let its morning schedule run).
Before games finish, actual workload will correctly remain pending/unavailable.
No additional secrets or subscriptions are required.

### Fixed December 3 SOG lower observation cohort

`nhl_sog_cohort_2026-12-03.json` freezes the 88 SOG lower research candidates
from the December 3 audit, including original lines, books, prices, workload
measurements and available role observations. It is NOT a published pick list.
All 88 remain included regardless of later outcomes or missing context. Role
captures after the quoted offer are labeled AFTER_QUOTE, not treated as inputs
available when that offer was recorded. Role/PP assignments remain unverified.

The NHL Grader workflow writes `SOG_Lower_Tracking` and `SOG_Lower_Summary`.
The tracker requires an official final game matching native game/player IDs,
team and start time. It compares final shots against the frozen line and shows
final minutes plus the change from the captured recent-minutes baseline.
Live games, missing stats and missing players stay pending; zero ice time is
not a winning under. There is no automatic recommendation promotion and no
tracking writes to Daily_Picks or the production role feed.

A separate guarded workflow step corrects only ACTUAL_STAT on the two reviewed
Jack Eichel SOG 2.5 rows for November 13 (game 2026020311), from 5 to 6.
It rechecks the official final box score, verifies the existing OVER win and
UNDER loss, saves before-images to `SOG_Correction_Audit`, rejects ledger drift,
and reads back the correction. HIT, RESULT, prices and publication evidence
are never edited by this step. It is idempotent; conflicting evidence stops
the correction for review without blocking normal grading. Check its workflow
step for errors even if the rest of the grader succeeds.

### Prospective multi-slate SOG role study

`nhl_sog_role_study.py` is an observation-only experiment, policy
`sog-role-study-v1-cutoff30`. It does not import the December 3 exploratory
cohort into its evaluation and never feeds rankings, grades or recommendations.

After normal publication and free-role collection, each engine run saves SOG
UNDER candidates from the existing positive-estimate research pool (including
both eligible and research-only candidates) in `SOG_Study_Captures`. Quotes
must be at most two hours old. Captures must occur at least 30 minutes before
the scheduled start. Per-run snapshots are retained for up to 90 days; retries
do not rewrite a snapshot. The latest qualifying saved snapshot is used once
per game/team/player. Multiple offers within a run use a deterministic
serialized-input tie-break, not the eventual outcome. This does not represent
every offered lower or an independently selected betting portfolio.

Two signals are frozen before outcomes are observed:

- **Projected promotion:** a lower-numbered forward line or defense pair than
  the latest sourced pregame projected assignment for a prior game on the same
  team, within 14 days. Forward/defense switches, missing/ambiguous IDs or roles,
  D4 and other nonstandard groups stay UNKNOWN. Current role captures must be
  no more than six hours old. A top-line label alone is not a promotion.
- **Minutes-only baseline:** recent mean minutes exceed the earlier mean by
  at least max(2 minutes, 15% of the earlier mean). Missing baselines stay unknown.

The target is final ice time exceeding the frozen recent mean by at least
max(2 minutes, 15% of that mean). This measures workload, not confirmation of
actual linemates or PP units. No goalie role, absence, or PP prediction is
inferred. Roles captured after the recorded quote are labeled AFTER_QUOTE;
prices are historical captured offers, not guaranteed executable at signal time.

The grader workflow builds `SOG_Study_Results`, `SOG_Study_Summary` and
`SOG_Study_Status`. Both predictors are compared on the same complete-case
sample, reporting true/false positives and negatives, precision, recall and
the baseline increase rate. Missing evidence, zero ice time and nonfinal games
are excluded from that comparison and counted separately. Per-candidate
shadow outcomes and equal-stake captured-price returns remain separate from
the predictive test. Overall return totals repeat on each signal's summary
row; do not add them together. Shared games and players create dependence.

At most 64 game requests are started within a 120-second request-start budget,
newest dates first. Previously measured final results for an identical frozen
capture can be reused on fetch failure/budget exhaustion; ACTUAL_REUSED and
ACTUAL_CHECKED_AT identify that explicitly. Missing final stats are not zeros.
`SOG_Study_Capture_Status` exposes skipped quotes and late captures. Failed
report builds are marked FAILED, not successful empty cohorts.

No automatic sample-size threshold enables recommendations. Review coverage,
multiple slates, false alarms and held-out results before any policy change.
After pushing, run the engine before the cutoff to start collecting; scheduled
graders then evaluate the saved cohorts. No additional secrets are required.
