# Later pregame role capture and 33-flag review

## Evidence reviewed December 9

Read-only review of the 33 December 3-7 absence/played flags in
Free_Role_Verification, their retained Free_Role_History observations, 22 official
NHL articles and 22 official final gamecenter box scores. No grades or picks changed.

- All 33 identities matched the final game, team and player ID with positive TOI.
- 20 flags had current article paragraph hashes identical to the retained capture;
  the articles explicitly listed those players as scratched or injured.
- 13 flags had changed article hashes. Current articles still explicitly list
  an absence for seven of those; six no longer do. A changed hash alone does not
  establish when an update occurred or prove what caused it.
- Overall, 27 current article sections still list the flagged absence.
- Five player-games have later retained PROJECTED_ACTIVE observations: Connor
  McMichael, Cam Lund, Kiefer Sherwood and Sam Dickinson on December 4, and Avery
  Hayes on December 6. All five active updates were captured AFTER puck drop.
- The other 28 have no retained active-status update. Brenden Dillon's current
  article no longer lists the absence, but no retained active capture establishes
  when it changed.

These are genuine source-versus-outcome discrepancies, not grounds to erase the
first capture. Source changes, late lineup decisions and remaining source errors
cannot be distinguished conclusively for every case. No line or PP verification
is claimed. Historical SOURCE_REVIEW fields are intentionally not relabeled as
manually verified or cleared.

## Capture changes

A standalone observer runs at :17 and :47 during UTC hours 16-23 and 00-03.
It collects only games 30-180 minutes from their scheduled start, based on fresh
official schedule and roster responses. This covers afternoon/evening windows
across Eastern daylight/standard time. GitHub scheduling delays can still miss
a window; actual capture time governs eligibility, never the scheduled job time.

The workflow shares the engine's writer lock to prevent overlapping history
read/merge/write operations. Existing engine schedule and numerical ranking code
are unchanged. No odds or model credentials are supplied to the observer.
No-game runs only update Free_Role_Capture_Status, preserving prior captures.
Window captures replace the current observer snapshot with that window's teams;
the retained history remains the full audit source.

This does NOT generate new SOG-study price snapshots or backdate new roles to old
quotes. The SOG study still captures on engine runs. Later observer history can
support verification and subsequent properly timed engine captures.

The grader adds Free_Role_Flag_Review with retained-history triage, distinguishing
later pregame active updates from updates observed only after start. Flags already
in this review tab survive the rolling seven-day verification window. Original
flags and official grades remain intact. This dated document preserves findings
for all 33 reviewed flags even if older rows leave the rolling report before deploy.

## Deployment check

Push, run NHL Pregame Role Observer during a qualifying window, then run the NHL
grader. Inspect Free_Role_Capture_Status, Free_Role_History and Free_Role_Flag_Review.
Everything remains OBSERVATION_ONLY; recommendation permission stays false.
