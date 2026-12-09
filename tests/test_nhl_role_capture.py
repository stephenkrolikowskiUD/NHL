import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch

from nhl_role_capture import upcoming, run
from nhl_role_verification import review_flags


class CaptureTests(unittest.TestCase):
    def test_window_boundaries(self):
        now = datetime(2026, 12, 9, 22, tzinfo=timezone.utc)
        rows = [{'COMMENCE_TIME': (now+timedelta(minutes=m)).isoformat(), 'n': m}
                for m in (-10, 0, 29, 30, 90, 180, 181)]
        self.assertEqual([r['n'] for r in upcoming(rows, now)], [30, 90, 180])

    def test_no_games_does_not_collect_or_clear_history(self):
        now = datetime(2026, 12, 9, 22, tzinfo=timezone.utc)
        with patch('nhl_role_capture.write_rows') as write:
            def observer(*args):
                self.fail('Must not collect when no games are in window')
            result = run(None, now, lambda url: {'gameWeek': [{'date': '2026-12-09', 'games': []}]}, observer)
            self.assertEqual(result['STATUS'], 'NO_GAMES_IN_WINDOW')
            self.assertEqual(write.call_args.args[1], 'Free_Role_Capture_Status')

    def test_late_update_cannot_resolve_pregame_flag(self):
        row = dict(OBSERVATION_ID='x', DATE='2026-12-09', GAME_ID='1', TEAM='NYR', PLAYER_ID='2',
                   OBSERVED_AT='2026-12-09T20:00:00Z', GAME_START='2026-12-10T00:00:00Z',
                   AVAILABILITY_CHECK='REPORTED_ABSENCE_PLAYED_REVIEW')
        active = dict(row, MODE='OBSERVATION_ONLY', MATCH_STATUS='MATCHED',
                      SOURCE_UPDATED_AT='2026-12-09T20:00:00Z', AVAILABILITY='PROJECTED_ACTIVE',
                      OBSERVED_AT='2026-12-10T01:00:00Z')
        self.assertEqual(review_flags([row], [active])[0]['REVIEW_STATUS'], 'ACTIVE_UPDATE_ONLY_AFTER_START')
        active['OBSERVED_AT'] = '2026-12-09T23:00:00Z'
        self.assertEqual(review_flags([row], [active])[0]['REVIEW_STATUS'], 'LATER_PREGAME_ACTIVE')
        self.assertEqual(row['OBSERVED_AT'], '2026-12-09T20:00:00Z')


if __name__ == '__main__':
    unittest.main()
