import copy
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

from nhl_role_verification import (MODE, HISTORY, COVERAGE, DETAIL, DAILY, STATUS,
    actual_workload, build_report, eligibility, retain, run_report, save_observations, write_rows)

NOW = datetime(2026, 12, 2, 12, tzinfo=timezone.utc)


def observation(**changes):
    return dict(dict(MODE=MODE, OBSERVATION_ID='capture-1', RUN_ID='run-1', DATE='2026-12-01',
        GAME_ID='2026020440', TEAM='BOS', PLAYER_ID='123', PLAYER_NAME='Test Player',
        MATCH_STATUS='MATCHED', OBSERVED_ROLE='F1', AVAILABILITY='PROJECTED_ACTIVE',
        SOURCE='https://www.nhl.com/news/test', CONTENT_HASH='abc',
        SOURCE_UPDATED_AT='2026-12-01T17:00:00Z', OBSERVED_AT='2026-12-01T18:00:00Z',
        GAME_START='2026-12-02T00:00:00Z'), **changes)


def box():
    return dict(id=2026020440, startTimeUTC='2026-12-02T00:00:00Z', gameState='OFF',
        homeTeam={'abbrev':'BOS'}, awayTeam={'abbrev':'COL'},
        playerByGameStats={'homeTeam': {'forwards':[{'playerId':123, 'toi':'18:30'}],
                                      'defense':[], 'goalies':[]}})


class WorksheetNotFound(Exception):
    pass


class Sheet:
    row_count, col_count = 100, 40
    def __init__(self): self.rows = []
    def get_all_records(self): return self.rows
    def resize(self, **kwargs): pass
    def update(self, values, **kwargs):
        self.rows = [dict(zip(values[0], r)) for r in values[1:]]
    def batch_clear(self, ranges): pass


class Book:
    def __init__(self): self.sheets = {}
    def worksheet(self, title):
        if title not in self.sheets: raise WorksheetNotFound()
        return self.sheets[title]
    def add_worksheet(self, title, **kwargs):
        self.sheets[title] = Sheet()
        return self.sheets[title]


class VerificationTests(unittest.TestCase):
    def test_history_retains_pregame_and_late_without_overwrite(self):
        first = observation()
        late = observation(OBSERVATION_ID='late', RUN_ID='run-2', OBSERVED_AT='2026-12-02T01:00:00Z')
        kept = retain([first], [{**first, 'OBSERVED_ROLE':'F4'}, late], NOW)
        self.assertEqual(len(kept), 2)
        self.assertEqual(kept[0]['OBSERVED_ROLE'], 'F1')
        self.assertEqual(retain([], [observation(DATE='2026-01-01')], NOW), [])
        self.assertEqual(retain([], [observation(OBSERVED_AT='2026-12-03T00:00:00Z')], NOW), [])

    def test_save_is_idempotent_and_failed_read_does_not_write(self):
        book = Book()
        result = {'observations':[observation()], 'coverage':[]}
        save_observations(book, result, 'run-1', NOW)
        save_observations(book, result, 'run-1', NOW)
        self.assertEqual(len(book.sheets[HISTORY].rows), 1)
        failed = Mock()
        failed.worksheet.side_effect = RuntimeError('read failed')
        with self.assertRaises(RuntimeError): save_observations(failed, result, 'run-1', NOW)
        failed.add_worksheet.assert_not_called()

    def test_timing_and_identity_fail_closed(self):
        self.assertEqual(eligibility(observation()), 'PREGAME')
        for changes, expected in [({'MATCH_STATUS':'AMBIGUOUS'}, 'IDENTITY_UNRESOLVED'),
             ({'SOURCE_UPDATED_AT':''}, 'TIMING_UNVERIFIED'),
             ({'SOURCE_UPDATED_AT':'2026-12-01T19:00:00Z'}, 'TIMING_UNVERIFIED'),
             ({'OBSERVED_AT':'2026-12-02T01:00:00Z'}, 'LATE'),
             ({'DATE':'2026-12-02'}, 'DATE_MISMATCH')]:
            self.assertEqual(eligibility(observation(**changes)), expected)

    def test_final_boxscore_does_not_certify_line_or_missing_player_dnp(self):
        actual = actual_workload(observation(), box())
        self.assertEqual(actual['ACTUAL_TOI_MIN'], 18.5)
        self.assertEqual(actual['ACTUAL_STATUS'], 'PLAYED')
        data = box(); data['playerByGameStats']['homeTeam']['forwards'] = []
        self.assertEqual(actual_workload(observation(), data)['ACTUAL_STATUS'], 'NOT_LISTED_UNKNOWN')
        data = box(); data['playerByGameStats']['homeTeam']['forwards'][0]['toi'] = '00:00'
        self.assertEqual(actual_workload(observation(), data)['ACTUAL_STATUS'], 'ZERO_ICE_TIME')
        for key, value, expected in [('id', 9, 'GAME_MISMATCH'), ('gameState', 'LIVE', 'NOT_FINAL'),
                                      ('startTimeUTC', '2026-12-02T01:00:00Z', 'GAME_MISMATCH')]:
            data = box(); data[key] = value
            self.assertEqual(actual_workload(observation(), data)['ACTUAL_STATUS'], expected)

    def test_report_selects_first_pregame_caches_games_and_never_changes_inputs(self):
        first = observation()
        second = observation(OBSERVATION_ID='second', RUN_ID='run-2', OBSERVED_ROLE='F4', OBSERVED_AT='2026-12-01T23:00:00Z')
        injured = observation(PLAYER_ID='456', OBSERVATION_ID='injured', AVAILABILITY='INJURED_LISTED')
        cov = [dict(DATE='2026-12-01', GAME_ID='2026020440', TEAM='BOS', SOURCE='source', COLLECTED_BEFORE_START=True)]
        inputs = [first, second, injured]; before = copy.deepcopy(inputs)
        fetch = Mock(return_value=box())
        details, daily = build_report(inputs, cov, NOW, fetch)
        self.assertEqual(inputs, before)
        fetch.assert_called_once_with('2026020440')
        self.assertEqual(details[0]['OBSERVED_ROLE'], 'F1')
        self.assertTrue(all(r['LINE_VERIFICATION']=='NOT_MEASURED' and not r['RECOMMENDATION_ALLOWED'] for r in details))
        summary = next(r for r in daily if r['DATE']=='2026-12-01')
        self.assertEqual(summary['UNIQUE_IDENTITIES'], 2)
        self.assertEqual(summary['CAPTURE_ROWS'], 3)
        self.assertEqual(summary['TEAMS_WITH_PREGAME_REPORTS'], 1)

    def test_unresolved_late_future_and_conflicts_not_evaluated(self):
        fetch = Mock(return_value=box())
        for rows, now in [([observation(MATCH_STATUS='UNMATCHED')], NOW),
                          ([observation(OBSERVED_AT='2026-12-02T01:00:00Z')], NOW),
                          ([observation()], NOW-timedelta(hours=14)),
                          ([observation(), observation(OBSERVATION_ID='duplicate')], NOW)]:
            build_report(rows, [], now, fetch)
        fetch.assert_not_called()

    def test_first_run_missing_report_is_not_hidden_by_later_coverage(self):
        early = dict(DATE='2026-12-01', GAME_ID='2026020440', TEAM='BOS', RUN_ID='early',
                     OBSERVED_AT='2026-12-01T11:00:00Z', SOURCE='', COLLECTED_BEFORE_START='')
        later = {**early, 'RUN_ID':'later', 'OBSERVED_AT':'2026-12-01T23:00:00Z',
                 'SOURCE':'report', 'COLLECTED_BEFORE_START':True}
        _, daily = build_report([], [early, later], NOW, Mock())
        row = next(r for r in daily if r['DATE']=='2026-12-01')
        self.assertEqual(row['FIRST_RUN_PREGAME_REPORTS'], 0)
        self.assertEqual(row['FIRST_RUN_TEAMS'], 1)
        self.assertEqual(row['TEAMS_WITH_PREGAME_REPORTS'], 1)

    def test_failed_requests_are_unknown_not_zero_or_dnp(self):
        import requests
        details, _ = build_report([observation()], [], NOW, Mock(side_effect=requests.Timeout()))
        self.assertEqual(details[0]['ACTUAL_STATUS'], 'UNAVAILABLE')
        self.assertEqual(details[0]['ACTUAL_TOI_MIN'], '')

    def test_report_workflow_and_observer_keep_separate_paths(self):
        from pathlib import Path
        workflow = Path('.github/workflows/nhl-grader.yml').read_text()
        self.assertIn('run: python nhl_role_verification.py', workflow)
        self.assertLess(workflow.index('run: python NHLGrader5-4.py'), workflow.index('run: python nhl_role_verification.py'))
        module = Path('nhl_role_verification.py').read_text()
        self.assertNotIn('publish_receipts', module)
        self.assertNotIn('RECOMMENDATION_ALLOWED=True', module)

    def test_only_matching_complete_observation_cache_avoids_request(self):
        book = Book()
        save_observations(book, {'observations':[observation()], 'coverage':[]}, 'run-1', NOW)
        cache = book.add_worksheet('SOG_Ice_V2_Final_Boxes')
        cache.rows = [dict(GAME_ID=2026020440, MODE=MODE, CHECKED_AT=NOW.isoformat(),
                           BOX_JSON=json.dumps(box()))]
        fetch = Mock(return_value=box())
        details, _ = run_report(book, NOW, fetch)
        fetch.assert_not_called()
        self.assertEqual(details[0]['ACTUAL_TOI_MIN'], 18.5)
        cache.rows[0]['BOX_JSON'] = json.dumps(dict(box(), id=123))
        run_report(book, NOW, fetch)
        fetch.assert_called_once_with('2026020440')

    def test_writes_only_dedicated_report_tabs_and_failure_status(self):
        book = Book()
        save_observations(book, {'observations':[observation()], 'coverage':[]}, 'run-1', NOW)
        run_report(book, NOW, Mock(return_value=box()))
        self.assertEqual(set(book.sheets), {HISTORY, COVERAGE, DETAIL, DAILY, STATUS})
        self.assertEqual(book.sheets[STATUS].rows[0]['STATUS'], 'READY')
        with self.assertRaises(ValueError): write_rows(book, 'Daily_Picks', [], [])
        with self.assertRaises(ValueError): write_rows(book, 'Role_History', [], [])
        broken = Mock(side_effect=RuntimeError('unexpected'))
        with self.assertRaises(RuntimeError): run_report(book, NOW, broken)
        self.assertEqual(book.sheets[STATUS].rows[0]['STATUS'], 'FAILED')


if __name__ == '__main__':
    unittest.main()
