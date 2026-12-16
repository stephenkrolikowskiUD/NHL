from datetime import datetime, timedelta, timezone
import unittest
from nhl_research import eligible_market_picks, rank_market_candidates, cap_ranked_candidates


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

    def test_over_needs_measured_history_but_not_a_paid_feed(self):
        self.player.pop('LINEUP_VERIFIED')
        for log in self.logs:
            log['SOG'] = 4
        self.logs = self.logs[:8]
        row, = cap_ranked_candidates(self.candidates())
        self.assertEqual(row['WORKLOAD_STATUS'], 'UNKNOWN')
        self.assertIn('current role unverified', row['rationale'])
        self.logs[-1]['TOI'] = ''
        self.assertEqual(cap_ranked_candidates(self.candidates()), [])
        self.logs.pop()
        self.assertEqual(cap_ranked_candidates(self.candidates()), [])

    def test_changing_workload_holds_over_without_flipping_or_using_cap(self):
        for log in self.logs:
            log['SOG'] = 4
        eligible, = self.candidates()
        for log in self.logs[-3:]:
            log['TOI'] = '24:00'
        held, = self.candidates()
        self.assertEqual(held['lean'], 'OVER')
        self.assertEqual(held['RECOMMENDATION_STATUS'], 'RESEARCH_ONLY')
        self.assertEqual(held['MODEL_EV_PCT'], eligible['MODEL_EV_PCT'])
        self.assertEqual(eligible_market_picks([held], self.props, [self.player], self.starts, self.now), [])
        kept = cap_ranked_candidates([held, dict(eligible, rank=2, player='Other')])
        self.assertEqual([(r['player'], r['rank']) for r in kept], [('Other', 1)])

    def test_power_play_over_requires_verified_active_unit_through_publication(self):
        self.props[0].update(METRIC='PPP', DK_LINE=.5)
        for log in self.logs:
            log['PPP'] = 1
        self.player['LINEUP_VALID_UNTIL'] = (self.now + timedelta(minutes=5)).isoformat()
        picks = cap_ranked_candidates(self.candidates())
        self.assertEqual(len(picks), 1)
        self.assertEqual(eligible_market_picks(picks, self.props, [self.player], self.starts,
                                               self.now + timedelta(minutes=6)), [])
        self.player['PP_UNIT'] = 'NONE'
        for log in self.logs:
            log['PP_UNIT'] = 'NONE'
        self.assertEqual(self.candidates()[0]['WORKLOAD_STATUS'], 'STABLE')
        self.assertEqual(cap_ranked_candidates(self.candidates()), [])

    def test_goalie_saves_require_confirmed_start(self):
        self.player['player_type'] = 'goalie'
        self.props[0].update(METRIC='SV', DK_LINE=24.5)
        for log in self.logs:
            log.update(SV=28, TOI='60:00')
        for status in ('roster', 'projected', 'probable', ''):
            self.player['starter_status'] = status
            self.assertEqual(cap_ranked_candidates(self.candidates()), [])
        self.player['starter_status'] = 'confirmed'
        self.assertEqual(len(cap_ranked_candidates(self.candidates())), 1)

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
