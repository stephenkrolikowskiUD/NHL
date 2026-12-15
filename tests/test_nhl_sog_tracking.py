import copy
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock

from nhl_sog_tracking import COHORT, track, result_for, correction_plan, correct_eichel


def box():
    return dict(id=2026020311,startTimeUTC='2026-11-14T03:00:00Z',gameState='OFF',
        homeTeam={'abbrev':'VGK'},awayTeam={'abbrev':'SJS'},
        playerByGameStats={'homeTeam':{'forwards':[{'playerId':8478403,'toi':'21:35','sog':6}],
                                      'defense':[],'goalies':[]}})


def ledger():
    headers=['player','team','GAME_DATE','COMMENCE_TIME','prop_type','lean','line','ACTUAL_STAT','HIT','RESULT']
    common=['Jack Eichel','VGK','2026-11-13','2026-11-14T03:00:00Z','SOG']
    return [headers,common+['OVER','2.5','5.0','YES','HIT'],common+['UNDER','2.5','5.0','NO','MISS']]


class TrackingTests(unittest.TestCase):
    def test_fixed_cohort_before_games_never_fetches_and_preserves_inputs(self):
        cohort=json.loads(COHORT.read_text());before=copy.deepcopy(cohort)
        fetch=Mock()
        rows,summary=track(cohort,datetime(2026,12,3,22,tzinfo=timezone.utc),fetch)
        self.assertEqual(len(rows),88)
        self.assertEqual(cohort,before)
        fetch.assert_not_called()
        self.assertEqual(summary['PENDING_OR_UNRESOLVED'],88)
        self.assertTrue(all(not r['RECOMMENDATION_ALLOWED'] for r in rows))
        self.assertTrue(all(r['MODE']=='OBSERVATION_ONLY' for r in rows))
        self.assertTrue(any(r['ROLE_TIMING']=='AFTER_QUOTE' for r in rows))

    def test_final_stats_and_zero_minutes(self):
        candidate=dict(game_id='2026020311',start='2026-11-14T03:00:00Z',team='VGK',player_id='8478403',line='2.5',recent_min='19')
        result=result_for(candidate,box())
        self.assertEqual((result['FINAL_SOG'],result['SHADOW_RESULT']),(6,'OVER'))
        self.assertAlmostEqual(result['FINAL_TOI_MIN'],21.583,places=3)
        self.assertEqual(result_for({**candidate,'line':'6'},box())['SHADOW_RESULT'],'PUSH')
        self.assertEqual(result_for({**candidate,'line':'7'},box())['SHADOW_RESULT'],'UNDER')
        data=box();data['playerByGameStats']['homeTeam']['forwards'][0]['toi']='00:00'
        self.assertEqual(result_for(candidate,data)['SHADOW_RESULT'],'NOT_EVALUATED_ZERO_ICE_TIME')
        data=box();data['playerByGameStats']['homeTeam']['forwards']=[]
        self.assertEqual(result_for(candidate,data)['SHADOW_RESULT'],'PENDING')
        data=box();data['gameState']='LIVE'
        self.assertEqual(result_for(candidate,data)['SHADOW_RESULT'],'PENDING')
        data=box();data['playerByGameStats']['homeTeam']['forwards'][0].pop('sog')
        self.assertEqual(result_for(candidate,data)['ACTUAL_STATUS'],'SOG_UNAVAILABLE')

    def test_correction_updates_only_actual_and_is_idempotent(self):
        values=ledger();before=copy.deepcopy(values)
        edits,matches=correction_plan(values,box())
        self.assertEqual(edits,[{'range':'H2','values':[[6]]},{'range':'H3','values':[[6]]}])
        self.assertEqual(values,before)
        values[1][7]=values[2][7]='6'
        self.assertEqual(correction_plan(values,box())[0],[])

    def test_correction_refuses_changed_grade_line_or_official_stat(self):
        for col,value in [(8,'NO'),(6,'6.5'),(7,'4')]:
            values=ledger();values[1][col]=value
            with self.assertRaises(ValueError):correction_plan(values,box())
        data=box();data['playerByGameStats']['homeTeam']['forwards'][0]['sog']=5
        with self.assertRaises(ValueError):correction_plan(ledger(),data)
        with self.assertRaises(ValueError):correction_plan(ledger()[:2],box())

    def test_final_cohort_only_fetches_each_game_once(self):
        cohort=json.loads(COHORT.read_text());fetch=Mock(return_value=None)
        rows,summary=track(cohort,datetime(2026,12,5,tzinfo=timezone.utc),fetch)
        self.assertEqual(fetch.call_count,len({p['game_id'] for p in cohort['candidates']}))
        self.assertEqual(summary['PENDING_OR_UNRESOLVED'],88)

    def test_prior_verified_shots_reused_and_outcome_recomputed(self):
        cohort = json.loads(COHORT.read_text())
        now = datetime(2026,12,6,tzinfo=timezone.utc)
        fetch = Mock(return_value=None)
        prior, _ = track(cohort, now, fetch)
        for row in prior:
            row.update(ACTUAL_STATUS='PLAYED', FINAL_TOI_MIN='19.5', FINAL_SOG='0',
                       SHADOW_RESULT='OVER')
        fetch.reset_mock()
        rows, summary = track(cohort, now, fetch, prior)
        fetch.assert_not_called()
        self.assertEqual(summary['UNDER'], 88)
        self.assertTrue(all(r['ACTUAL_REUSED'] for r in rows))
        prior[0]['TEAM'] = 'wrong'
        rows, _ = track(cohort, now, fetch, prior)
        fetch.assert_called_once_with(prior[0]['GAME_ID'])
        self.assertEqual(rows[0]['SHADOW_RESULT'], 'PENDING')

    def test_live_correction_guard_rejects_ledger_drift(self):
        from unittest.mock import patch
        book=Mock();sheet=book.worksheet.return_value
        changed=ledger();changed[1][8]='NO'
        sheet.get_all_values.side_effect=[ledger(),changed]
        with patch('nhl_sog_tracking.write_rows'):
            with self.assertRaises(RuntimeError):correct_eichel(book,Mock(return_value=box()))
        sheet.batch_update.assert_not_called()


if __name__=='__main__':unittest.main()
