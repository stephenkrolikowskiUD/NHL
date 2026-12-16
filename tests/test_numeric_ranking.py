import ast
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import unittest
from nhl_research import rank_market_candidates, cap_ranked_candidates, eligible_market_picks


class NumericRankingTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 30, 10, tzinfo=ZoneInfo('America/New_York'))
        self.roster = [{'player_name': p, 'team_abbr': 'BOS', 'opp_abbr_tonight': 'NYR',
                        'player_type': 'skater'} for p in ['Alpha', 'Beta']]
        self.props = [{'PLAYER_NAME': p, 'METRIC': 'SOG', 'DK_LINE': 2.5,
                       'BOOK': 'draftkings', 'OVER_ODDS': -110, 'UNDER_ODDS': -110,
                       'QUOTE_TIME': '2026-11-30T14:55:00Z',
                       'LAST_UPDATED': '2026-11-30 09:55 AM EST'} for p in ['Alpha', 'Beta']]
        self.logs = [{'player_name': p, 'game_date': f'2026-11-{d:02}',
                      'SEASON_ID': '20262027', 'GAME_TYPE': 2, 'SOG': value,
                      'TOI': '18:00', 'team_abbr': 'BOS'}
                     for p, value in [('Alpha', 4), ('Beta', 1)] for d in range(1, 11)]
        self.starts = {'BOS': '2026-11-30T23:00:00Z'}

    def rank(self):
        return rank_market_candidates(self.props, self.roster, self.logs,
                                      self.starts, self.now, '20262027')

    def test_symmetric_price_aware_numeric_order_without_ai(self):
        rows = self.rank()
        self.assertEqual(len(rows), 2)
        self.assertEqual({(r['player'], r['lean']) for r in rows}, {('Alpha', 'OVER'), ('Beta', 'UNDER')})
        self.assertAlmostEqual(rows[0]['MODEL_PROBABILITY'], 2/3)
        self.assertAlmostEqual(rows[0]['MODEL_EV_PCT'], 100*((2/3)*(100/110)-1/3))
        self.assertTrue(all(r['confidence'] == 'LEAN' for r in rows))
        self.props.reverse()
        self.logs.reverse()
        self.assertEqual(rows, self.rank())

    def test_future_missing_prior_playoff_and_duplicate_games_do_not_add_evidence(self):
        baseline = self.rank()
        self.logs += [dict(self.logs[0]), {**self.logs[0], 'game_date': '2026-11-30'},
                      {**self.logs[0], 'game_date': '2026-12-01'},
                      {**self.logs[0], 'game_date': '2026-11-15', 'SOG': None},
                      {**self.logs[0], 'game_date': '2026-11-16', 'GAME_TYPE': 3},
                      {**self.logs[0], 'game_date': '2025-11-16', 'SEASON_ID': '20252026'}]
        fields = ['player', 'lean', 'MODEL_PROBABILITY', 'MODEL_EV_PCT', 'MODEL_GAMES']
        self.assertEqual([{k:r[k] for k in fields} for r in baseline], [{k:r[k] for k in fields} for r in self.rank()])

    def test_pushes_reduce_return_not_conditional_probability(self):
        for p in self.props:
            p['DK_LINE'] = 2
        baseline = self.rank()
        self.logs.append({**self.logs[0], 'game_date': '2026-11-20', 'SOG': 2})
        row = next(r for r in self.rank() if r['player'] == 'Alpha')
        old = next(r for r in baseline if r['player'] == 'Alpha')
        self.assertAlmostEqual(row['MODEL_EV_PCT'], old['MODEL_EV_PCT']*10/11)
        self.assertEqual(row['MODEL_PROBABILITY'], old['MODEL_PROBABILITY'])

    def test_missing_paired_prices_stale_quotes_small_sample_and_locks(self):
        self.props[0]['UNDER_ODDS'] = None
        self.props[1]['QUOTE_TIME'] = '2026-11-30T12:59:00Z'
        self.assertEqual(self.rank(), [])
        self.setUp()
        self.logs = self.logs[:4]
        self.assertEqual(self.rank(), [])
        self.setUp()
        self.starts['BOS'] = self.now.isoformat()
        self.assertEqual(self.rank(), [])

    def test_price_changes_cannot_relabel_existing_estimate(self):
        for log in self.logs:
            log['SOG'] = 4
        rows = self.rank()
        self.props[0]['OVER_ODDS'] = -200
        kept = eligible_market_picks(rows, self.props, self.roster, self.starts, self.now)
        self.assertEqual([r['player'] for r in kept], ['Beta'])

    def test_ambiguous_name_does_not_mix_players(self):
        self.roster.append(dict(self.roster[0], team_abbr='NYR'))
        self.assertEqual([r['player'] for r in self.rank()], ['Beta'])

    def test_best_price_requires_its_own_book_time(self):
        prop = self.props[0]
        prop.update(BEST_OVER_BOOK='second', BEST_OVER_ODDS=130)
        for stamp in ('', '2026-11-30T12:59:59Z', '2026-11-30T15:00:01Z', '2026-11-30T14:45:00'):
            prop['BEST_OVER_QUOTE_TIME'] = stamp
            self.assertFalse(any(r['player']=='Alpha' for r in self.rank()))
        prop['BEST_OVER_QUOTE_TIME'] = '2026-11-30T14:59:00Z'
        row = next(r for r in self.rank() if r['player']=='Alpha')
        self.assertEqual(row['QUOTE_TIME'], prop['BEST_OVER_QUOTE_TIME'])
        self.assertNotEqual(row['QUOTE_TIME'], row['PRICE_CAPTURED_AT'])

    def test_multi_book_capture_keeps_reference_and_side_times(self):
        import numpy as np
        import pandas as pd
        source = Path('NHLEngine5-4.py').read_text()
        block = source[source.index('DK_PLAYER_PROPS_COLUMNS ='):source.index('def print_best_book_summary')]
        env = dict(pd=pd, np=np, ACTIVE_PROP_BOOKMAKERS=['draftkings','fanduel'],
                   REFERENCE_BOOKMAKER='draftkings')
        exec(compile(block, '<book helpers>', 'exec'), env)
        base = dict(PLAYER_NAME='Alpha', METRIC='SOG', LINE=2.5)
        raw = [dict(base, BOOK='draftkings', OVER_ODDS=-115, UNDER_ODDS=-105, QUOTE_TIME='2026-11-30T14:56:00Z'),
               dict(base, BOOK='fanduel', OVER_ODDS=110, UNDER_ODDS=-120, QUOTE_TIME='2026-11-30T14:59:00Z')]
        frame = env['finalize_all_books_frame'](raw, 'collection time')
        board, _ = env['compute_best_book_columns'](frame, 'collection time')
        prop = board.iloc[0]
        self.assertEqual(prop.QUOTE_TIME, raw[0]['QUOTE_TIME'])
        self.assertEqual(prop.BEST_OVER_QUOTE_TIME, raw[1]['QUOTE_TIME'])
        self.assertEqual(prop.BEST_UNDER_QUOTE_TIME, raw[0]['QUOTE_TIME'])

    def test_caps_are_maximums_after_ranking(self):
        rows = [{'rank': i+1, 'prop_type': m, 'lean': 'OVER', 'WORKLOAD_STATUS': 'UNKNOWN',
                 'RECOMMENDATION_STATUS': 'ELIGIBLE', 'WORKLOAD_HISTORY_OK': True,
                 'LIVE_START_CONFIRMED': True} for i, m in enumerate(['SOG']*5+['SV']*5+['PTS']*5+['G']*5)]
        selected = cap_ranked_candidates(rows)
        self.assertEqual(len(selected), 10)
        self.assertEqual(sum(r['prop_type'] == 'SV' for r in selected), 3)
        self.assertEqual(cap_ranked_candidates([]), [])

    def test_engine_selection_block_runs_without_ai_or_network(self):
        source = Path('NHLEngine5-4.py').read_text()
        block = source[source.index('roster = ([{**r'):source.index('# 📤 STEP 9:')]
        env = dict(skater_tonight=self.roster, goalie_tonight=[], all_props=self.props,
                   skater_logs=self.logs, goalie_logs=[], team_start_times=self.starts,
                   CURRENT_SEASON='20262027', GAME_TYPE=2, TODAY='2026-11-30',
                   EASTERN=ZoneInfo('America/New_York'), seen_pick_keys=set(),
                   today_run_number=1, daily_picks=[],
                   rank_market_candidates=lambda *args: self.rank(),
                   cap_ranked_candidates=cap_ranked_candidates,
                   eligible_market_picks=lambda picks, props, roster, starts, now:
                       eligible_market_picks(picks, props, roster, starts, self.now),
                   datetime=datetime, NUMERIC_POLICY='nhl-market-prior-research-v1',
                   archive=lambda *a: None, runlog=type('Run', (), {'run_id': 'test'})(),
                   normalize_player_name=lambda n: n.lower())
        exec(compile(ast.parse(block), '<selection>', 'exec'), env)
        self.assertEqual(len(env['daily_picks']), 1)
        self.assertEqual(env['daily_picks'][0]['lean'], 'OVER')
        self.assertEqual(env['daily_picks'][0]['SELECTION_POLICY'], 'nhl-live-workload-quality-v3')
        research = [r for r in env['candidates'] if r.get('RECOMMENDATION_STATUS') == 'RESEARCH_ONLY']
        self.assertEqual(len(research), 1)
        self.assertEqual(research[0]['lean'], 'UNDER')
        self.assertTrue(all(r['MODEL_POLICY'] == 'nhl-market-prior-research-v1' for r in env['daily_picks']))
        env.update(today_run_number=2, daily_picks=[])
        exec(compile(ast.parse(block), '<rerun>', 'exec'), env)
        self.assertEqual(env['daily_picks'], [])
        self.assertEqual([p['player'] for p in env['current_board']], ['Alpha'])
        self.roster[0]['RETURNING'] = True
        exec(compile(ast.parse(block), '<no qualifying picks>', 'exec'), env)
        self.assertEqual(env['current_board'], [])
        self.assertEqual(env['daily_picks'], [])


if __name__ == '__main__':
    unittest.main()
