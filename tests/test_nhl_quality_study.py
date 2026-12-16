import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import unittest
from unittest.mock import Mock, patch

from grading_evidence import confirmed_dnp, player_stats, power_play_points, resolve_game
import nhl_quality_study as study


NOW = datetime(2026, 12, 16, 20, tzinfo=timezone.utc)
START = '2026-12-17T00:00:00Z'
AFTER = NOW + timedelta(days=1)


def pick(i, held=False, **fields):
    row = dict(player=f'Player {i}', team='BOS', rank=i, prop_type='PTS', lean='OVER',
               line=0.5, PICK_BOOK='book', PICK_ODDS=150, QUOTE_TIME=NOW.isoformat(),
               REFERENCE_QUOTE_TIME=NOW.isoformat(), SELECTION_POLICY=study.LIVE_POLICY,
               WORKLOAD_STATUS='CHANGING' if held else 'UNKNOWN',
               RECOMMENDATION_STATUS='RESEARCH_ONLY' if held else 'ELIGIBLE',
               QUALITY_HOLD='Changing workload' if held else '')
    return {**row, **fields}


def published(row, run='first'):
    return dict(row, COMMENCE_TIME=START, RUN_ID=run)


class QualityStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Exercise the real grader functions without opening the live workbook.
        source = Path('NHLGrader5-4.py').read_text()
        functions = [node for node in ast.parse(source).body
                     if isinstance(node, ast.FunctionDef) and node.name in ('grade_pick', 'official_stats')]
        cls.env = dict(re=re, resolve_game=resolve_game, confirmed_dnp=confirmed_dnp,
                       player_stats=player_stats, power_play_points=power_play_points,
                       identity_ids={}, dnp_evidence=[])
        exec(compile(ast.Module(body=functions, type_ignores=[]), '<grader>', 'exec'), cls.env)

    def setUp(self):
        self.schedule = [dict(GAME_DATE='2026-12-16', GAME_ID=123, HOME='BOS', AWAY='NYR',
                              COMMENCE_TIME=START)]
        self.roster = [dict(player_id=i, player_name=f'Player {i}', team_abbr='BOS',
                            COMMENCE_TIME=START) for i in range(1, 9)]
        self.first = [pick(1, True), pick(2), pick(3), pick(4), pick(5), pick(6, True, lean='UNDER')]
        self.board = [published(p) for p in self.first[1:4]]
        self.rows = study.snapshots(self.first, self.board, self.schedule, self.roster, NOW, 'first')

    def settle(self, stats, previous=(), now=AFTER):
        return study.settle(self.rows, previous, now, stats, self.env['grade_pick'])

    def test_cap_is_not_a_rejection_and_old_lowers_remain_off_prior_board(self):
        arms = {arm: [r['player'] for r in self.rows if r['GROUP'] == arm] for arm in study.ARMS}
        self.assertEqual(arms['PUBLISHED'], ['Player 2', 'Player 3', 'Player 4'])
        self.assertEqual(arms['PRIOR_RULES'], ['Player 1', 'Player 2', 'Player 3'])
        self.assertEqual(arms['HELD'], ['Player 1', 'Player 6'])
        self.assertNotIn('Player 5', str(arms))

    def test_rerun_freezes_first_price_per_arm_even_after_promotion(self):
        book = Mock()
        sheet = book.worksheet.return_value
        sheet.row_values.return_value = list(study.FIELDS)
        sheet.col_values.return_value = [r['KEY'] for r in self.rows]
        second = pick(1, line=1.5, PICK_ODDS=-125)
        study.capture(book, [second], [published(second, 'second')], self.schedule, self.roster,
                      NOW + timedelta(minutes=5), 'second')
        new, = sheet.append_rows.call_args.args[0]
        new = dict(zip(study.FIELDS, new))
        self.assertEqual(new['GROUP'], 'PUBLISHED')
        self.rows.append(new)
        results = self.settle(Mock(return_value={'PTS': 1}))
        self.assertEqual({r['GROUP']: r['NET_UNITS'] for r in results if r['player'] == 'Player 1'},
                         {'PUBLISHED': -1, 'PRIOR_RULES': 1.5, 'HELD': 1.5})
        book.worksheet.assert_called_once_with('Quality_Captures')

    def test_paired_net_and_roi_wait_for_resolved_boards_not_unrelated_holds(self):
        def stats(r, *, study_get):
            return {'PTS': int(r['PLAYER_ID'] in ('1', '2'))} if r['PLAYER_ID'] != '6' else {}
        self.rows += [self.rows[0]]
        source = Mock(side_effect=stats)
        results = self.settle(source)
        self.assertEqual(source.call_count, 5)
        paired, total, *_ = study.summarize(results, AFTER)
        self.assertEqual(paired['SLATES'], 1)
        self.assertEqual(paired['PUBLISHED_SETTLED'], 3)
        self.assertEqual(paired['PUBLISHED_NET_UNITS'], -.5)
        self.assertEqual(paired['PRIOR_RULES_NET_UNITS'], 2)
        self.assertEqual(paired['HELD_PENDING'], 1)
        self.assertEqual(paired['NET_DELTA_UNITS'], -2.5)
        self.assertAlmostEqual(paired['ROI_DELTA_PP'], -250/3)
        self.assertEqual(total['ROI_DELTA_PP'], '')
        source.reset_mock()
        self.assertEqual(results, self.settle(source, previous=results))
        source.assert_called_once()
        unresolved = self.settle(Mock(return_value={}))
        self.assertEqual(study.summarize(unresolved, AFTER)[0]['NET_DELTA_UNITS'], '')

    def test_no_future_grading_no_fabricated_dnp_and_no_push_profit(self):
        source = Mock()
        self.assertTrue(all(r['HIT'] == 'PENDING' for r in self.settle(source, now=NOW)))
        source.assert_not_called()
        self.rows = [dict(self.rows[0], line=1), self.rows[1], self.rows[-1]]
        source.side_effect = [{'PTS': 1}, {'_confirmed_dnp': True}, {'PTS': 0}]
        results = self.settle(source)
        self.assertEqual([(r['HIT'], r['NET_UNITS']) for r in results],
                         [('PUSH', 0), ('DNP', ''), ('YES', 1.5)])
        self.assertEqual(study.metrics(results)['ROI_PCT'], 75)
        self.assertEqual(study.metrics(results)['HIT_PCT'], 100)

    def test_wrong_game_or_player_cannot_settle(self):
        self.rows = [self.rows[0]]
        game = dict(id=123, startTimeUTC=START, gameState='OFF', homeTeam={'abbrev':'BOS'},
                    awayTeam={'abbrev':'NYR'})
        player = dict(playerId=2, toi='18:20', points=1)
        box = dict(game, playerByGameStats={'homeTeam': {'forwards':[player], 'defense':[], 'goalies':[]}})
        self.env.update(score_cache={'2026-12-16':[game]}, box_cache={'123':box}, landing_cache={})
        stats = self.env['official_stats']
        self.assertEqual(self.settle(stats)[0]['HIT'], 'YES')
        player['playerId'] = 3
        self.assertEqual(self.settle(stats)[0]['HIT'], 'PENDING')
        player['playerId'] = 2
        box['startTimeUTC'] = '2026-12-17T01:00:00Z'
        self.assertEqual(self.settle(stats)[0]['HIT'], 'PENDING')
        game['id'] = 456
        self.assertEqual(self.settle(stats)[0]['HIT'], 'PENDING')

    def test_throttling_stops_further_study_requests(self):
        budget = study.StudyRequests()
        with patch.object(study.requests, 'get', return_value=Mock(status_code=429)) as get:
            budget.get('test')
            with self.assertRaises(RuntimeError):
                budget.get('deferred')
            get.assert_called_once()

    def test_removed_added_and_never_ranked_are_distinct(self):
        results = self.settle(Mock(return_value={'PTS': 1}))
        self.assertEqual({r['player']:r['IMPACT'] for r in results},
                         {'Player 1':'REMOVED', 'Player 2':'BOTH_BOARDS', 'Player 3':'BOTH_BOARDS',
                          'Player 4':'ADDED', 'Player 6':'OFF_BOTH'})

    def test_stale_price_late_game_and_failed_history(self):
        stale = pick(1, True, QUOTE_TIME=(NOW-timedelta(hours=3)).isoformat())
        self.assertEqual(study.snapshots([stale], [], self.schedule, self.roster, NOW, 'first'), [])
        self.rows[0]['CAPTURED_AT'] = START
        with self.assertRaises(ValueError):
            self.settle(Mock())
        with patch.object(study, 'read_rows', side_effect=[[], self.rows]), patch.object(study, 'write_rows') as write:
            with self.assertRaises(ValueError):
                study.grade(Mock(), AFTER, Mock(), Mock())
            write.assert_not_called()

    def test_writes_only_observation_reports(self):
        with patch.object(study, 'read_rows', side_effect=[self.rows, []]), patch.object(study, 'write_rows') as write:
            study.grade(Mock(), AFTER, Mock(return_value={'PTS': 1}), self.env['grade_pick'])
            self.assertEqual([c.args[1] for c in write.call_args_list], ['Quality_Results','Quality_Summary'])
