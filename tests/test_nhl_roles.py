import unittest
from datetime import datetime, timezone
from nhl_roles import fetch_roles, parse_roles


class NHLRoleFeedTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 30, 15, tzinfo=timezone.utc)
        self.players = [dict(PlayerID=i, FirstName='Player', LastName=str(i), Team='BOS', InjuryStatus=None)
                        for i in range(1, 21)]
        self.players[-1]['InjuryStatus'] = 'Out'
        self.ev = [dict(PlayerID=i, Name=f'Player {i}', Position='C', LineNumber=1+(i-1)//3)
                   for i in range(1,13)]
        self.pp = [dict(PlayerID=i, LineNumber=1 if i < 6 else 2) for i in range(1,11)]
        self.lines = [dict(Key='BOS', EvenStrengthLines=self.ev, PowerPlayLines=self.pp)]
        self.starts = {'BOS':'2026-11-30T23:00:00Z'}

    def parse(self, goalies=None):
        return parse_roles(self.lines, self.players, goalies or [], '2026-11-30',
                           self.now, self.starts, 'fixture')

    def test_line_pp_non_pp_absences_and_depth_chart_label(self):
        rows = self.parse()
        self.assertEqual(len(rows), 12)
        self.assertEqual(rows[0]['ROLE'], 'F1')
        self.assertEqual(rows[0]['PP_UNIT'], '1')
        self.assertEqual(rows[-1]['PP_UNIT'], 'NONE')
        self.assertEqual(rows[0]['CONFIDENCE'], 'DEPTH_CHART')
        self.assertEqual(rows[0]['ABSENCES'], '["Player 20"]')
        self.assertTrue(rows[0]['CONTEXT_VERIFIED'])

    def test_incomplete_pp_and_injury_coverage_not_assumed_healthy(self):
        self.lines[0]['PowerPlayLines'] = []
        self.players[0].pop('InjuryStatus')
        rows = self.parse()
        self.assertEqual(rows[-1]['PP_UNIT'], '')
        self.assertFalse(rows[0]['CONTEXT_VERIFIED'])
        self.players[0]['InjuryStatus'] = 'Questionable'
        self.assertTrue(self.parse()[0]['UNCERTAIN'])
        self.assertFalse(self.parse()[0]['ROLE_VERIFIED'])

    def test_goalie_depth_order_is_not_start_confirmation(self):
        game = dict(Day='2026-11-30T00:00:00', Status='Scheduled', HomeTeam='BOS',
                    HomeGoaltender=dict(PlayerID=15, FirstName='Player', LastName='15', Confirmed=False))
        self.assertFalse(self.parse([game])[-1]['ROLE_VERIFIED'])
        game['HomeGoaltender']['Confirmed'] = True
        self.assertTrue(self.parse([game])[-1]['ROLE_VERIFIED'])
        self.starts['BOS'] = self.now.isoformat()
        self.assertEqual(self.parse([game]), [])

    def test_no_key_no_trial_and_key_never_in_url_or_errors(self):
        def forbidden(*args, **kwargs):
            self.fail('Network should not be used without live configuration')
        self.assertEqual(fetch_roles('2026-11-30', self.now, self.starts, '20262027', forbidden, {})[0], [])
        self.assertEqual(fetch_roles('2026-11-30', self.now, self.starts, '20262027', forbidden,
                                     {'SPORTSDATAIO_NHL_KEY':'secret'})[0], [])
        calls = []
        payloads = [self.lines, self.players, []]
        class Response:
            def __init__(self, payload): self.payload = payload
            def raise_for_status(self): pass
            def json(self): return self.payload
        def get(url, **kwargs):
            self.assertNotIn('secret', url)
            self.assertEqual(kwargs['headers']['Ocp-Apim-Subscription-Key'], 'secret')
            calls.append(url)
            return Response(payloads[len(calls)-1])
        rows, errors = fetch_roles('2026-11-30', self.now, self.starts, '20262027', get,
                                   {'SPORTSDATAIO_NHL_KEY':'secret', 'SPORTSDATAIO_NHL_LIVE':'true'})
        self.assertEqual(len(rows), 12)
        self.assertEqual(errors, [])
        self.assertTrue(calls[0].endswith('/2027'))

    def test_saved_feed_context_scopes_the_numeric_estimate_to_new_role(self):
        from role_history import attach, retain
        from nhl_research import rank_market_candidates
        current = self.parse()
        history, logs = [], []
        for d in range(1,14):
            day = f'2026-11-{d:02}'
            for r in current:
                history.append({**r, 'ROLE_DATE':day, 'OBSERVED_AT':day+'T21:00:00+00:00',
                                'GAME_START':day+'T23:00:00+00:00', 'VALID_UNTIL':day+'T23:00:00+00:00',
                                'ROLE':'F2' if d < 6 else r['ROLE']})
            logs.append(dict(player_name='Player 1', team_abbr='BOS', game_date=day,
                             SEASON_ID='20262027', GAME_TYPE=2, TOI='20:00', SOG=0 if d < 6 else 4))
        records = retain(history, current, self.now)
        roster, logs = attach([dict(player_name='Player 1', team_abbr='BOS', player_type='skater')],
                              logs, records, '2026-11-30', 'NHL')
        props = [dict(PLAYER_NAME='Player 1', METRIC='SOG', DK_LINE=2.5, OVER_ODDS=-110,
                      UNDER_ODDS=-110, BOOK='draftkings', QUOTE_TIME=self.now.isoformat())]
        rows = rank_market_candidates(props, roster, logs, self.starts, self.now, '20262027')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['WORKLOAD_STATUS'], 'STABLE')
        self.assertEqual(rows[0]['MODEL_GAMES'], 8)
        self.assertEqual(rows[0]['WORKLOAD_BASELINE_SINCE'], '2026-11-06')
