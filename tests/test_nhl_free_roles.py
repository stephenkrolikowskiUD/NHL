import ast
import copy
import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from nhl_free_roles import (MODE, OBS_COLUMNS, collect, identity_candidates, parse_report, publish_observation, read_page,
                            report_urls, run_observer)
from role_history import attach, retain

DAY = '2026-12-01'
NOW = datetime(2026, 12, 1, 22, tzinfo=timezone.utc)
URL = 'https://www.nhl.com/news/colorado-avalanche-boston-bruins-game-preview-december-1-2026'


def fixtures():
    paragraphs, roster = [], []
    for label, code in [('Avalanche', 'COL'), ('Bruins', 'BOS')]:
        paragraphs.append(label+' projected lineup')
        people = [f'{code} Player{i}' for i in range(1, 21)]
        roster.extend(dict(id=1000*len(roster)+i, player_name=p, team_abbr=code) for i, p in enumerate(people, 1))
        paragraphs.extend(' -- '.join(people[i:i+3]) for i in range(0, 12, 3))
        paragraphs.extend(' -- '.join(people[i:i+2]) for i in range(12, 18, 2))
        paragraphs.extend(people[18:])
        paragraphs.extend(['Scratched: None', 'Injured: None'])
    paragraphs.extend(['Status report', 'This narrative must not become a player.'])
    schedule = [dict(GAME_ID=123, GAME_DATE=DAY, HOME='BOS', AWAY='COL',
                     COMMENCE_TIME='2026-12-02T00:00:00Z')]
    return paragraphs, roster, schedule


def html(paragraphs, published='2026-12-01T18:00:00Z', modified='2026-12-01T19:00:00Z'):
    meta = dict(**{'@type':'NewsArticle'}, datePublished=published, dateModified=modified)
    return ('<html><head><link rel="canonical" href="'+URL+'">'
            '<script type="application/ld&#x2B;json">'+json.dumps(meta)+'</script></head>'
            '<body><p>Outside article</p><div class="nhl-c-article__body">'
            + ''.join('<p><strong>'+p+'</strong></p>' for p in paragraphs)
            + '</div><p>Related story</p></body></html>')


class Response:
    def __init__(self, text, status=200):
        self.text, self.status_code = text, status


class FreeRoleTests(unittest.TestCase):
    def test_reviewed_alias_requires_id_name_and_team(self):
        player = dict(id=8483512, player_name='Matt Savoie', team_abbr='EDM')
        self.assertEqual(identity_candidates([player], 'EDM', 'Matthew Savoie', 'F1'), [player])
        self.assertEqual(identity_candidates([player], 'BUF', 'Matthew Savoie', 'F1'), [])
        self.assertEqual(identity_candidates([{**player, 'id': 123}], 'EDM', 'Matthew Savoie', 'F1'), [])
        self.assertEqual(identity_candidates([{**player, 'player_name': 'Other Person'}], 'EDM', 'Matthew Savoie', 'F1'), [])

    def test_namesake_position_does_not_guess_injured_identity(self):
        players = [dict(id=1, player_name='Elias Pettersson', team_abbr='VAN', position='C'),
                   dict(id=2, player_name='Elias Pettersson', team_abbr='VAN', position='D')]
        self.assertEqual(identity_candidates(players, 'VAN', 'Elias Pettersson', 'D1'), [players[1]])
        self.assertEqual(len(identity_candidates(players, 'VAN', 'Elias Pettersson', '')), 2)
        players[0].pop('position')
        self.assertEqual(len(identity_candidates(players, 'VAN', 'Elias Pettersson', 'D1')), 2)

    def test_numeric_selection_has_single_pass_consensus_metadata(self):
        tree = ast.parse(Path('NHLEngine5-4.py').read_text())
        payloads = [node for node in ast.walk(tree) if isinstance(node, ast.Dict)
                    and any(isinstance(k, ast.Constant) and k.value == 'SELECTION_POLICY' for k in node.keys)]
        self.assertEqual(len(payloads), 1)
        values = {k.value: v for k, v in zip(payloads[0].keys, payloads[0].values) if isinstance(k, ast.Constant)}
        self.assertEqual(ast.literal_eval(values['CONSENSUS_COUNT']), 1)
        self.assertEqual(ast.literal_eval(values['CONSENSUS_RUNS']), '1')
        self.assertEqual(ast.literal_eval(values['CONSENSUS_TAG']), '')

    def test_namesakes_in_report_preserve_ambiguous_injury_and_safety_flags(self):
        self.roster[12].update(player_name='Elias Pettersson', position='D')
        self.roster.append(dict(id=987654, player_name='Elias Pettersson', team_abbr='COL', position='C'))
        self.paragraphs = [p.replace('COL Player13', 'Elias Pettersson') for p in self.paragraphs]
        self.paragraphs[self.paragraphs.index('Injured: None')] = 'Injured: Elias Pettersson (hand)'
        rows, _ = self.parse()
        named = [r for r in rows if r['PLAYER_NAME'] == 'Elias Pettersson']
        self.assertEqual([r['MATCH_STATUS'] for r in named], ['MATCHED', 'AMBIGUOUS'])
        self.assertEqual(named[1]['PLAYER_ID'], '')
        self.assertTrue(all(not r['RECOMMENDATION_ALLOWED'] and not r['ROLE_VERIFIED'] for r in named))

    def test_alias_and_canonical_duplicate_are_conflicting(self):
        self.roster[0].update(id=8483512, player_name='Matt Savoie')
        self.paragraphs = [p.replace('COL Player1 --', 'Matt Savoie --') for p in self.paragraphs]
        self.paragraphs[self.paragraphs.index('Injured: None')] = 'Injured: Matthew Savoie (hand)'
        rows, _ = self.parse()
        named = [r for r in rows if 'Savoie' in r['PLAYER_NAME']]
        self.assertEqual(len(named), 2)
        self.assertTrue(all(r['MATCH_STATUS'] == 'CONFLICT' and not r['PLAYER_ID'] for r in named))

    def setUp(self):
        self.paragraphs, self.roster, self.schedule = fixtures()

    def parse(self, **kwargs):
        return parse_report(html(self.paragraphs, **kwargs), URL, DAY, NOW, self.schedule, self.roster)

    def test_projected_roles_and_absence_of_pp_are_explicit(self):
        rows, coverage = self.parse()
        self.assertEqual(len(rows), 40)
        self.assertEqual(len(coverage), 2)
        self.assertEqual(sum(r['OBSERVED_ROLE'] == 'GOALIE_LISTED' for r in rows), 4)
        self.assertTrue(all(r['MODE'] == MODE and not r['ROLE_VERIFIED']
                            and not r['CONTEXT_VERIFIED'] and not r['RECOMMENDATION_ALLOWED'] for r in rows))
        self.assertTrue(all(r['PP_UNIT'] == '' for r in rows))
        self.assertEqual({r['CONFIDENCE'] for r in rows}, {'PROJECTED'})
        self.assertTrue(all(r['MATCH_STATUS'] == 'MATCHED' for r in rows))
        self.assertTrue(all(r['PP_ASSIGNMENTS'] == 0 and r['STATUS'] == 'PARTIAL' for r in coverage))
        self.assertTrue(all('confirmation' in r['NOTES'] for r in rows if r['OBSERVED_ROLE'] == 'GOALIE_LISTED'))

    def test_explicit_pp_only_and_conflicting_units(self):
        at = self.paragraphs.index('Bruins projected lineup')
        self.paragraphs[at:at] = ['Power-play unit 1', ' -- '.join(f'COL Player{i}' for i in range(1,6))]
        rows, coverage = self.parse()
        self.assertEqual(sum(r['PP_UNIT'] == '1' for r in rows), 5)
        self.assertIn('Incomplete', coverage[0]['NOTES'])
        self.assertEqual(next(r['PP_UNIT'] for r in rows if r['PLAYER_NAME'] == 'COL Player6'), '')
        at = self.paragraphs.index('Bruins projected lineup')
        self.paragraphs[at:at] = ['PP2', ' -- '.join(f'COL Player{i}' for i in range(1,6))]
        rows, _ = self.parse()
        self.assertEqual(rows[0]['PP_UNIT'], '')
        self.assertIn('Conflicting PP', rows[0]['NOTES'])

    def test_injuries_are_reports_not_out_confirmations_and_names_are_not_guessed(self):
        i = self.paragraphs.index('Injured: None')
        self.paragraphs[i] = "Injured: Missing Star (upper body, day-to-day), O'Name Example (hand)"
        rows, _ = self.parse()
        injured = [r for r in rows if r['AVAILABILITY'] == 'INJURED_LISTED']
        self.assertEqual([r['PLAYER_NAME'] for r in injured], ['Missing Star', "O'Name Example"])
        self.assertTrue(all(r['MATCH_STATUS'] == 'UNMATCHED' and not r['PLAYER_ID'] for r in injured))

    def test_duplicate_identity_and_conflicting_active_injured_entries(self):
        self.roster.append(dict(self.roster[0]))
        self.paragraphs[self.paragraphs.index('Injured: None')] = 'Injured: COL Player1 (hand)'
        rows, _ = self.parse()
        self.assertEqual(next(r['MATCH_STATUS'] for r in rows if r['PLAYER_NAME'] == 'COL Player1'), 'CONFLICT')

    def test_missing_sections_do_not_mean_no_injuries(self):
        self.paragraphs.remove('Injured: None')
        _, coverage = self.parse()
        self.assertFalse(coverage[0]['INJURED_LIST_PRESENT'])
        self.assertIn('not assumed empty', coverage[0]['NOTES'])

    def test_utf8_names_and_suspension_are_not_misread_as_goalies(self):
        import requests
        response = requests.Response()
        response.status_code = 200
        response.encoding = 'ISO-8859-1'
        response._content = '<html>nhl.com Logan O\u2019Connor\u00a0</html>'.encode('utf-8')
        self.assertIn('O\u2019Connor', read_page(URL, lambda *a, **k:response))
        at = self.paragraphs.index('Bruins projected lineup')
        self.paragraphs.insert(at, 'Suspended: COL Player21')
        rows, coverage = self.parse()
        self.assertEqual(coverage[0]['LISTED_GOALIES'], 2)
        self.assertEqual(next(r['AVAILABILITY'] for r in rows if r['PLAYER_NAME'] == 'COL Player21'),
                         'SUSPENDED_LISTED')

    def test_wrong_matchup_wrong_day_canonical_and_future_metadata_are_rejected(self):
        self.schedule[0]['AWAY'] = 'NYR'
        with self.assertRaises(ValueError): self.parse()
        self.setUp()
        with self.assertRaises(ValueError):
            parse_report(html(self.paragraphs), URL, '2026-12-02', NOW, self.schedule, self.roster)
        with self.assertRaises(ValueError):
            parse_report(html(self.paragraphs).replace(
                'href="'+URL+'"', 'href="https://www.nhl.com/news/wrong"'), URL, DAY, NOW, self.schedule, self.roster)
        with self.assertRaises(ValueError): self.parse(modified='2026-12-02T22:00:00Z')

    def test_stale_missing_timestamp_and_late_collection_remain_review_only(self):
        _, coverage = self.parse(published='2026-11-28T12:00:00Z', modified='')
        self.assertTrue(all(r['STATUS'] == 'STALE' for r in coverage))
        _, coverage = self.parse(published='', modified='')
        self.assertTrue(all(r['STATUS'] == 'STALE' for r in coverage))
        rows, coverage = parse_report(html(self.paragraphs), URL, DAY, NOW+timedelta(hours=4),
                                      self.schedule, self.roster)
        self.assertTrue(all(r['STATUS'] == 'LATE' for r in coverage))
        self.assertTrue(all(not r['COLLECTED_BEFORE_START'] for r in rows))

    def test_discovery_filters_offsite_stale_query_and_caps_requests(self):
        index = (f'<a href="{URL}">valid</a><a href="{URL}">duplicate</a>'
                 f'<a href="{URL}?q=1">query</a><a href="{URL.replace("www.nhl.com", "evil.test")}">bad</a>'
                 f'<a href="{URL.replace("december-1", "november-30")}">stale</a>')
        self.assertEqual(report_urls(index, DAY), [URL])
        many = ''.join(f'<a href="https://www.nhl.com/news/{i}-game-preview-december-1-2026">a</a>' for i in range(30))
        self.assertEqual(len(report_urls(many, DAY)), 16)

    def test_collect_is_read_only_and_missing_reports_are_counted(self):
        before = copy.deepcopy((self.schedule, self.roster))
        calls = []
        def get(url, **kwargs):
            calls.append(url)
            self.assertFalse(kwargs['allow_redirects'])
            return Response(f'<a href="{URL}">NHL.com</a>' if url.endswith('game-previews/') else html(self.paragraphs))
        result = collect(DAY, NOW, self.schedule, self.roster, get)
        self.assertEqual(result['summary']['TEAMS_WITH_REPORTS'], 2)
        self.assertEqual(len(calls), 2)
        self.assertEqual(before, (self.schedule, self.roster))
        failed = collect(DAY, NOW, self.schedule, self.roster, lambda *a, **k: Response('', 403))
        self.assertEqual(failed['observations'], [])
        self.assertEqual(len(failed['coverage']), 2)
        self.assertTrue(all(r['STATUS'] == 'MISSING_REPORT' for r in failed['coverage']))

    def test_no_games_does_not_make_requests(self):
        get = Mock(side_effect=AssertionError('No network on off day'))
        result = collect(DAY, NOW, [], [], get)
        get.assert_not_called()
        self.assertEqual(result['summary']['STATUS'], 'NO_GAMES')

    def test_capture_time_is_after_download_not_collection_start(self):
        self.schedule[0]['COMMENCE_TIME'] = (NOW+timedelta(seconds=10)).isoformat()
        def get(url, **kwargs):
            return Response(f'<a href="{URL}">NHL.com</a>' if url.endswith('game-previews/') else html(self.paragraphs))
        with patch('nhl_free_roles.time.monotonic', side_effect=[0, 0, 20, 20]):
            result = collect(DAY, NOW, self.schedule, self.roster, get)
        self.assertTrue(all(not r['COLLECTED_BEFORE_START'] for r in result['observations']))
        self.assertTrue(all(r['STATUS'] == 'LATE' for r in result['coverage']))

    def test_second_report_for_same_matchup_is_flagged_not_silently_chosen(self):
        second = URL.replace('colorado-avalanche-boston-bruins', 'boston-bruins-colorado-avalanche')
        def get(url, **kwargs):
            return Response(f'<a href="{URL}">NHL.com</a><a href="{second}">second</a>'
                            if url.endswith('game-previews/') else html(self.paragraphs).replace(URL, url))
        result = collect(DAY, NOW, self.schedule, self.roster, get)
        self.assertTrue(all(r['STATUS'] == 'CONFLICT' for r in result['coverage']))
        self.assertFalse(result['recommendation_allowed'])

    def test_request_budget_stops_additional_reports(self):
        get = Mock(return_value=Response(f'<a href="{URL}">NHL.com</a>'))
        with patch('nhl_free_roles.time.monotonic', side_effect=[0, 91, 91]):
            result = collect(DAY, NOW, self.schedule, self.roster, get)
        self.assertEqual(get.call_count, 1)
        self.assertIn('budget exhausted', result['errors'][0])

    def test_observations_cannot_be_attached_even_if_misrouted(self):
        rows, _ = self.parse()
        misrouted = [{**rows[0], 'ROLE_DATE':DAY, 'ROLE':'F1', 'OBSERVED_AT':NOW.isoformat(),
                      'EVIDENCE_KIND':'PREGAME_OBSERVATION', 'ROLE_VERIFIED':True, 'CONTEXT_VERIFIED':True}]
        self.assertEqual(retain([], misrouted, NOW), [])
        roster = [dict(player_name=rows[0]['PLAYER_NAME'], team_abbr='COL')]
        attached, _ = attach(roster, [], misrouted, DAY, 'NHL')
        self.assertEqual(attached, roster)

    def test_observer_archive_and_sheet_failures_do_not_raise(self):
        archiver = Mock(side_effect=RuntimeError('disk'))
        book = Mock()
        book.worksheet.side_effect = RuntimeError('sheet')
        result = run_observer(DAY, NOW, [], [], book, 'test-run', archiver)
        self.assertEqual(result['mode'], MODE)
        self.assertEqual(archiver.call_args.args[:3], ('NHL', 'free-role-observations', 'test-run'))
        self.assertEqual([c.args[0] for c in book.worksheet.call_args_list],
                         ['Free_Role_History', 'Free_Role_Observations'])
        self.assertTrue(result['summary']['HISTORY_STATUS'].startswith('FAILED'))

    def test_only_dedicated_tabs_written_and_empty_snapshot_clears_old_rows(self):
        class Sheet:
            row_count, col_count = 100, 26
            def __init__(self): self.values, self.cleared = None, None
            def resize(self, **kwargs): pass
            def update(self, **kwargs):
                self.values = kwargs['values']
                self.assert_raw = kwargs['value_input_option']
            def batch_clear(self, ranges): self.cleared = ranges
        sheets = {name:Sheet() for name in ('Free_Role_Observations','Free_Role_Coverage','Free_Role_Status')}
        book = Mock()
        book.worksheet.side_effect = lambda name: sheets[name]
        publish_observation(book, collect(DAY, NOW, [], []))
        self.assertEqual(sheets['Free_Role_Observations'].values, [OBS_COLUMNS])
        self.assertEqual(sheets['Free_Role_Observations'].assert_raw, 'RAW')
        self.assertEqual(sheets['Free_Role_Observations'].cleared, ['A2:V100'])
        self.assertEqual(len(book.worksheet.call_args_list), 3)

    def test_engine_hook_is_after_pick_publication_and_does_not_attach_free_rows(self):
        source = Path('NHLEngine5-4.py').read_text()
        hook = source.rindex('run_observer(TODAY')
        self.assertGreater(hook, source.index('publish_receipts(wb, daily_picks'))
        self.assertNotIn('fetched_roles = run_observer', source)
        ast.parse(source)


if __name__ == '__main__':
    unittest.main()
