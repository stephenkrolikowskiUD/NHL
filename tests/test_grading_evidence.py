import unittest
from grading_evidence import identities, resolve_game, player_stats

class EvidenceTests(unittest.TestCase):
 def setUp(self):
  self.pick={'player':'Connor McDavid','team':'EDM','COMMENCE_TIME':'2026-11-29T03:00:00Z'}
  self.game={'id':2026020427,'gameState':'OFF','startTimeUTC':'2026-11-29T03:00:00Z','awayTeam':{'abbrev':'EDM'},'homeTeam':{'abbrev':'SEA'}}
  self.p={'playerId':8478402,'name':{'default':'C. McDavid'},'goals':1,'assists':1,'points':2,'sog':2,'powerPlayGoals':0,'toi':'26:38'}
  self.box={**self.game,'playerByGameStats':{'awayTeam':{'forwards':[self.p],'defense':[],'goalies':[]},'homeTeam':{'forwards':[],'defense':[],'goalies':[]}}}
  self.ids=identities([{'player_name':'Connor McDavid','player_id':'8478402'}])
 def test_exact_game_and_player_even_when_date_has_partial_logs(self):
  g=resolve_game(self.pick,[self.game]);self.assertEqual(g['id'],2026020427);s=player_stats(self.pick,g,self.box,self.ids);self.assertEqual(s['SOG'],2);self.assertEqual(s['PTS'],2);self.assertIsNone(s['PPP'])
 def test_stale_wrong_game_or_nonfinal_rejected(self):
  self.assertIsNone(resolve_game(self.pick,[{**self.game,'startTimeUTC':'2026-11-28T03:00:00Z'}]));self.assertIsNone(resolve_game(self.pick,[{**self.game,'gameState':'LIVE'}]));self.assertIsNone(resolve_game(self.pick,[self.game,self.game]));self.assertIsNone(player_stats(self.pick,self.game,{**self.box,'id':2026020414},self.ids))
 def test_missing_and_ambiguous_id_are_unavailable_not_dnp(self):
  self.assertIsNone(player_stats(self.pick,self.game,self.box,{}));ids=identities([{'player_name':'Connor McDavid','player_id':'8478402'},{'player_name':'Connor McDavid','player_id':'999'}]);self.assertIsNone(player_stats(self.pick,self.game,self.box,ids));self.box['playerByGameStats']['awayTeam']['forwards']=[];self.assertIsNone(player_stats(self.pick,self.game,self.box,self.ids))
 def test_missing_stat_not_fabricated_and_wrong_team_rejected(self):
  self.assertIsNone(player_stats(self.pick,self.game,self.box,self.ids)['BLK']);self.box['awayTeam']={'abbrev':'OTHER'};self.assertIsNone(player_stats(self.pick,self.game,self.box,self.ids))
 def test_zero_is_measured_and_goalie_saves_supported(self):
  p={**self.p,'goals':0,'assists':0};self.box['playerByGameStats']['awayTeam']['forwards']=[p];self.assertEqual(player_stats(self.pick,self.game,self.box,self.ids)['G'],0);self.box['playerByGameStats']['awayTeam']['forwards']=[];self.box['playerByGameStats']['awayTeam']['goalies']=[{'playerId':8478402,'saves':21,'decision':'W','toi':'60:00'}];s=player_stats(self.pick,self.game,self.box,self.ids);self.assertEqual(s['SV'],21);self.assertEqual(s['W'],1)

 def test_dressed_goalie_without_ice_time_is_not_a_graded_zero(self):
  self.box['playerByGameStats']['awayTeam']['forwards']=[];self.box['playerByGameStats']['awayTeam']['goalies']=[{'playerId':8478402,'saves':0,'toi':'00:00'}];self.assertIsNone(player_stats(self.pick,self.game,self.box,self.ids))

class ConfirmedEvidenceTests(EvidenceTests):
 def setUp(self):
  super().setUp()
  self.game['awayTeam']['score']=1;self.game['homeTeam']['score']=1
  self.box['awayTeam']['score']=1;self.box['homeTeam']['score']=1
  self.p.update(goals=1,assists=0)
  self.landing={**self.game,'summary':{'scoring':[{'periodDescriptor':{'periodType':'REG'},'goals':[
   {'eventId':1,'teamAbbrev':{'default':'EDM'},'strength':'pp','playerId':8478402,'assists':[]},
   {'eventId':2,'teamAbbrev':{'default':'SEA'},'strength':'ev','playerId':123,'assists':[]}]}]}}
 def test_power_play_goals_and_assists_are_credited_by_id(self):
  from grading_evidence import power_play_points
  self.assertEqual(power_play_points(self.pick,self.game,self.box,self.ids,self.landing),1)
  goal=self.landing['summary']['scoring'][0]['goals'][0];goal.update(playerId=5,assists=[{'playerId':8478402}]);self.p.update(goals=0,assists=1)
  self.assertEqual(power_play_points(self.pick,self.game,self.box,self.ids,self.landing),1)
  goal['strength']='ev';self.assertEqual(power_play_points(self.pick,self.game,self.box,self.ids,self.landing),0)
 def test_shootout_only_changes_team_score(self):
  from grading_evidence import power_play_points
  from copy import deepcopy
  landing=deepcopy(self.landing)
  landing.update(periodDescriptor={'periodType':'SO'})
  landing['awayTeam']['score']=2
  periods=landing['summary']['scoring']
  periods[0]['periodDescriptor']={'periodType':'REG'}
  for kind in ('REG','REG','OT','SO'):
   periods.append({'periodDescriptor':{'periodType':kind},'goals':[]})
  deciding={'playerId':8478402,'awayScore':2,'homeScore':1,'teamAbbrev':{'default':'EDM'}}
  periods[-1]['goals'].append(deciding)
  def result():
   return power_play_points(self.pick,self.game,self.box,self.ids,landing)
  self.assertEqual(result(),1)
  deciding['teamAbbrev']['default']='SEA'
  self.assertIsNone(result())
  deciding['teamAbbrev']['default']='EDM'
  periods[0]['goals'][0]['strength']='ev'
  self.assertEqual(result(),0)
  periods[0]['goals'].pop()
  self.assertIsNone(result())

 def test_partial_ambiguous_or_inconsistent_scoring_stays_unavailable(self):
  from copy import deepcopy
  from grading_evidence import power_play_points
  for mutate in [lambda x:x.update(id=1),lambda x:x.update(gameState='LIVE'),lambda x:x['summary']['scoring'][0]['goals'].pop(),lambda x:x['summary']['scoring'][0]['goals'][0].pop('strength'),lambda x:x['summary']['scoring'][0]['goals'][0].update(eventId=2),lambda x:x['summary']['scoring'][0]['goals'][0].update(playerId=999)]:
   x=deepcopy(self.landing);mutate(x);self.assertIsNone(power_play_points(self.pick,self.game,self.box,self.ids,x))
 def test_confirmed_dnp_requires_exact_identity_game_and_explicit_evidence(self):
  from grading_evidence import confirmed_dnp
  self.box['playerByGameStats']['awayTeam']['forwards']=[]
  evidence=[{'game_id':'2026020427','player_id':'8478402','team':'EDM','status':'confirmed_not_played','source':'https://www.nhl.com/news/example'}]
  self.assertTrue(confirmed_dnp(self.pick,self.game,self.box,self.ids,evidence));self.assertFalse(confirmed_dnp(self.pick,self.game,self.box,self.ids,[]))
  for key,val in [('game_id','1'),('player_id','1'),('team','SEA'),('status','out'),('source','https://example.com/')]:
   x=[{**evidence[0],key:val}];self.assertFalse(confirmed_dnp(self.pick,self.game,self.box,self.ids,x))
  self.assertFalse(confirmed_dnp(self.pick,self.game,self.box,self.ids,evidence*2))
  self.box['playerByGameStats']['awayTeam']['forwards']=[self.p];self.assertFalse(confirmed_dnp(self.pick,self.game,self.box,self.ids,evidence))
 def test_bench_goalie_zero_time_is_explicit_but_missing_time_is_not(self):
  from grading_evidence import confirmed_dnp
  self.box['playerByGameStats']['awayTeam']['forwards']=[];g={'playerId':8478402,'toi':'00:00'};self.box['playerByGameStats']['awayTeam']['goalies']=[g]
  self.assertTrue(confirmed_dnp(self.pick,self.game,self.box,self.ids));g['toi']='';self.assertFalse(confirmed_dnp(self.pick,self.game,self.box,self.ids));g['toi']='01:00';self.assertFalse(confirmed_dnp(self.pick,self.game,self.box,self.ids))
