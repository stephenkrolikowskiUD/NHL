import ast
import math
from pathlib import Path
import unittest
from unittest.mock import Mock

import gspread
import pandas as pd
from gspread.utils import rowcol_to_a1


class LedgerWrites(unittest.TestCase):
    def setUp(self):
        # The engine runs at import. Load only its sheet functions, never credentials.
        path = Path(__file__).parents[1] / 'NHLEngine5-4.py'
        names = {'refresh_clv_daily_picks', 'append_upload', 'load_existing_logs',
                 'load_existing_daily_picks', 'load_boxscore_cache', 'safe_upload'}
        nodes = [n for n in ast.parse(path.read_text()).body
                 if isinstance(n, ast.FunctionDef) and n.name in names]
        self.ws = Mock(col_count=5, row_count=10)
        wb = Mock()
        wb.worksheet.return_value = self.ws
        self.engine = dict(wb=wb, gspread=gspread, rowcol_to_a1=rowcol_to_a1,
                           pd=pd, runlog=Mock(), time=Mock(), validate_sheet_schema=Mock(),
                           normalize_date=str, normalize_player_name=str,
                           normalize_prop_metric=str, clean_cell=lambda x: x)
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), self.engine)
        self.grid = [['DATE', 'player', 'prop_type', 'line', 'HIT'],
                     ['yesterday', 'Test', 'SOG', '2.5', 'YES'],
                     ['today', 'Test', 'SOG', '2.5', '']]
        self.ws.get_all_values.return_value = self.grid

    def refresh(self):
        props = [dict(PLAYER_NAME='Test', METRIC='SOG', DK_LINE=3.5)]
        self.engine['refresh_clv_daily_picks']('Daily_Picks', 'today', props, 'now')

    def test_refresh_only_touches_clv_cells(self):
        self.refresh()
        edits = {x['range']: x['values'][0][0] for x in self.ws.batch_update.call_args.args[0]}
        self.assertEqual(edits, {'F1':'CLV_OPEN_LINE', 'G1':'CLV_LATEST_LINE',
                                 'H1':'CLV_DELTA', 'I1':'CLV_LAST_UPDATE',
                                 'F3':'2.5', 'G3':'3.5', 'H3':'+1.0', 'I3':'now'})
        self.ws.update.assert_not_called()
        self.ws.clear.assert_not_called()

    def test_refresh_aborts_on_drift(self):
        self.ws.get_all_values.side_effect = [self.grid, self.grid[:-1]]
        with self.assertRaises(RuntimeError):
            self.refresh()
        self.ws.batch_update.assert_not_called()

    def test_column_growth_only_extends_headers_and_append_errors_propagate(self):
        self.ws.row_values.return_value = self.grid[0]
        self.ws.append_rows.side_effect = RuntimeError('write failed')
        frame = pd.DataFrame([dict(player='Test', DATE='today', new_column=7)])
        with self.assertRaises(RuntimeError):
            self.engine['append_upload']('Daily_Picks', frame)
        self.ws.update.assert_called_once_with(range_name='F1', values=[['new_column']], value_input_option='RAW')
        self.ws.append_rows.assert_called_once_with([['today','Test','','','',7]], value_input_option='RAW')
        self.ws.clear.assert_not_called()

    def test_failed_reads_do_not_become_empty_history(self):
        self.ws.get_all_records.side_effect = RuntimeError('unavailable')
        for name, args in [('load_existing_logs', ('logs', [])),
                           ('load_existing_daily_picks', ('Daily_Picks', 'today')),
                           ('load_boxscore_cache', ())]:
            with self.assertRaises(RuntimeError):
                self.engine[name](*args)

    def test_snapshot_failure_does_not_clear_previous_data(self):
        self.ws.update.side_effect = RuntimeError('write failed')
        with self.assertRaises(RuntimeError):
            self.engine['safe_upload']('logs', [{'stat':1}])
        self.ws.clear.assert_not_called()
        self.ws.batch_clear.assert_not_called()

    def grade(self, line):
        path = Path(__file__).parents[1] / 'NHLGrader5-4.py'
        tree = ast.parse(path.read_text())
        helpers = [n for n in tree.body if isinstance(n, ast.FunctionDef)
                   and n.name in {'safe_float', 'col_letter', 'grade_pick'}]
        loop = next(n for n in tree.body if isinstance(n, ast.For)
                    and ast.unparse(n.iter) == 'ungraded.iterrows()')
        write = next(n for n in tree.body if isinstance(n, ast.If)
                     and ast.unparse(n.test) == 'updates')
        row = dict(player='Test', DATE='yesterday', prop_type='PTS', line=line, lean='OVER')
        env = dict(ungraded=pd.DataFrame([row]), official_stats=lambda _: {'PTS': 1},
                   updates=[], all_rows=self.grid, ws=self.ws, math=math,
                   actual_col=5, hit_col=4, result_col=6, not_found=0, graded=0, hits=0)
        module = ast.Module(body=helpers + [loop, write], type_ignores=[])
        exec(compile(module, str(path), 'exec'), env)
        return env

    def test_no_grade_without_captured_line(self):
        self.assertEqual(self.grade('')['not_found'], 1)
        self.ws.batch_update.assert_not_called()
        self.assertEqual(self.grade('0.5')['hits'], 1)
        self.ws.batch_update.assert_called_once()

    def test_grader_refuses_reordered_ledger(self):
        self.ws.get_all_values.return_value = [self.grid[0], self.grid[2], self.grid[1]]
        with self.assertRaisesRegex(RuntimeError, 'changed during grading'):
            self.grade('0.5')
        self.ws.batch_update.assert_not_called()
