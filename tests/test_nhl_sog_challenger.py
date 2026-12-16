import copy
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from nhl_sog_challenger import snapshots, report, quote_time, decision, side_units, fetch_final_input
import requests


class IceTests(unittest.TestCase):
    def final_box(self):
        return dict(id=1, gameState='OFF', startTimeUTC='2026-12-10T00:00:00Z',
                    homeTeam={'abbrev': 'BOS'}, awayTeam={'abbrev': 'NYR'},
                    playerByGameStats={'homeTeam': {'forwards': [{'playerId': 123, 'toi': '22:30', 'sog': 4}],
                                                   'defense': [], 'goalies': []}})

    def test_real_grading_cache_and_identity_safeguards(self):
        rows = self.capture(); now = datetime(2026,12,10,12,tzinfo=timezone.utc); cache = {}
        results, _ = report(rows, now, lambda gid: self.final_box(), cache)
        self.assertEqual(results[0]['FINAL_SOG'], 4)
        self.assertEqual(results[0]['FINAL_TOI_MIN'], 22.5)
        self.assertAlmostEqual(results[0]['SHADOW_NET_UNITS'], 100/110)
        def fail(gid):
            raise requests.Timeout('test')
        again, _ = report(rows, now, fail, cache, refresh_cache=True)
        self.assertEqual(again[0]['FINAL_SOG'], 4)
        self.assertTrue(again[0]['FINAL_BOX_REUSED'])
        self.assertEqual(again[0]['FETCH_ERROR'], 'Timeout')
        wrong = self.final_box(); wrong['id'] = 999
        mismatch, _ = report(rows, now, lambda gid: wrong, cache, refresh_cache=True)
        self.assertEqual(mismatch[0]['ACTUAL_STATUS'], 'GAME_MISMATCH')
        self.assertEqual(mismatch[0]['SHADOW_NET_UNITS'], '')
        # Fresh final corrections replace the cached actuals.
        corrected = self.final_box(); corrected['playerByGameStats']['homeTeam']['forwards'][0]['sog'] = 1
        changed, _ = report(rows, now, lambda gid: corrected, cache, refresh_cache=True)
        self.assertEqual(changed[0]['SHADOW_NET_UNITS'], -1)
        self.assertFalse(changed[0]['FINAL_BOX_REUSED'])

    def test_partial_final_retried_for_all_players_in_either_order(self):
        now = datetime(2026,12,12,12,tzinfo=timezone.utc)
        first = self.capture()[0]
        player = dict(json.loads(first['INPUTS_JSON']), player_id='234', player='Second')
        second = dict(first, SAMPLE_KEY='1|234', INPUTS_JSON=json.dumps(player))
        partial = self.final_box()
        partial['playerByGameStats']['homeTeam']['forwards'].append({'playerId':234,'toi':'17:00'})
        complete = copy.deepcopy(partial)
        complete['playerByGameStats']['homeTeam']['forwards'][1]['sog'] = 3
        for rows in ([first, second], [second, first]):
            cache = {}
            results, _ = report(rows, now, lambda _: partial, cache)
            self.assertEqual({r['ACTUAL_STATUS'] for r in results}, {'PLAYED', 'SOG_UNAVAILABLE'})
            self.assertTrue(all(r['FETCH_ERROR'] for r in results))
            with patch('nhl_sog_challenger.fetch_box', return_value=complete) as fetch:
                for _ in range(2):
                    results, _ = report(rows, now, fetch, cache)
                    self.assertEqual({r['FINAL_SOG'] for r in results}, {3, 4})
                fetch.assert_called_once_with('1')
            results, _ = report(rows, now, lambda _: partial, cache, refresh_cache=True)
            self.assertEqual({r['FINAL_SOG'] for r in results}, {3, 4})
            self.assertEqual(cache['1']['box'], complete)

    def test_future_is_not_started_without_fetch(self):
        with patch('nhl_sog_challenger.fetch_box') as fetch:
            results, _ = report(self.capture(), datetime(2026,12,9,22,tzinfo=timezone.utc), fetch)
        fetch.assert_not_called()
        self.assertEqual(results[0]['ACTUAL_STATUS'], 'NOT_STARTED')

    def test_final_cache_needs_no_network(self):
        now = datetime(2026,12,10,12,tzinfo=timezone.utc)
        cache = {'1': {'box': self.final_box(), 'checked_at': now.isoformat()}}
        with patch('nhl_sog_challenger.fetch_box') as fetch:
            results, _ = report(self.capture(), now, fetch, cache)
        fetch.assert_not_called()
        self.assertTrue(results[0]['FINAL_BOX_REUSED'])
        self.assertEqual(results[0]['FINAL_SOG'], 4)

    def test_retry_after_and_stop_on_persistent_429(self):
        response = requests.Response(); response.status_code = 429
        response.headers['Retry-After'] = '25'
        error = requests.HTTPError(response=response)
        with patch('nhl_sog_challenger.fetch_box', side_effect=[error, self.final_box()]):
            with patch('nhl_sog_challenger.time.sleep') as sleep:
                fetch_final_input('1')
                sleep.assert_called_once_with(25)
        rows = self.capture(); extra = copy.deepcopy(rows[0])
        p = json.loads(extra['INPUTS_JSON']); p['game_id'] = '2'; extra['INPUTS_JSON'] = json.dumps(p); extra['SAMPLE_KEY'] = '2|123'
        with patch('nhl_sog_challenger.fetch_box', side_effect=error) as fetch:
            results, _ = report(rows+[extra], datetime(2026,12,10,12,tzinfo=timezone.utc), fetch)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(results[1]['FETCH_ERROR'], 'DEFERRED_RATE_LIMIT')

    def test_long_retry_after_does_not_retry_early(self):
        response = requests.Response(); response.status_code = 429
        response.headers['Retry-After'] = '600'
        with patch('nhl_sog_challenger.fetch_box', side_effect=requests.HTTPError(response=response)) as fetch:
            with patch('nhl_sog_challenger.time.sleep') as sleep:
                with self.assertRaises(requests.HTTPError): fetch_final_input('1')
        self.assertEqual(fetch.call_count, 1)
        sleep.assert_not_called()

    def test_retry_then_success(self):
        with patch('nhl_sog_challenger.fetch_box', side_effect=[requests.Timeout(), self.final_box()]) as fetch:
            with patch('nhl_sog_challenger.time.sleep'):
                self.assertEqual(fetch_final_input('1')['gameState'], 'OFF')
        self.assertEqual(fetch.call_count, 2)

    def test_engine_timestamp_format(self):
        self.assertEqual(quote_time('2026-12-09 02:59 PM EST').hour, 14)
        self.assertIsNone(quote_time('2026-12-09 02:59 PM EDT'))

    def data(self):
        now = datetime(2026, 12, 9, 20, tzinfo=timezone.utc)
        props = [dict(PLAYER_NAME='Test Player', METRIC='SOG', DK_LINE=2.5, OVER_ODDS=-110,
                      UNDER_ODDS=-110, BOOK='test', QUOTE_TIME='2026-12-09T19:59:00Z')]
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
        for field, value in [('QUOTE_TIME', '2026-12-09T21:00:00Z'), ('OVER_ODDS', 0), ('QUOTE_TIME', '2026-12-09T19:59:00')]:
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
        args[0][0]['BEST_UNDER_QUOTE_TIME'] = args[0][0]['QUOTE_TIME']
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
