import copy
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from nhl_sog_challenger import snapshots, report, quote_time, decision, side_units


class IceTests(unittest.TestCase):
    def test_engine_timestamp_format(self):
        self.assertEqual(quote_time('2026-12-09 02:59 PM EST').hour, 14)
        self.assertIsNone(quote_time('2026-12-09 02:59 PM EDT'))

    def data(self):
        now = datetime(2026, 12, 9, 20, tzinfo=timezone.utc)
        props = [dict(PLAYER_NAME='Test Player', METRIC='SOG', DK_LINE=2.5, OVER_ODDS=-110,
                      UNDER_ODDS=-110, BOOK='test', LAST_UPDATED='2026-12-09T19:59:00Z')]
        roster = [dict(player_id=123, player_name='Test Player', team_abbr='BOS', player_type='skater')]
        logs = [dict(player_id=123, player_name='Test Player', team_abbr='BOS', SOG=3, TOI='20:00',
                     game_date=f'2026-12-{d:02}', SEASON_ID='20262027', GAME_TYPE=2) for d in range(1, 9)]
        schedule = [dict(GAME_ID='1', GAME_DATE='2026-12-09', HOME='BOS', AWAY='NYR', COMMENCE_TIME='2026-12-10T00:00:00Z')]
        return props, roster, logs, schedule, now, '20262027'

    def capture(self):
        with patch('nhl_sog_challenger.workload_context', return_value={'WORKLOAD_STATUS': 'CHANGING'}):
            return snapshots(*self.data())[0]

    def test_math_and_no_mutation(self):
        args = self.data(); old = copy.deepcopy(args)
        with patch('nhl_sog_challenger.workload_context', return_value={'WORKLOAD_STATUS': 'STABLE'}):
            rows, skipped = snapshots(*args)
        p = json.loads(rows[0]['INPUTS_JSON'])
        self.assertEqual(args, old)
        self.assertEqual(skipped, {})
        self.assertEqual(p['expected_min'], 20)
        self.assertEqual(p['expected_sog'], 3)
        self.assertEqual(p['base'], p['shadow'])

    def test_fail_closed(self):
        for field, value in [('LAST_UPDATED', '2026-12-09T21:00:00Z'), ('OVER_ODDS', 0), ('LAST_UPDATED', '2026-12-09T19:59:00')]:
            args = self.data(); args[0][0][field] = value
            self.assertEqual(snapshots(*args)[0], [])
        args = self.data(); args[1].append(dict(args[1][0]))
        self.assertEqual(snapshots(*args)[0], [])
        args = self.data(); args[3][0]['COMMENCE_TIME'] = '2026-12-09T20:29:00Z'
        self.assertEqual(snapshots(*args)[0], [])

    def test_future_logs_excluded(self):
        args = self.data()
        args[2][:] = args[2][:4]+[dict(args[2][0], game_date='2026-12-09')]
        self.assertEqual(snapshots(*args)[0], [])

    def test_report_groups_dedup_and_push(self):
        rows = self.capture(); later = dict(rows[0], CAPTURED_AT='2026-12-09T21:00:00+00:00')
        now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        measured = dict(ACTUAL_STATUS='PLAYED', FINAL_SOG=3, FINAL_TOI_MIN=22, SHADOW_RESULT='OVER')
        with patch('nhl_sog_challenger.result_for', return_value=measured):
            results, summary = report([later]+rows, now, lambda gid: {})
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['CAPTURED_AT'], rows[0]['CAPTURED_AT'])
        self.assertAlmostEqual(results[0]['SHADOW_NET_UNITS'], 100/110)
        changing = next(r for r in summary if r['WORKLOAD']=='CHANGING' and r['GROUP']=='SHADOW_SELECTED')
        self.assertEqual(changing['SETTLED'], 1)
        self.assertEqual(changing['TOI_MAE'], 2)
        stable = next(r for r in summary if r['WORKLOAD']=='STABLE' and r['GROUP']=='SHADOW_SELECTED')
        self.assertEqual(stable['ROI_PCT'], '')
        measured['SHADOW_RESULT'] = 'PUSH'
        with patch('nhl_sog_challenger.result_for', return_value=measured):
            self.assertEqual(report(rows, now, lambda gid: {})[0][0]['SHADOW_NET_UNITS'], 0)

    def test_missing_box_does_not_lose(self):
        results, _ = report(self.capture(), datetime(2026, 12, 10, 12, tzinfo=timezone.utc), lambda gid: None)
        self.assertEqual(results[0]['SHADOW_NET_UNITS'], '')

    def test_decisions_and_side_prices(self):
        self.assertEqual(decision({'OVER': {'ev': -1}, 'UNDER': {'ev': 0}})[0], 'PASS')
        self.assertEqual(decision({'OVER': {'ev': 3}, 'UNDER': {'ev': 3}})[0], 'PASS')
        self.assertEqual(decision({'OVER': {'ev': 2}, 'UNDER': {'ev': 5}})[0], 'UNDER')
        self.assertEqual(side_units('UNDER', 'UNDER', 140), 1.4)
        self.assertEqual(side_units('OVER', 'UNDER', 140), -1)
        self.assertEqual(side_units('PUSH', 'UNDER', -125), 0)
        self.assertEqual(side_units('UNDER', 'PASS', 140), '')

    def test_robertson_uses_same_rules_and_lower_price(self):
        args = self.data(); args[0][0].update(PLAYER_NAME='Jason Robertson', BEST_UNDER_ODDS=140, BEST_UNDER_BOOK='lower-book')
        args[1][0]['player_name'] = 'Jason Robertson'
        for row in args[2]:
            row.update(player_name='Jason Robertson', SOG=1)
        with patch('nhl_sog_challenger.workload_context', return_value={'WORKLOAD_STATUS': 'UNKNOWN'}):
            rows, _ = snapshots(*args)
        payload = json.loads(rows[0]['INPUTS_JSON'])
        self.assertEqual(payload['shadow_decision'], 'UNDER')
        self.assertEqual(payload['prices']['UNDER']['PICK_BOOK'], 'lower-book')
        measured = dict(ACTUAL_STATUS='PLAYED', FINAL_SOG=1, FINAL_TOI_MIN=20, SHADOW_RESULT='UNDER')
        with patch('nhl_sog_challenger.result_for', return_value=measured):
            results, summary = report(rows, datetime(2026,12,10,12,tzinfo=timezone.utc), lambda gid: {})
        self.assertEqual(results[0]['SHADOW_NET_UNITS'], 1.4)
        self.assertEqual(results[0]['OVER_NET_UNITS'], -1)
        self.assertFalse(results[0]['RECOMMENDATION_ALLOWED'])

    def test_pass_has_no_stake_or_return_and_old_policy_excluded(self):
        args = self.data()
        for i, row in enumerate(args[2]):
            row['SOG'] = 1 if i%2 else 4
        with patch('nhl_sog_challenger.workload_context', return_value={}):
            rows, _ = snapshots(*args)
        self.assertEqual(json.loads(rows[0]['INPUTS_JSON'])['shadow_decision'], 'PASS')
        measured = dict(ACTUAL_STATUS='PLAYED', FINAL_SOG=1, FINAL_TOI_MIN=20, SHADOW_RESULT='UNDER')
        old = dict(rows[0], POLICY='nhl-sog-ice-shadow-v1')
        with patch('nhl_sog_challenger.result_for', return_value=measured):
            results, summary = report(rows+[old], datetime(2026,12,10,12,tzinfo=timezone.utc), lambda gid: {})
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['SHADOW_NET_UNITS'], '')
        group = next(r for r in summary if r['WORKLOAD']=='ALL' and r['GROUP']=='SHADOW_PASS')
        self.assertEqual(group['OBSERVED'], 1)
        self.assertEqual(group['SETTLED'], 0)
        self.assertEqual(group['ROI_PCT'], '')


if __name__ == '__main__':
    unittest.main()
