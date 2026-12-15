import copy
import json
import unittest
from datetime import datetime,timedelta,timezone
from unittest.mock import Mock

from nhl_sog_role_study import capture,report,role_signal,increase,HISTORY,POLICY
from test_nhl_role_verification import Book,Sheet

NOW=datetime(2026,12,4,22,tzinfo=timezone.utc)
START='2026-12-05T00:00:00Z'


def fixture():
    book=Book();sheet=Sheet();book.sheets['Free_Role_History']=sheet
    current=dict(MODE='OBSERVATION_ONLY',MATCH_STATUS='MATCHED',PLAYER_ID='123',TEAM='BOS',
        GAME_ID='10',GAME_START=START,DATE='2026-12-04',OBSERVED_AT=NOW.isoformat(),
        SOURCE_UPDATED_AT=NOW.isoformat(),RUN_ID='role-current',OBSERVATION_ID='current',OBSERVED_ROLE='F1')
    previous={**current,'GAME_ID':'9','GAME_START':'2026-12-03T00:00:00Z','DATE':'2026-12-02',
        'OBSERVED_AT':'2026-12-02T20:00:00Z','SOURCE_UPDATED_AT':'2026-12-02T19:00:00Z',
        'RUN_ID':'role-before','OBSERVATION_ID':'previous','OBSERVED_ROLE':'F3'}
    sheet.rows=[current,previous]
    candidate=dict(prop_type='SOG',lean='UNDER',player='Test Player',team='BOS',line=2.5,
        PICK_ODDS=-110,PICK_BOOK='book',PRICE_CAPTURED_AT=NOW.isoformat(),WORKLOAD_RECENT_MIN=18,
        WORKLOAD_EARLIER_MIN=18,WORKLOAD_STATUS='UNKNOWN')
    schedule=[dict(GAME_ID='10',GAME_DATE='2026-12-04',HOME='BOS',AWAY='COL',COMMENCE_TIME=START)]
    roster=[dict(id=123,player_name='Test Player',team_abbr='BOS')]
    return book,candidate,schedule,roster


def box():
    return dict(id=10,startTimeUTC=START,gameState='OFF',homeTeam={'abbrev':'BOS'},awayTeam={'abbrev':'COL'},
        playerByGameStats={'homeTeam':{'forwards':[dict(playerId=123,toi='22:00',sog=3)],'defense':[],'goalies':[]}})


class StudyTests(unittest.TestCase):
    def test_signals_are_prespecified_and_unknown_not_negative(self):
        self.assertEqual(role_signal('F1','F3'),'PROMOTION')
        self.assertEqual(role_signal('F3','F1'),'NO_PROMOTION')
        for a,b in [('F1',''),('D4','D3'),('D1','F3')]:self.assertEqual(role_signal(a,b),'UNKNOWN')
        self.assertIsNone(increase(20,''))
        self.assertTrue(increase(22,18))
        self.assertFalse(increase(19,18))

    def test_capture_frozen_and_idempotent_no_production_writes(self):
        book,p,s,r=fixture();before=copy.deepcopy(p)
        rows=capture(book,[p],s,r,NOW,'run1')
        capture(book,[{**p,'line':9}],s,r,NOW,'run1')
        self.assertEqual(p,before)
        self.assertEqual(len(book.sheets[HISTORY].rows),1)
        frozen=json.loads(rows[0]['INPUTS_JSON'])
        self.assertEqual(frozen['role_signal'],'PROMOTION')
        self.assertEqual(frozen['line'],2.5)
        self.assertEqual(set(book.sheets),{'Free_Role_History',HISTORY,'SOG_Study_Capture_Status'})

    def test_after_cutoff_and_bad_quotes_excluded(self):
        book,p,s,r=fixture()
        self.assertEqual(capture(book,[p],s,r,NOW+timedelta(minutes=91),'late'),[])
        for quote in [NOW+timedelta(minutes=1),NOW-timedelta(hours=3)]:
            self.assertEqual(capture(book,[{**p,'PRICE_CAPTURED_AT':quote.isoformat()}],s,r,NOW,'bad'),[])

    def test_missing_roles_retained_unknown_not_backfilled(self):
        book,p,s,r=fixture();book.sheets['Free_Role_History'].rows=[]
        rows=capture(book,[p],s,r,NOW,'first')
        details,summary=report(rows,NOW+timedelta(days=1),Mock(return_value=box()))
        self.assertEqual(details[0]['ROLE_SIGNAL'],'UNKNOWN')
        self.assertEqual(summary[0]['EVALUATED'],0)

    def test_latest_pre_cutoff_single_sample_and_shared_control(self):
        book,p,s,r=fixture();capture(book,[p],s,r,NOW,'first')
        rows=capture(book,[{**p,'line':3.5}],s,r,NOW+timedelta(minutes=20),'second')
        details,summary=report(rows,NOW+timedelta(days=1),Mock(return_value=box()))
        self.assertEqual(len(details),1)
        self.assertEqual(details[0]['CAPTURED_LINE'],3.5)
        self.assertEqual(details[0]['ACTUAL_INCREASE'],'YES')
        self.assertEqual(summary[0]['TRUE_POSITIVE'],1)
        self.assertEqual(summary[1]['FALSE_NEGATIVE'],1)
        self.assertTrue(all(not x['RECOMMENDATION_ALLOWED'] for x in details+summary))

    def test_matching_final_skips_fetch_and_failed_refresh_keeps_evidence(self):
        book,p,s,r=fixture()
        rows=capture(book,[p],s,r,NOW,'first')
        now=NOW+timedelta(days=1)
        prior,_=report(rows,now,Mock(return_value=box()))
        prior[0].pop('TEAM')
        prior[0].pop('GAME_START')
        fetch=Mock(return_value=None)
        details,_=report(rows,now,fetch,prior)
        fetch.assert_not_called()
        self.assertTrue(details[0]['ACTUAL_REUSED'])
        again,_=report(rows,now,fetch,prior,refresh_cache=True)
        self.assertEqual(fetch.call_count,1)
        self.assertEqual(again[0]['FINAL_SOG'],prior[0]['FINAL_SOG'])

    def test_future_role_and_duplicate_role_not_used(self):
        book,p,s,r=fixture()
        book.sheets['Free_Role_History'].rows[0]['OBSERVED_AT']=(NOW+timedelta(minutes=1)).isoformat()
        rows=capture(book,[p],s,r,NOW,'first')
        self.assertEqual(json.loads(rows[0]['INPUTS_JSON'])['role_signal'],'UNKNOWN')

    def test_zero_ice_time_is_not_a_true_negative(self):
        book,p,s,r=fixture();rows=capture(book,[p],s,r,NOW,'first');data=box()
        data['playerByGameStats']['homeTeam']['forwards'][0]['toi']='00:00'
        details,summary=report(rows,NOW+timedelta(days=1),Mock(return_value=data))
        self.assertEqual(details[0]['ACTUAL_INCREASE'],'UNKNOWN')
        self.assertEqual(summary[0]['EVALUATED'],0)


if __name__=='__main__':unittest.main()
