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
