const {readFileSync}=require('node:fs');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const path=require('node:path');
const app={innerHTML:'',dataset:{},addEventListener(){}};
const element={addEventListener(){},value:'',focus(){}};
const storage=new Map();
const ctx=vm.createContext({console:{log(){},warn(){},error(){}},Date,Map,Set,Math,Number,String,Array,JSON,Promise,parseFloat,parseInt,isNaN,Infinity,AbortSignal,
  localStorage:{getItem(k){return storage.get(k)||null},setItem(k,v){storage.set(k,v)}},
  document:{hidden:false,activeElement:null,body:{classList:{toggle(){}}},getElementById(id){return id==='app'?app:element},querySelectorAll(){return []},addEventListener(){}},
  window:{scrollTo(){}},setInterval(){},fetch:async()=>{throw Error('unexpected network')}});
let code=readFileSync(path.join(__dirname,'../app.js'),'utf8');
code=code.slice(0,code.lastIndexOf('\nloadAllData();'));
// Replace only the transport binding in the isolated test context.
code=code.replace('const fetchSheet=', 'let fetchSheet=');
vm.runInContext(readFileSync(path.join(__dirname,'../research.js'),'utf8'),ctx);
vm.runInContext(code,ctx);
const run=s=>vm.runInContext(s,ctx);
assert.match(run(`nhlTeamLabel('bos')`),/BOS_light\.svg/);
assert.match(run(`nhlTeamLabel('bos')`),/>BOS<\/span>/);
assert.match(run(`nhlTeamLabel('')`),/>TBD<\/span>/);
assert.doesNotMatch(run(`nhlTeamLabel('<script>')`),/<img|<script>/);
assert.match(run(`renderPlayerHero('Test',{team_abbr:'BOS',opp_abbr_tonight:'NYR'},'PTS',[],false)`),/NYR_light\.svg/);
run(`st.loading=false;st.loadedAt='1:00 PM';st.slateStatus={SLATE_DATE:easternTodayISO(),GAME_COUNT:0};render()`);
assert.match(app.innerHTML,/No games scheduled today/);
for(const view of ['dashboard','gamelog','picks','stats','entry','method','lookup','leaders']){
  run(`switchTab('${view}')`);assert.match(app.innerHTML,/NHL DFS Dashboard/);
}
run(`st.slateStatus={SLATE_DATE:'2025-01-01',GAME_COUNT:1};render()`);
assert.match(app.innerHTML,/Older snapshot/);
// Filter controls must close before the cards, not swallow them into a flex row.
run(`originalStreaks=getStreaks;getStreaks=()=>[{player:'Long Player Name',team:'BOS',opp:'NYR',propType:'skt',streak:4,label:'Point Streak',emoji:'',desc:'games with a point',recentVals:[1,2,1,1],threshold:1,avgDuring:'1.25',seasAvg:'1.00'}];st.streakFilter='all';st.picksView='streaks';switchTab('picks')`);
const streakFilters=app.innerHTML.match(/<div class="streak-filters">([\s\S]*?)<\/div><div class="cards-grid">/);
assert.ok(streakFilters,'Streak cards must be siblings of the filters');
assert.equal((streakFilters[1].match(/<button\b/g)||[]).length,3);
assert.equal((streakFilters[1].match(/<\/button>/g)||[]).length,3);
assert.doesNotMatch(streakFilters[1],/<div\b/);
assert.match(streakFilters[1],/aria-pressed="true"/);
run(`setStreakFilter('gol')`);assert.match(app.innerHTML,/No active streaks/);
run(`getStreaks=originalStreaks;st.streakFilter='all';st.picksView='shortlist'`);
// A small named fixture exercises refresh success/failure without touching Sheets.
run(`fixture={Tonights_Skaters:[{player_name:'Test Skater',team_abbr:'BOS',opp_abbr_tonight:'NYR'}],Skater_Game_Logs:[{player_name:'Test Skater',game_date:'2026-10-06',PTS:1}],Tonights_Goalies:[{player_name:'Test Goalie',team_abbr:'NYR',opp_abbr_tonight:'BOS'}],Goalie_Game_Logs:[{player_name:'Test Goalie',game_date:'2026-10-06',SV:20}],Slate_Status:[{SLATE_DATE:easternTodayISO(),GAME_COUNT:1,PROP_COUNT:0}]};fetchSheet=async name=>fixture[name]||[];st.mode='goalie';st.player='Test Goalie';st.metric='SV';st.line='22.5';st.activeTab='gamelog';st.oppFilter='BOS'`);
async function refresh(){run('loadAllData()');await new Promise(resolve=>setImmediate(resolve));}
run(`const statusRow={SLATE_DATE:easternTodayISO(),STATUS:'READY',RUN_ID:'latest',PICK_COUNT:1};
const nowQuote=new Date().toISOString();
const snapshotRow={DATE:easternTodayISO(),player:'Example',rank:1,prop_type:'SOG',lean:'OVER',
  RUN_ID:'latest',COMMENCE_TIME:new Date(Date.now()+3600000).toISOString(),
  QUOTE_TIME:nowQuote,REFERENCE_QUOTE_TIME:nowQuote};`);
assert.equal(run('currentSnapshot([snapshotRow],statusRow).length'),1);
assert.equal(run("currentSnapshot([{...snapshotRow,RUN_ID:'old'}],statusRow)"),null);
assert.equal(run('currentSnapshot([],statusRow)'),null);
assert.equal(run('currentSnapshot([],{...statusRow,PICK_COUNT:0}).length'),0);
assert.equal(run("currentSnapshot([{...snapshotRow,QUOTE_TIME:'2000-01-01T00:00:00Z'}],statusRow).length"),0);
(async()=>{
  await refresh();
  run(`fixture.Slate_Status=[statusRow];fixture.Picks_Current=[snapshotRow];fixture.Daily_Picks=[{player:'Old'}]`);
  await refresh();
  assert.equal(run("st.picks[0].player"),'Example');
  assert.equal(run("st.picksHistory[0].player"),'Old');
  run("fixture.Picks_Current=[]");
  await refresh();
  assert.equal(run("st.picks.length"),0);
  assert.equal(run("st.boardUnavailable"),true);
  assert.equal(run('st.player'),'Test Goalie');assert.equal(run('st.mode'),'goalie');assert.equal(run('st.line'),'22.5');assert.equal(run('st.activeTab'),'gamelog');assert.equal(run('st.oppFilter'),'BOS');
  run(`fetchSheet=async()=>{throw Error('offline')}`);await refresh();
  assert.equal(run('st.gTonight.length'),1);assert.match(run('st.refreshError'),/Refresh failed/);assert.equal(run('st.refreshing'),false);
  run(`fetchSheet=async name=>name==='Slate_Status'?[{SLATE_DATE:easternTodayISO(),GAME_COUNT:0}]:fixture[name]||[]`);await refresh();
  assert.equal(run('st.tonight.length'),0);assert.equal(run('st.gTonight.length'),0);assert.equal(run('st.props.length'),0);
  run(`st.tonight=[{player_name:"Test Player",team_abbr:"BOS",opp_abbr_tonight:"NYR",SLATE_DATE:easternTodayISO(),COMMENCE_TIME:new Date(Date.now()+3600000).toISOString(),
    WORKLOAD_DATE:easternTodayISO(),WORKLOAD_STATUS:'UNKNOWN',WORKLOAD_POLICY:'workload-stability-v2',WORKLOAD_HISTORY_OK:true}];st.gTonight=[];
    st.gameLogs=[1,2,3].map((n)=>({player_name:"Test Player",player_id:1,game_date:easternTodayISO(),SEASON_ID:rrSeason(),GAME_TYPE:2,PTS:n,TOI:'20:30'}));
    st.gameLogs.push({player_name:"Test Player",game_date:'2026-03-01',GAME_TYPE:2,SEASON_ID:'20252026',PTS:100});
    st.props=[{PLAYER_NAME:"Test Player",METRIC:"PTS",DK_LINE:2,OVER_ODDS:150,UNDER_ODDS:-200,REFERENCE_BOOK:'book',QUOTE_TIME:new Date().toISOString(),LAST_UPDATED:easternTodayISO()+' 12:00'}];
    st.dataVersion++;resetDerived();st.picksView='shortlist';switchTab('picks')`);
  assert.match(app.innerHTML,/PUBLISHED ENGINE BOARD/);
  assert.match(app.innerHTML,/Engine Picks/);
  assert.doesNotMatch(app.innerHTML,/AI Picks/);
  assert.equal(run('rrShortlistRows().length'),0,'market rows cannot fill an empty board');
  assert.equal(run('getSmartSlips().legs.length'),0);
  run("switchPicksView('bets')");
  assert.match(app.innerHTML,/MARKET RESEARCH/);
  assert.doesNotMatch(app.innerHTML,/Same-Stat Parlays/);
  assert.equal(run("rrScopeRows(st.gameLogs).length"),3);
  assert.equal(run("rrAvg(rrScopeRows(st.gameLogs),'PTS')"),2);
  assert.equal(run("rrToi('20:30')"),20.5);
  assert.equal(run("rrCounts(st.gameLogs.slice(0,3),'PTS',2,'UNDER').pushes"),1);
  assert.equal(run('rrSignalRows().length'),1,'unknown lower is not shortlisted');
  assert.equal(run("workloadAllowsSide('Test Player','OVER',false,'PPP')"),false);
  run("st.tonight[0].WORKLOAD_STATUS='CHANGING'");
  assert.equal(run('rrSignalRows().length'),0,'changing workload excludes both sides');
  run("Object.assign(st.tonight[0],{WORKLOAD_STATUS:'UNKNOWN',WORKLOAD_HISTORY_OK:'FALSE'})");
  assert.equal(run('rrSignalRows().length'),0,'insufficient history excludes both sides');
  run("st.tonight[0].WORKLOAD_HISTORY_OK='TRUE'");
  assert.match(run('workloadResearchHTML()'),/research only/);
  run(`Object.assign(st.tonight[0],{WORKLOAD_POLICY:'workload-stability-v2',WORKLOAD_STATUS:'STABLE',WORKLOAD_DATE:easternTodayISO(),WORKLOAD_CHECKED_AT:new Date().toISOString(),WORKLOAD_VALID_UNTIL:new Date(Date.now()+3600000).toISOString()})`);
  assert.equal(run('rrSignalRows().length'),2,'verified stable lower remains available');
  run("st.tonight[0].LIVE_PP_CONFIRMED=true");
  assert.equal(run("workloadAllowsSide('Test Player','OVER',false,'PPP')"),true);
  run("st.gTonight=[{...st.tonight[0],player_name:'Test Goalie',LIVE_START_CONFIRMED:false}]");
  assert.equal(run("workloadAllowsSide('Test Goalie','OVER',true,'SV')"),false);
  run("st.gTonight[0].LIVE_START_CONFIRMED=true");
  assert.equal(run("workloadAllowsSide('Test Goalie','OVER',true,'SV')"),true);
  run("st.gTonight=[]");
  run("st.tonight[0].WORKLOAD_BASELINE_SINCE='2026-11-15'");
  assert.equal(run("workloadLogs(st.tonight[0].player_name,[{game_date:'2026-11-01'},{game_date:'2026-11-20'}]).length"),1,'ranking excludes old role games');
  run("delete st.tonight[0].WORKLOAD_BASELINE_SINCE");
  run(`st.tonight[0].WORKLOAD_VALID_UNTIL=new Date(Date.now()-1000).toISOString()`);
  assert.equal(run('rrSignalRows().length'),1,'expired verification fails closed');
  assert.equal(run("workloadAllowsSide('Test Player','OVER',false,'PPP')"),false);
  run(`st.tonight[0].WORKLOAD_VALID_UNTIL=new Date(Date.now()+3600000).toISOString()`);
  run(`rrHandle('trayToggle',rrLegKey(rrSignalRows()[0]),0,{});rrPersist()`);
  assert.equal(run('rrState().tray.length'),1);
  run('st.research=null;rrState()');
  assert.equal(run('rrState().tray.length'),1);
  const capturedOdds=run('rrState().tray[0].odds');
  run(`st.props[0].OVER_ODDS=250;st.props[0].UNDER_ODDS=-300;st.dataVersion++;resetDerived()`);
  assert.equal(run('rrState().tray[0].odds'),capturedOdds);
  run(`rrHandle('builderGame','BOS|NYR',0,{});rrHandle('builderAdd',rrLegKey(rrBuilderCandidates()[0]),0,{});rrHandle('builderAdd',rrLegKey(rrBuilderCandidates()[1]),0,{})`);
  assert.equal(run('rrState().builderLegs.length'),1);
  assert.match(run('rrState().notice'),/already selected/);
  run(`rrHandle('builderSave','',0,{})`);
  assert.equal(run('rrState().savedEntries.length'),1);
  run(`rrState().builderLegs[0].start=Date.now()-1000;rrHandle('builderSave','',0,{})`);
  assert.equal(run('rrState().savedEntries.length'),1);
  run(`st.tonight[0].COMMENCE_TIME=new Date(Date.now()-1000).toISOString();st.dataVersion++;resetDerived()`);
  assert.equal(run('rrSignalRows().length'),0);
  // The engine chose a different price and market than the raw feed. The
  // historical filter, saved research tray and small log sample are irrelevant.
  run(`st.tonight[0].COMMENCE_TIME=snapshotRow.COMMENCE_TIME;
    st.tonight.push(...['Second','Third','Fourth','Fifth'].map((name,i)=>({
      ...st.tonight[0],player_name:name,team_abbr:['BOS','TOR','TOR','NYR'][i]})));
    st.slateStatus={...statusRow,PICK_COUNT:5};
    st.boardUnavailable=false;
    st.picks=currentSnapshot(st.tonight.map((row,i)=>({...snapshotRow,rank:i+1,team:row.team_abbr,
      player:row.player_name,lean:i===0?'UNDER':'OVER',line:1.5,PICK_LINE:1.5,
      PICK_BOOK:i===0?'betmgm':'draftkings',PICK_ODDS:i===0?-120:110,
      RECOMMENDATION_STATUS:'ELIGIBLE',rationale:'Published selection'})),st.slateStatus);
    rrState().shortMetric='PPP';st.dataVersion++;resetDerived();switchPicksView('shortlist')`);
  assert.equal(run("rrShortlistRows().map(x=>x.rank).join(',')"),'1,2,3,4,5');
  assert.equal((app.innerHTML.match(/class="rr-short-row"/g)||[]).length,5);
  assert.match(app.innerHTML,/UNDER 1.5/);
  assert.match(app.innerHTML,/BetMGM/);
  assert.doesNotMatch(app.innerHTML,/\+250|\+150/);
  assert.equal(run("rrVisibleTray().length"),0,'research saves do not populate Shortlist');
  run("rrHandle('trayToggle',rrLegKey(rrShortlistRows()[0]),0,{})");
  assert.equal(run("rrVisibleTray().length"),1);
  run("rrHandle('trayClear','',0,{})");
  assert.equal(run("rrState().tray.length"),1,'clearing engine saves preserves historical saves');
  run("switchPicksView('picks')");
  assert.match(app.innerHTML,/Published selection/);
  assert.match(app.innerHTML,/BetMGM -120/);
  run("switchPicksView('slips')");
  assert.match(app.innerHTML,/Different books/);
  assert.match(app.innerHTML,/BetMGM -120/);
  assert.doesNotMatch(app.innerHTML,/AI-BACKED|PAYOUT|\+250/);
  for(const n of [3,4,5]){
    const slips=run('getSmartSlips().slips'+n);
    assert.ok(slips.length>0&&slips.length<=8);
    for(const {legs} of slips){
      assert.equal(new Set(legs.map(x=>x.player)).size,n);
      for(const leg of legs){
        assert.ok(legs.filter(x=>x.team===leg.team).length<=2);
        const pick=run('st.picks['+(leg.rank-1)+']');
        assert.deepEqual([leg.player,leg.metric,leg.lean,leg.line,leg.odds,leg.book],
          [pick.player,pick.prop_type,pick.lean,pick.line,pick.PICK_ODDS,pick.PICK_BOOK]);
      }
    }
  }
  run("st.picks[0].REFERENCE_QUOTE_TIME='2000-01-01T00:00:00Z';st.picks[1].COMMENCE_TIME=new Date(Date.now()-1000).toISOString();st.picks[2].RECOMMENDATION_STATUS='RESEARCH_ONLY'");
  assert.equal(run("rrShortlistRows().map(x=>x.rank).join(',')"),'4,5');
  assert.equal(run("getSmartSlips().slips3.length"),0,'do not reuse cached slips');
  run("st.picks[3].PICK_LINE=2;st.picks[4].PICK_ODDS='';setSlipLegs('3')");
  assert.match(app.innerHTML,/No open engine picks/);
  assert.equal(run("getSmartSlips().legs.length"),0);
  run("st.picks=[];st.tonight=st.tonight.slice(0,1);st.dataVersion++;resetDerived()");
  assert.equal(run("rrProfit({HIT:'YES',PICK_ODDS:150,PICK_BOOK:'book'})"),1.5);
  assert.equal(run("rrProfit({HIT:'YES'})"),null);
  run(`st.research.lookupPlayer='Test Player';st.research.lookupMode='skater';switchTab('lookup')`);
  assert.match(app.innerHTML,/THE PLAYER LIBRARY/);
  assert.match(app.innerHTML,/Current|current/);
  assert.equal(run('rrCompletedLog(st.gameLogs[0])'),false);
  run(`st.schedule=[{GAME_DATE:easternTodayISO(),GAME_ID:'123',GAME_STATE:'FINAL'}];st.gameLogs[0].gameId='123'`);
  assert.equal(run('rrCompletedLog(st.gameLogs[0])'),true);
  run(`switchTab('leaders')`);assert.match(app.innerHTML,/Daily leaders/);
  run(`st.comparisonPerformance=[{POLICY:'first-pregame-selection-v1',SPORT:'NHL',SURFACE:'RESEARCH_FEED',EVIDENCE:'ALL',TIME_WINDOW:'last_30d',N_SELECTED:2,N_HITS:1,N_MISSES:1,N_PUSHES:0,N_DNP:0,N_PENDING:0,N_PRICED:2,HIT_RATE:0.5,ROI_PCT:-5,NET_UNITS:-0.1}];switchTab('stats')`);assert.match(app.innerHTML,/Recorded-price return/);
  assert.match(app.innerHTML,/Publication evidence/);
  assert.match(run("renderPublicationEvidence([{TIME_WINDOW:'all_time',DIMENSION_TYPE:'publication_cohort',DIMENSION_VALUE:'RECONSTRUCTED_PREGAME_FEED',N_PICKS_DECISIVE:2,HIT_RATE:0.5,ACTUAL_ROI_PCT:-5}], 'all_time')"),/Reconstructed pregame feed/);
  assert.match(run("renderPublicationEvidence([{TIME_WINDOW:'all_time',DIMENSION_TYPE:'publication_cohort',DIMENSION_VALUE:'VERIFIED_PREGAME_FEED',N_PICKS_DECISIVE:2,HIT_RATE:0.5,ACTUAL_ROI_PCT:-5}], 'all_time')"),/Verified pregame feed.*2 decisive.*-5.0%/);
  assert.equal(run(`JSON.stringify(rrPerformanceWindow(['2026-10-14','2026-10-15','2026-11-13','2026-11-14','bad'].map(DATE=>({DATE})), 'last_30d', '2026-11-13').map(p=>p.DATE))`),JSON.stringify(['2026-10-15','2026-11-13']));
  assert.equal(run(`rrPerformanceWindow([{DATE:'2026-11-14'},{DATE:'bad'},{DATE:'2026-10-14'}], 'all_time', '2026-11-13').length`),1);
  const publicationFixture = "[{TIME_WINDOW:'last_30d',DIMENSION_TYPE:'publication_cohort',DIMENSION_VALUE:'RECONSTRUCTED_PREGAME_FEED',N_PICKS_DECISIVE:435},{TIME_WINDOW:'last_30d',DIMENSION_TYPE:'publication_cohort',DIMENSION_VALUE:'LATE_OR_UNVERIFIED',N_PICKS_DECISIVE:81}]";
  assert.match(run(`renderPublicationEvidence(${publicationFixture},'last_30d',495)`),/Counts differ/);
  assert.doesNotMatch(run(`renderPublicationEvidence(${publicationFixture},'last_30d',516)`),/Counts differ/);
  console.log('PASS: dashboard views, publication reconciliation, date windows and actual returns');
})().catch(e=>{console.error(e);process.exitCode=1});
