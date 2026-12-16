import unittest
from datetime import datetime, timezone
from nhl_research import eligible_market_picks


class MarketEligibilityTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 30, 15, tzinfo=timezone.utc)
        self.roster = [{'player_name': 'Example', 'team_abbr': 'BOS',
                        'opp_abbr_tonight': 'NYR', 'player_type': 'skater'}]
        self.props = [{'PLAYER_NAME': 'Example', 'METRIC': 'SOG', 'DK_LINE': 2.5,
                       'BOOK': 'draftkings', 'OVER_ODDS': -110, 'UNDER_ODDS': -110,
                       'QUOTE_TIME': self.now.isoformat()}]
        self.pick = {'player': 'Example', 'prop_type': 'SOG', 'line': 2.5,
                     'lean': 'OVER', 'confidence': 'SMASH', 'team': 'FAKE'}
        self.starts = {'BOS': '2026-11-30T23:00:00Z'}

    def select(self, picks=None):
        return eligible_market_picks(picks or [self.pick], self.props,
                                     self.roster, self.starts, self.now)

    def test_valid_market_uses_roster_and_no_ai_confidence(self):
        result = self.select()[0]
        self.assertEqual(result['team'], 'BOS')
        self.assertEqual(result['confidence'], 'LEAN')
        self.assertEqual(result['PICK_ODDS'], -110)
        self.assertEqual(len(self.select([self.pick, self.pick])), 1)

    def test_missing_invented_and_nonfinite_lines_rejected(self):
        for line in [None, '', 3.5, float('nan'), float('inf')]:
            self.pick['line'] = line
            self.assertEqual(self.select(), [])

    def test_unknown_late_and_naive_starts_rejected(self):
        for start in ['', '2026-11-30T14:00:00Z', '2026-11-30T23:00:00']:
            self.starts['BOS'] = start
            self.assertEqual(self.select(), [])

    def test_missing_price_unknown_player_invalid_side(self):
        self.props[0]['OVER_ODDS'] = None
        self.assertEqual(self.select(), [])
        self.pick['lean'] = 'UNDER'
        self.assertEqual(len(self.select()), 1)
        self.pick['player'] = 'Invented'
        self.assertEqual(self.select(), [])

    def test_invalid_side_and_wrong_player_type_rejected(self):
        self.pick['lean'] = 'MAYBE'
        self.assertEqual(self.select(), [])
        self.pick['lean'] = 'OVER'
        self.roster[0]['player_type'] = 'goalie'
        self.assertEqual(self.select(), [])

    def test_engine_gates_before_caps_and_does_not_fill_missing_lines(self):
        from pathlib import Path
        source = Path('NHLEngine5-4.py').read_text()
        gate = source.index('candidates = rank_market_candidates(')
        self.assertLess(gate, source.index('selected = cap_ranked_candidates(', gate))
        self.assertNotIn('client.models.generate_content(', source)
        self.assertNotIn('Filled null line', source)
        self.assertNotIn('Return EXACTLY 10', source)
        self.assertNotIn('otherwise use L5 average', source)


if __name__ == '__main__':
    unittest.main()
