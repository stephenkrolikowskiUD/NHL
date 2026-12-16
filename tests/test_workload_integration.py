from datetime import datetime, timezone
import unittest
from nhl_research import workload_context, rank_market_candidates, cap_ranked_candidates


class NHLWorkloadIntegration(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 30, 15, tzinfo=timezone.utc)
        self.player = dict(player_name='Example', team_abbr='BOS', player_type='skater',
                           LINE='1', PP_UNIT='1', LINEUP_DATE='2026-11-30',
                           LINEUP_CHECKED_AT=self.now.isoformat(), LINEUP_SOURCE='fixture',
                           LINEUP_VERIFIED=True, TEAMMATE_CONTEXT_VERIFIED=True)
        self.logs = [dict(player_name='Example', SEASON_ID='20262027', GAME_TYPE=2,
                         game_date=f'2026-11-{d:02}', TOI='20:00', team_abbr='BOS',
                         LINE='1', PP_UNIT='1', SOG=1) for d in range(1, 14)]
        self.props = [dict(PLAYER_NAME='Example', METRIC='SOG', DK_LINE=2.5, OVER_ODDS=-110,
                          UNDER_ODDS=-110, BOOK='fixture', QUOTE_TIME=self.now.isoformat())]
        self.starts = {'BOS':'2026-11-30T23:00:00Z'}

    def candidates(self):
        return rank_market_candidates(self.props, [self.player], self.logs, self.starts, self.now, '20262027')

    def test_stable_lower_is_eligible_but_line_promotion_is_research(self):
        self.assertEqual(len(cap_ranked_candidates(self.candidates())), 1)
        self.player['LINE'] = '2'
        rows = self.candidates()
        self.assertEqual(rows[0]['WORKLOAD_STATUS'], 'CHANGING')
        self.assertEqual(rows[0]['RECOMMENDATION_STATUS'], 'RESEARCH_ONLY')
        self.assertEqual(cap_ranked_candidates(rows), [])

    def test_unknown_teammates_and_pp_history_fail_closed(self):
        self.player.pop('TEAMMATE_CONTEXT_VERIFIED')
        self.assertEqual(self.candidates()[0]['WORKLOAD_STATUS'], 'UNKNOWN')
        self.setUp()
        self.logs[0].pop('PP_UNIT')
        self.assertEqual(self.candidates()[0]['WORKLOAD_STATUS'], 'UNKNOWN')

    def test_injury_and_ice_time_increase_do_not_create_an_over(self):
        self.player['TEAMMATE_ABSENCES'] = 'Star out'
        rows = self.candidates()
        self.assertEqual(rows[0]['lean'], 'UNDER')
        self.assertEqual(cap_ranked_candidates(rows), [])
        self.setUp()
        for r in self.logs[-3:]:
            r['TOI'] = '25:00'
        self.assertEqual(self.candidates()[0]['WORKLOAD_STATUS'], 'CHANGING')


if __name__ == '__main__':
    unittest.main()
