/* NHL research workspace. Historical observations are not forecast probabilities. */
const RR_STORAGE='nhl-research-v1';
function nhlTeamLabel(value){
  const team=String(value||'').trim().toUpperCase();
  const safe=/^[A-Z]{2,3}$/.test(team);
  return `<span class="nhl-team-label">${safe?`<img class="nhl-team-logo" src="https://assets.nhle.com/logos/nhl/svg/${team}_light.svg" alt="" width="28" height="28" loading="lazy" decoding="async" onerror="this.remove()"/>`:''}<span>${esc(team||'TBD')}</span></span>`;
}
function rrRead(){try{const x=JSON.parse(localStorage.getItem(RR_STORAGE)||'{}');return x&&typeof x==='object'?x:{}}catch{return {}}}
function rrState(){if(!st.research){const saved=rrRead();st.research={scope:'current',window:10,lean:'OVER',lookup:'',lookupMode:'skater',lookupPlayer:'',lookupMetric:'PTS',leadersDate:'',leadersMetric:'PTS',leadersMode:'skater',shortMetric:'ALL',shortScope:'current',tray:Array.isArray(saved.tray)?saved.tray.filter(x=>x&&typeof x==='object').slice(0,100):[],savedEntries:Array.isArray(saved.savedEntries)?saved.savedEntries.filter(x=>x&&typeof x==='object'&&Array.isArray(x.legs)).slice(0,20):[],builderGame:'',builderLegs:[],notice:''}}return st.research}
function rrPersist(){const r=rrState();try{localStorage.setItem(RR_STORAGE,JSON.stringify({tray:r.tray,savedEntries:r.savedEntries}));return true}catch{r.notice='Browser storage is unavailable. These selections will last only for this session.';return false}}
function rrNum(v){if(v===null||v===undefined||String(v).trim()==='')return null;const n=Number(v);return Number.isFinite(n)?n:null}
function rrFmt(v,d=1){return v===null||v===undefined||!Number.isFinite(Number(v))?'—':Number(v).toFixed(d)}
function rrToi(v){if(typeof v==='string'&&v.includes(':')){const a=v.split(':').map(Number);return a.length===2&&a.every(Number.isFinite)&&a[1]>=0&&a[1]<60?a[0]+a[1]/60:null}return rrNum(v)}
function rrValue(row,metric){if(metric==='TOI')return rrToi(row.TOI);if(COMBO_STATS[metric]){const a=COMBO_STATS[metric].map(k=>rrNum(row[k]));return a.some(x=>x===null)?null:a.reduce((x,y)=>x+y,0)}return rrNum(row[propToLogCol(metric)])}
function rrSeason(day=easternTodayISO()){const match=String(day).match(/^(\d{4})-(\d{2})-\d{2}/);if(!match)return '';const y=+match[1]-(+match[2]<7?1:0);return `${y}${y+1}`}
function rrType(row){const type=rrNum(row.GAME_TYPE||row.gameTypeId||row.game_type);if([1,2,3].includes(type))return type;const id=String(row.gameId||row.game_id||'');return /^\d{10}(?:\.0)?$/.test(id)&&[1,2,3].includes(Number(id.slice(4,6)))?Number(id.slice(4,6)):null}
function rrScopeRows(rows,scope='current'){const current=rrSeason();const y=+current.slice(0,4);const prior=`${y-1}${y}`;return rows.filter(row=>{if(scope==='all')return true;const season=String(row.SEASON_ID||rrSeason(row.game_date));return season===(scope==='prior'?prior:current)&&rrType(row)===(scope==='playoffs'?3:2)})}
function rrScopeName(scope){return {current:'This season · regular season',prior:'Prior season · regular season',playoffs:'This season · playoffs',all:'All loaded history (includes unclassified games)'}[scope]||scope}
function rrScopeSelect(value,action){return `<select aria-label="Sample period" data-rr="${action}">${['current','prior','playoffs','all'].map(v=>`<option value="${v}" ${value===v?'selected':''}>${rrScopeName(v)}</option>`).join('')}</select>`}
function rrAvg(rows,metric){const v=rows.map(r=>rrValue(r,metric)).filter(x=>x!==null);return v.length?v.reduce((a,b)=>a+b,0)/v.length:null}
function rrCounts(rows,metric,line,lean='OVER'){const values=rows.map(r=>rrValue(r,metric)).filter(x=>x!==null);let wins=0,losses=0,pushes=0;for(const v of values){if(v===line)pushes++;else if(lean==='UNDER'?v<line:v>line)wins++;else losses++}return {wins,losses,pushes,n:values.length,rate:wins+losses?wins/(wins+losses):null}}
function rrRoster(name,isG){return getTonightPlayerRow(name,isG)||{}}
function rrSourceDate(row){return String(row.SLATE_DATE||row.LAST_UPDATED||'').slice(0,10)}
function rrIsCurrent(row){return rrSourceDate(row)===easternTodayISO()}
function rrTime(value){const n=parseStartMs(value);return n===null||!Number.isFinite(n)?'Start time unavailable':new Date(n).toLocaleString('en-US',{timeZone:'America/New_York',weekday:'short',hour:'numeric',minute:'2-digit',timeZoneName:'short'})}
function rrPlayerIdentity(name,row={},isG=false){const pid=String(row.player_id||'');const team=String(row.team_abbr||'').toUpperCase();const initials=String(name).split(/\s+/).map(x=>x[0]||'').slice(0,2).join('');const safe=/^\d+$/.test(pid)&&/^[A-Z]{2,3}$/.test(team);return `<div class="rr-identity"><div class="rr-avatar"><span>${esc(initials)}</span>${safe?`<img src="https://assets.nhle.com/mugs/nhl/${rrSeason()}/${team}/${pid}.png" alt="" loading="lazy" onerror="this.remove()"/>`:''}</div><div><h2>${esc(name||'Select a player')}</h2><p>${/^[A-Z]{2,3}$/.test(team)?`<img class="rr-logo" src="https://assets.nhle.com/logos/nhl/svg/${team}_light.svg" alt="${esc(team)}" onerror="this.remove()"/>`:''}${esc(team||'Team unavailable')} · ${esc(row.position|| (isG?'G':'Skater'))}</p></div></div>`}
function rrEmpty(title,copy){return `<div class="rr-empty"><h3>${esc(title)}</h3><p>${esc(copy)}</p></div>`}
function rrMetricOptions(isG,selected){return (isG?G_METRICS:S_METRICS).map(m=>`<option ${m===selected?'selected':''} value="${m}">${m}</option>`).join('')}
function rrRolePanel(name,isG,scope){const row=rrRoster(name,isG);const rows=rrScopeRows(getPlayerLogs(name,isG),scope);const l5=rrAvg(rows.slice(0,5),'TOI'),season=rrAvg(rows,'TOI');const pp=rrAvg(rows.slice(0,5),'PPP');const current=rrIsCurrent(row);const team=row.team_abbr;const today=easternTodayISO();const yesterday=new Date(Date.parse(today+'T12:00:00Z')-864e5).toISOString().slice(0,10);const schedule=st.schedule||[];const yesterdayKnown=schedule.some(g=>g.GAME_DATE===yesterday);const playedYesterday=schedule.some(g=>g.GAME_DATE===yesterday&&(g.HOME===team||g.AWAY===team));const start=getRowStartMs(row);return `<section class="rr-panel rr-context-column"><h3>Role & matchup</h3><div class="rr-facts"><div><span>Recent ice time · L5</span><strong>${rrFmt(l5)} min</strong></div><div><span>Sample ice time</span><strong>${rrFmt(season)} min</strong></div>${!isG?`<div><span>Power-play points · L5</span><strong>${rrFmt(pp,2)}</strong></div><div><span>Line / PP unit</span><strong>${esc(row.LINE_ASSIGNMENT||'Not provided')} / ${esc(row.PP_UNIT||'Not provided')}</strong></div>`:''}<div><span>${isG?'Starter status':'Opponent goalie'}</span><strong>${current?esc(isG?(row.starter_status||'Unconfirmed'):(row.opp_goalie_name||'Unconfirmed')):'No current confirmation'}</strong></div>${!isG?`<div><span>Goalie status</span><strong>${current?esc(row.opp_goalie_status||'Unconfirmed'):'—'}</strong></div>`:''}<div><span>Team schedule</span><strong>${!current?'No current slate':row.BACK_TO_BACK==='YES'||playedYesterday?'Back-to-back':row.BACK_TO_BACK==='NO'||yesterdayKnown?'No game yesterday':'Prior-day schedule unavailable'}</strong></div><div><span>Matchup / start</span><strong>${current?`${esc(row.opp_abbr_tonight||'TBD')} · ${rrTime(start===null?'':new Date(start).toISOString())}`:'Not on a verified current slate'}</strong></div></div><p class="rr-note">${esc(rrScopeName(scope))}. Ice time and power-play points describe observed usage; they do not confirm a line assignment.</p></section>`}
function rrChartSample(selected,r){
  const opponents=[...new Set(selected.map(g=>g.opp_abbr).filter(Boolean))].sort();
  const opponent=opponents.includes(r.chartOpponent)?r.chartOpponent:'ALL';
  const venue=['Home','Away'].includes(r.chartVenue)?r.chartVenue:'ALL';
  const matching=selected.filter(g=>(opponent==='ALL'||g.opp_abbr===opponent)&&(venue==='ALL'||g.home_away===venue));
  const rows=r.window==='all'?matching:matching.slice(0,[5,10,20].includes(Number(r.window))?Number(r.window):10);
  return {opponents,opponent,venue,matching,rows};
}
function rrAverageCard(label,rows,metric){
  const n=rows.filter(g=>rrValue(g,metric)!==null).length;
  return `<div class="rr-average"><span>${esc(label)}</span><strong>${rrFmt(rrAvg(rows,metric),metric==='SV_PCT'?3:2)}</strong><small>${n} measured / ${rows.length} games</small></div>`;
}
function rrSplitBars(groups,metric){
  const items=groups.map(([label,rows])=>({label,rows,value:rrAvg(rows,metric),n:rows.filter(g=>rrValue(g,metric)!==null).length}));
  const max=Math.max(1,...items.map(x=>x.value??0));
  return `<div class="rr-mini-bars">${items.map(x=>`<div class="rr-mini-bar-wrap">${x.value===null?'':`<div class="rr-mini-bar" style="height:${Math.max(0,x.value/max*60)}px" aria-hidden="true"></div>`}<span>${esc(x.label)}</span><strong>${rrFmt(x.value,metric==='SV_PCT'?3:2)}</strong><small>${x.n} measured / ${x.rows.length} games</small></div>`).join('')}</div>`;
}
function rrAnalysis(name,isG,metric,lineValue,lookup=false){
  const r=rrState(),all=getPlayerLogs(name,isG),selected=rrScopeRows(all,r.scope);
  const {opponents,opponent,venue,matching,rows}=rrChartSample(selected,r);
  const roster=rrRoster(name,isG),identity={...(all[0]||{}),...roster},line=rrNum(lineValue);
  const counts=line===null?null:rrCounts(rows,metric,line,r.lean);
  const chart=rows.slice(0,20).slice().reverse(),max=Math.max(1,...chart.map(g=>rrValue(g,metric)||0),line||0);
  const unknown=all.filter(g=>rrType(g)===null).length;
  const opp=rrIsCurrent(roster)?roster.opp_abbr_tonight:'';
  const h2h=opp?selected.filter(g=>g.opp_abbr===opp):[];
  const select=(label,action,options,value)=>`<label>${label}<select aria-label="Chart ${label.toLowerCase()}" data-rr="${action}">${options.map(([v,l])=>`<option value="${esc(v)}" ${String(value)===String(v)?'selected':''}>${esc(l)}</option>`).join('')}</select></label>`;
  const bars=chart.map(g=>{
    const value=rrValue(g,metric),outcome=value===null?'missing':line===null?'neutral':value===line?'push':(r.lean==='OVER'?value>line:value<line)?'hit':'miss';
    return `<div class="rr-bar-column" title="${esc(g.game_date)} · ${esc(g.opp_abbr)}"><span>${rrFmt(value,metric==='SV_PCT'?3:1)}</span><div class="rr-bar-track"><div class="rr-bar ${outcome}" style="height:${value===null?0:Math.max(0,100*value/max)}%"></div>${line!==null&&line>=0?`<i style="bottom:${100*line/max}%"></i>`:''}</div><small>${esc(String(g.game_date||'').slice(5))}</small><small>${esc(g.opp_abbr||'—')}</small></div>`;
  }).join('');
  return `<div class="rr-analysis">
    <header class="analysis-hero"><div class="analysis-hero-top">${rrPlayerIdentity(name,identity,isG)}<div class="analysis-focus"><span class="rr-focus-metric">${esc(metric)} · ${esc(r.lean)}</span><strong>${line===null?'—':line}</strong><span>${rrScopeRows(all,'current').length} current / ${rrScopeRows(all,'prior').length} prior regular-season games</span></div></div><p class="rr-note">Research line, not a forecast. ${esc(rrScopeName(r.scope))}.${unknown?` ${unknown} unclassified games available only in All loaded history.`:''}</p></header>
    <div class="rr-stat-strip" aria-label="Sport averages in selected scope">${(isG?['SV','GA','SV_PCT','TOI']:['PTS','G','A','SOG','HITS','BLK','TOI']).map(m=>rrAverageCard(m,selected,m)).join('')}</div>
    <div class="rr-research-grid">
      <section class="rr-research-section rr-chart-panel"><h3>Game log · ${esc(metric)}</h3><div class="rr-chart-controls">
        ${select('Range','window',[[5,'Last 5'],[10,'Last 10'],[20,'Last 20'],['all','All in scope']],r.window)}
        ${select('Opponent','chartOpponent',[['ALL','All opponents'],...opponents.map(o=>[o,o])],opponent)}
        ${select('Venue','chartVenue',[['ALL','Home + away'],['Home','Home'],['Away','Away']],venue)}
      </div>
    <div class="rr-toolbar rr-chart-toolbar">${rrScopeSelect(r.scope,'scope')}<select aria-label="Over or under" data-rr="lean"><option ${r.lean==='OVER'?'selected':''}>OVER</option><option ${r.lean==='UNDER'?'selected':''}>UNDER</option></select>${lookup?`<select data-rr="lookupMetric" aria-label="Lookup metric">${rrMetricOptions(isG,metric)}</select><input aria-label="Lookup comparison line" data-rr="lookupLine" type="number" step="0.5" placeholder="Compare line" value="${esc(r.lookupLine??'')}"/>`:''}</div>
      <p class="rr-note">${rows.length} selected / ${matching.length} matching / ${selected.length} scoped games. Range, opponent and venue affect chart, outcomes and table only; scope applies throughout.</p>
      ${rows.length?`<div class="rr-chart">${bars}</div>${rows.length>20?'<p class="rr-note">Chart shows latest 20; outcomes and table include all selected games.</p>':''}${counts?`<div class="rr-observation"><strong>${counts.wins} clears · ${counts.losses} misses · ${counts.pushes} pushes</strong><span>${counts.n} measured / ${rows.length} selected games · ${counts.rate===null?'No decisive games':(counts.rate*100).toFixed(0)+'% excluding pushes'}</span></div>`:'<p class="rr-note">Enter a comparison line to inspect outcomes.</p>'}`:`<div class="rr-chart-empty">${rrEmpty('No games in this sample',selected.length?'No games match these filters. Try all opponents or venues.':'No classified history in this scope. Try another sample period; missing stats remain blank.')}</div>`}</section>
      <section class="rr-research-section rr-averages-panel"><h3>Averages · ${esc(metric)}</h3><div class="rr-average-grid">${[[r.scope==='all'?'Sample':'Season',selected],['L10',selected.slice(0,10)],['L5',selected.slice(0,5)],['Last',selected.slice(0,1)]].map(([label,set])=>rrAverageCard(label,set,metric)).join('')}</div><p class="rr-note">${esc(rrScopeName(r.scope))}. Observed values only; missing values excluded.</p></section>
      <section class="rr-research-section rr-splits-panel" aria-label="Head-to-head and venue splits"><div class="rr-split-row"><div class="rr-split-card"><h3>H2H vs ${esc(opp||'unavailable')}</h3>${rrSplitBars([['H2H',h2h],[r.scope==='all'?'Sample':'Season',selected]],metric)}<p class="rr-note">${opp?'Current opponent; selected scope.':'No verified current opponent; H2H unavailable.'}</p></div><div class="rr-split-card"><h3>Home / Away</h3>${rrSplitBars(['Home','Away'].map(where=>[where,selected.filter(g=>g.home_away===where)]),metric)}<p class="rr-note">Selected scope; unknown venues excluded.</p></div></div></section>
      ${rrRolePanel(name,isG,r.scope)}
      ${rrPlayerMarkets(name,isG)}
    </div>
    <section class="rr-panel"><h3>Game log · ${rows.length} games</h3>${rows.length?`<div class="rr-table-wrap"><table><thead><tr><th>Date</th><th>Team</th><th>Opponent</th><th>${esc(metric)}</th><th>TOI</th><th>Outcome</th></tr></thead><tbody>${rows.map(g=>{const v=rrValue(g,metric);return `<tr><td>${esc(g.game_date)}</td><td>${esc(g.team_abbr)}</td><td>${g.home_away==='Home'?'vs':g.home_away==='Away'?'@':'?'} ${esc(g.opp_abbr)}</td><td>${rrFmt(v,metric==='SV_PCT'?3:1)}</td><td>${rrFmt(rrToi(g.TOI))}</td><td>${v===null||line===null?'—':v===line?'Push':(r.lean==='OVER'?v>line:v<line)?'Clear':'Miss'}</td></tr>`}).join('')}</tbody></table></div>`:'<p class="rr-note">No matching game records.</p>'}</section>
  </div>`;
}
function rrPlayerMarkets(name,isG){const current=rrIsCurrent(rrRoster(name,isG));const props=getProps(name).filter(p=>rrSourceDate(p)===easternTodayISO());return `<section class="rr-panel rr-markets-panel"><h3>Player markets · latest daily snapshot</h3>${!current?rrEmpty('No verified current markets','Historical player research remains available. Old quotes are not presented as current selections.'):!props.length?rrEmpty('Markets not posted','Check after the next engine update.'):`<div class="rr-market-grid">${props.map(p=>`<div class="rr-market"><strong>${esc(p.METRIC)} · ${esc(p.DK_LINE)}</strong>${['OVER','UNDER'].map(side=>{const q=rrQuote(p,side);return `<p>${side} · ${q?esc(formatBookName(q.book))+' '+fmtOdds(q.odds):'Price unavailable'}</p>`}).join('')}</div>`).join('')}</div>`}</section>`}
function rrDashboard(){if(!st.player)return rrEmpty('Waiting for the next slate','Player research will appear after the engine publishes the slate. Lookup and Leaders still include loaded history.');return rrAnalysis(st.player,st.mode==='goalie',st.metric,st.line)}
function rrPlayers(isG){return getMemo('researchPlayers:'+isG,()=>{const map=new Map();for(const row of (isG?st.gGameLogs:st.gameLogs).slice().sort((a,b)=>String(a.game_date).localeCompare(String(b.game_date))))if(row.player_name)map.set(normalizePlayerName(row.player_name),row);for(const row of isG?st.gTonight:st.tonight)if(row.player_name)map.set(normalizePlayerName(row.player_name),{...map.get(normalizePlayerName(row.player_name)),...row});return [...map.values()].sort((a,b)=>a.player_name.localeCompare(b.player_name))})}
function rrLookup(){const r=rrState(),isG=r.lookupMode==='goalie';const players=rrPlayers(isG);const matches=players.filter(p=>(p.player_name+' '+p.team_abbr).toLowerCase().includes(r.lookup.toLowerCase())).slice(0,50);return `<section class="rr-page-heading"><div class="analysis-eyebrow">THE PLAYER LIBRARY</div><h2>Lookup</h2><p>Search every player in the loaded game logs, including teams off tonight's slate.</p></section><div class="rr-toolbar"><select data-rr="lookupMode" aria-label="Player type"><option value="skater" ${!isG?'selected':''}>Skaters</option><option value="goalie" ${isG?'selected':''}>Goalies</option></select><input id="rrLookupSearch" data-rr="lookup" aria-label="Search all players" placeholder="Name or team…" value="${esc(r.lookup)}"/></div><div class="rr-player-list">${matches.map((p,i)=>`<button data-rr="lookupPlayer" data-value="${esc(p.player_name)}" class="${r.lookupPlayer===p.player_name?'selected':''}">${esc(p.player_name)} <small>${esc(p.team_abbr||'')}</small></button>`).join('')||'<p>No matching players in the loaded history.</p>'}</div>${players.length>50?'<p class="rr-note">Showing up to 50 matches; search to narrow the list.</p>':''}${r.lookupPlayer?rrAnalysis(r.lookupPlayer,isG,r.lookupMetric|| (isG?'SV':'PTS'),r.lookupLine||'',true):rrEmpty('Choose a player','Use the search above to open their season comparisons, usage and game history.')}`}
function rrCompletedLog(g){const day=String(g.game_date||'').slice(0,10),today=easternTodayISO();if(!day||day>today)return false;if(day<today)return true;return (st.schedule||[]).some(s=>s.GAME_DATE===day&&['OFF','FINAL'].includes(s.GAME_STATE)&&(String(s.GAME_ID)===String(g.gameId||g.game_id)||(s.HOME===g.team_abbr&&s.AWAY===g.opp_abbr)||(s.AWAY===g.team_abbr&&s.HOME===g.opp_abbr)))}
function rrLeaders(){const r=rrState(),isG=r.leadersMode==='goalie';const all=(isG?st.gGameLogs:st.gameLogs).filter(rrCompletedLog);const dates=[...new Set(all.map(g=>String(g.game_date||'')).filter(Boolean))].sort().reverse();const selected=dates.includes(r.leadersDate)?r.leadersDate:dates[0]||'';const metric=r.leadersMetric;const rows=all.filter(g=>g.game_date===selected&&rrValue(g,metric)!==null).sort((a,b)=>rrValue(b,metric)-rrValue(a,metric));const unique=[...new Map(rows.map(g=>[`${g.player_id||g.player_name}|${g.gameId||g.game_date}`,g])).values()];const i=dates.indexOf(selected);const pickRows=(st.picksHistory||[]).filter(p=>String(p.GAME_DATE||p.DATE||'').slice(0,10)===selected);return `<section class="rr-page-heading"><div class="analysis-eyebrow">THE FINAL HORN</div><h2>Daily leaders & results</h2><p>Completed-game records from the loaded logs. Coverage depends on which teams the engine has collected.</p></section><div class="rr-toolbar"><select data-rr="leadersMode" aria-label="Leaders player type"><option value="skater" ${!isG?'selected':''}>Skaters</option><option value="goalie" ${isG?'selected':''}>Goalies</option></select><button data-rr="leadersDate" data-value="${dates[i+1]||''}" ${i<0||i+1>=dates.length?'disabled':''}>← Older</button><select data-rr="leadersDate" aria-label="Results date">${dates.map(d=>`<option ${d===selected?'selected':''}>${d}</option>`).join('')}</select><button data-rr="leadersDate" data-value="${dates[i-1]||''}" ${i<=0?'disabled':''}>Newer →</button><select data-rr="leadersMetric" aria-label="Leaders metric">${rrMetricOptions(isG,metric)}</select></div><section class="rr-panel">${unique.length?`<div class="rr-leaders">${unique.slice(0,50).map((g,i)=>`<button data-rr="leaderPlayer" data-value="${esc(g.player_name)}"><span>${String(i+1).padStart(2,'0')}</span><div><strong>${esc(g.player_name)}</strong><small>${esc(g.team_abbr)} ${g.home_away==='Home'?'vs':'@'} ${esc(g.opp_abbr)}</small></div><b>${rrFmt(rrValue(g,metric),metric==='SV_PCT'?3:metric==='TOI'?1:0)}</b></button>`).join('')}</div>`:rrEmpty('No recorded results','Leaders will appear after completed game logs are collected.')}</section><section class="rr-panel"><h3>Pick results · ${esc(selected||'no date')}</h3>${rrLedgerTable(pickRows)}</section>`}
function rrFreshQuote(value){
  if(!(value instanceof Date)&&!/(Z|[+-]\d{2}:\d{2})$/i.test(String(value)))return false;
  const age=Date.now()-new Date(value).getTime();
  return age>=0&&age<=7200000;
}
function rrQuote(prop,lean){
  const bestOdds=rrNum(prop[`BEST_${lean}_ODDS`]),bestBook=prop[`BEST_${lean}_BOOK`];
  if(bestBook&&bestOdds!==null&&Math.abs(bestOdds)>=100)
    return {book:String(bestBook),odds:bestOdds,capturedAt:prop[`BEST_${lean}_QUOTE_TIME`]};
  const odds=rrNum(prop[`${lean}_ODDS`]),book=prop.REFERENCE_BOOK||prop.BOOK;
  if(!book||odds===null||Math.abs(odds)<100)return null;
  return {book:String(book),odds,capturedAt:prop.QUOTE_TIME};
}
function rrNetOdds(odds){return odds>0?odds/100:100/Math.abs(odds)}
function rrLegKey(x){return [x.date,normalizePlayerName(x.player),x.metric,x.line,x.lean,x.book,x.odds,x.runId||''].join('|')}
function rrCurrentMarkets(scope='current'){
  return getMemo('researchMarkets:'+scope+':'+easternTodayISO(),()=>{
    const out=[];
    for(const prop of st.props){
      const name=prop.PLAYER_NAME,metric=String(prop.METRIC||'');
      const isG=isGoalieProp(metric),row=rrRoster(name,isG),line=rrNum(prop.DK_LINE);
      if(!name||line===null||!rrIsCurrent(row)||String(prop.LAST_UPDATED||'').slice(0,10)!==easternTodayISO())continue;
      const scoped=rrScopeRows(getPlayerLogs(name,isG),scope);
      const logs=scope==='current'?workloadLogs(name,scoped,isG):scoped;
      for(const lean of ['OVER','UNDER']){
        const price=rrQuote(prop,lean);if(!price)continue;
        const c=rrCounts(logs,metric,line,lean),start=getRowStartMs(row);
        const historicalReturn=c.n?(c.wins*rrNetOdds(price.odds)-c.losses)/c.n:null;
        out.push({player:name,metric,line,lean,...price,date:easternTodayISO(),start,team:row.team_abbr,opp:row.opp_abbr_tonight,isG,counts:c,historicalReturn,scope});
      }
    }
    return out;
  });
}
function rrOpenLeg(leg){return rrLegStatus(leg)==='Open'}
function rrLegStatus(leg){
  if(leg.date!==easternTodayISO())return 'Previous slate';
  if(!workloadAllowsSide(leg.player,leg.lean,leg.isG,leg.metric))return 'Research only: workload or role check not met';
  if(!Number.isFinite(leg.start))return 'Start unverified';
  if(leg.start<=Date.now())return 'Started / locked';
  if(leg.runId&&(st.boardUnavailable||leg.runId!==st.slateStatus?.RUN_ID))return 'Previous board';
  if(!rrFreshQuote(leg.capturedAt)||(leg.runId&&!rrFreshQuote(leg.referenceAt)))return 'Price stale or unverified';
  return 'Open';
}
// The verified snapshot is authoritative. Never reprice an engine row from the props feed.
function rrShortlistRows(){
  const slate=st.slateStatus;
  if(st.boardUnavailable||slate?.STATUS!=='READY'||!slate.RUN_ID||slate.SLATE_DATE!==easternTodayISO())return [];
  const rows=[];
  for(const p of st.picks||[]){
    const metric=p.prop_type,isG=isGoalieProp(metric),rank=rrNum(p.rank);
    const line=rrNum(p.line),odds=rrNum(p.PICK_ODDS),book=String(p.PICK_BOOK||'').trim();
    if(p.RUN_ID!==slate.RUN_ID||p.DATE!==slate.SLATE_DATE||p.RECOMMENDATION_STATUS!=='ELIGIBLE'||
       !Number.isInteger(rank)||rank<1||rank>10||!p.player||!metric||!p.team||!['OVER','UNDER'].includes(p.lean)||
       line===null||line!==rrNum(p.PICK_LINE)||!book||odds===null||Math.abs(odds)<100)continue;
    const roster=rrRoster(p.player,isG);
    const leg={rank,player:p.player,team:p.team,opp:roster.opp_abbr_tonight,metric,isG,
      line,lean:p.lean,book,odds,date:p.DATE,start:parseStartMs(p.COMMENCE_TIME),
      capturedAt:p.QUOTE_TIME,referenceAt:p.REFERENCE_QUOTE_TIME,runId:p.RUN_ID,
      rationale:p.rationale,modelGames:rrNum(p.MODEL_GAMES),workload:p.WORKLOAD_STATUS};
    if(roster.team_abbr===leg.team&&getRowStartMs(roster)===leg.start&&rrOpenLeg(leg))rows.push(leg);
  }
  return rows.sort((a,b)=>a.rank-b.rank);
}
function rrEngineEmpty(){
  return st.boardUnavailable
    ?rrEmpty('Engine board unavailable','Refresh after the next successful engine run.')
    :rrEmpty('No open engine picks','Only pregame selections with fresh prices and current workload checks appear here.');
}
function rrSignalRows(){
  const r=rrState();
  return rrCurrentMarkets(r.shortScope)
    .filter(x=>rrOpenLeg(x)&&x.counts.n>=3&&(r.shortMetric==='ALL'||x.metric===r.shortMetric))
    .sort((a,b)=>b.historicalReturn-a.historicalReturn||b.counts.n-a.counts.n);
}
function rrSelectionRow(x,index){
  const saved=rrState().tray.some(t=>rrLegKey(t)===rrLegKey(x));
  const evidence=x.runId
    ?`<span>Engine rank #${x.rank}</span><span>${x.modelGames??'Unknown'} measured games</span><span>${x.workload==='STABLE'?'Verified stable workload':'Current role unverified'}</span>`
    :`<span>${esc(rrScopeName(x.scope))}</span><span>${x.counts.wins} clears / ${x.counts.losses} misses / ${x.counts.pushes} pushes</span>
       <span>${x.counts.n} measured games · ${rrFmt(x.counts.rate===null?null:x.counts.rate*100,0)}% excluding pushes</span>
       <span>Historical return at this price: ${rrFmt(x.historicalReturn*100)}% per game</span>
       <span>Price break-even, excluding pushes: ${(impliedProb(x.odds)*100).toFixed(1)}%</span>`;
  return `<article class="rr-short-row"><div class="rr-short-main">
    <span class="rr-rank">${String(x.rank??index+1).padStart(2,'0')}</span>
    <button class="rr-link" data-rr="researchPlayer" data-value="${esc(x.player)}" data-goalie="${x.isG}"><strong>${esc(x.player)}</strong><small>${esc(x.team)} vs ${esc(x.opp)} · ${rrTime(new Date(x.start).toISOString())}</small></button>
    <div><strong>${x.lean} ${x.line}</strong><small>${esc(x.metric)}</small></div>
    <div><strong>${fmtOdds(x.odds)}</strong><small>${esc(formatBookName(x.book))}</small></div>
    <button data-rr="trayToggle" data-value="${esc(rrLegKey(x))}">${saved?'Remove':'Save'}</button></div>
    <details><summary>Evidence & sample</summary><div class="rr-evidence">${evidence}
    <span>Book updated ${esc(new Date(x.capturedAt).toLocaleTimeString('en-US',{timeZone:'America/New_York',hour:'numeric',minute:'2-digit'}))} ET</span>
    <span>${x.isG?'Goalie status: '+esc(rrRoster(x.player,true).starter_status||'unconfirmed'):'Line assignments are not inferred from points or ice time.'}</span>
    </div></details></article>`;
}
function rrShortlist(){
  const rows=rrShortlistRows();
  return `<section class="rr-page-heading"><div class="analysis-eyebrow">PUBLISHED ENGINE BOARD</div>
    <h2>Tonight’s Shortlist</h2><p>${rows.length} open engine pick${rows.length===1?'':'s'} in published order. For the wider market, see Historical Signals.</p></section>
    <div class="rr-shortlist-layout"><div>${rows.length?rows.map(rrSelectionRow).join(''):rrEngineEmpty()}</div>${rrTray()}</div>`;
}
function rrHistoricalSignals(){
  const r=rrState(),rows=rrSignalRows();
  return `<section class="rr-page-heading"><div class="analysis-eyebrow">MARKET RESEARCH</div>
    <h2>Historical Signals</h2><p>Ranked by historical return at the displayed price. These are research results, not the engine’s published picks.</p></section>
    <div class="rr-toolbar"><select data-rr="shortScope" aria-label="Historical sample"><option value="current" ${r.shortScope==='current'?'selected':''}>Current regular season</option><option value="prior" ${r.shortScope==='prior'?'selected':''}>Prior regular season</option><option value="playoffs" ${r.shortScope==='playoffs'?'selected':''}>Current playoffs</option></select><select data-rr="shortMetric" aria-label="Historical market">${['ALL','PTS','G','A','SOG','BLK','HITS','PPP','SV','GA','G_W'].map(m=>`<option ${r.shortMetric===m?'selected':''}>${m}</option>`).join('')}</select><span>${rows.length} selections · at least 3 measured games</span></div>
    <div class="rr-shortlist-layout"><div>${rows.length?rows.slice(0,60).map(rrSelectionRow).join(''):rrEmpty('No matching signals','Try another sample period or market.')}
    ${rows.length>60?'<p class="rr-note">Showing the first 60; filter by market to narrow the list.</p>':''}</div>${rrTray()}</div>`;
}
function rrVisibleTray(){
  const {tray}=rrState();
  if(st.picksView!=='shortlist')return tray;
  const keys=new Set(rrShortlistRows().map(rrLegKey));
  return tray.filter(x=>keys.has(rrLegKey(x)));
}
function rrTray(){const r=rrState(),visible=rrVisibleTray();return `<aside class="rr-panel rr-tray"><h3>Saved tray <span>${visible.length}</span></h3><p class="rr-note">${st.picksView==='shortlist'?'Saved open picks from this run. See Historical Signals for all saved selections.':'Saved prices stay attached to their book and slate date.'}</p>${visible.map(x=>`<div class="rr-tray-leg"><strong>${esc(x.player)}</strong><p>${esc(x.metric)} ${esc(x.lean)} ${esc(x.line)} · ${esc(formatBookName(x.book))} ${fmtOdds(x.odds)}</p><small>${esc(x.date)} · ${rrLegStatus(x)}</small><button data-rr="trayRemove" data-index="${r.tray.indexOf(x)}" aria-label="Remove ${esc(x.player)}">Remove</button></div>`).join('')||'<p class="rr-note">Save a selection to compare or copy it here.</p>'}<div class="rr-actions"><button data-rr="trayCopy" ${!visible.length?'disabled':''}>Copy tray</button><button data-rr="trayClear" ${!visible.length?'disabled':''}>Clear</button></div><p class="rr-note" role="status">${esc(r.notice||'')}</p></aside>`}
function rrProfit(p){const hit=String(p.HIT||'').toUpperCase(),odds=rrNum(p.PICK_ODDS);if(!p.PICK_BOOK||odds===null||Math.abs(odds)<100)return null;return hit==='YES'?rrNetOdds(odds):hit==='NO'?-1:hit==='PUSH'?0:null}
function rrPerformance(rows){const settled=rows.filter(p=>['YES','NO','PUSH'].includes(String(p.HIT||'').toUpperCase()));const prices=settled.map(rrProfit).filter(x=>x!==null);const hits=settled.filter(p=>p.HIT==='YES').length,misses=settled.filter(p=>p.HIT==='NO').length,pushes=settled.length-hits-misses;const profit=prices.reduce((a,b)=>a+b,0);return {settled:settled.length,hits,misses,pushes,dnp:rows.filter(p=>p.HIT==='DNP').length,pending:rows.filter(p=>!['YES','NO','PUSH','DNP'].includes(p.HIT)).length,priced:prices.length,unpriced:settled.length-prices.length,profit:prices.length?profit:null,roi:prices.length?profit/prices.length*100:null,hitRate:hits+misses?hits/(hits+misses)*100:null}}
function rrLedgerTable(rows){return rows.length?`<div class="rr-table-wrap"><table><thead><tr><th>Date</th><th>Player</th><th>Selection</th><th>Captured book / odds</th><th>Result</th><th>Units</th></tr></thead><tbody>${rows.slice().sort((a,b)=>String(b.DATE).localeCompare(String(a.DATE))).slice(0,150).map(p=>`<tr><td>${esc(p.DATE||p.GAME_DATE)}</td><td>${esc(p.player)}</td><td>${esc(p.prop_type)} ${esc(p.lean)} ${esc(p.line)}</td><td>${p.PICK_BOOK&&rrNum(p.PICK_ODDS)!==null?esc(formatBookName(p.PICK_BOOK))+' '+fmtOdds(p.PICK_ODDS):'Unpriced'}</td><td>${esc(p.HIT||'Pending')}</td><td>${rrFmt(rrProfit(p),2)}</td></tr>`).join('')}</tbody></table></div>${rows.length>150?'<p class="rr-note">Latest 150 rows shown; totals include every row in the period.</p>':''}`:rrEmpty('No picks for this period','Recorded picks and results appear here after the engine and grader run.')}
function rrPerformanceWindow(rows,window,today=easternTodayISO()){
  const days={last_7d:7,last_30d:30,last_90d:90}[window];
  const cutoff=days?new Date(Date.parse(today+'T00:00:00Z')-(days-1)*864e5).toISOString().slice(0,10):'';
  return rows.filter(p=>{
    const date=String(p.DATE||'');
    return /^\d{4}-\d{2}-\d{2}$/.test(date)&&Number.isFinite(Date.parse(date))&&new Date(date).toISOString().slice(0,10)===date&&date<=today&&(!cutoff||date>=cutoff);
  });
}
function renderComparisonReport(rows,window,sport,surface){
  const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const valid=Array.isArray(rows)?rows.filter(r=>r.POLICY==='first-pregame-selection-v1'&&r.SPORT===sport&&r.SURFACE===surface):[];
  const matching=valid.filter(r=>r.TIME_WINDOW===window);
  const totals=matching.filter(r=>r.EVIDENCE==='ALL');
  const label=surface==='PUBLIC_BOARD'?'Public-board selections':'Research-feed selections';
  const intro='<section class="card" style="margin:16px;padding:20px;overflow-wrap:anywhere"><h2>Pick performance</h2><p>'+label+' · Standardized first-selection reporting</p><p>One pregame selection per game, player, market and side. Refreshes and model changes do not add picks. Original captured price; one unit per priced settled selection. Results are not proof of a profitable edge or placed wagers.</p><p>Windows use Eastern game dates, including today. All time covers retained history, not a shared season across sports.</p>';
  if(totals.length!==1)return intro+'<p role="status">'+(totals.length>1?'Comparison report is inconsistent; refresh after the grader completes.':valid.length?'No comparison results for this window.':'Standardized results unavailable. Refresh after the updated grader publishes Comparison_Performance.')+'</p></section>';
  const row=totals[0];
  const number=(r,key)=>r[key]===null||r[key]===undefined||String(r[key]).trim()===''?null:Number.isFinite(Number(r[key]))?Number(r[key]):null;
  const count=key=>number(row,key);
  const keys=['N_SELECTED','N_HITS','N_MISSES','N_PUSHES','N_DNP','N_PENDING','N_PRICED'];
  if(keys.some(k=>count(k)===null||count(k)<0||!Number.isInteger(count(k)))||count('N_SELECTED')!==['N_HITS','N_MISSES','N_PUSHES','N_DNP','N_PENDING'].reduce((n,k)=>n+count(k),0)||count('N_PRICED')>count('N_HITS')+count('N_MISSES')+count('N_PUSHES'))return intro+'<p role="status">Comparison report is inconsistent; totals are not displayed.</p></section>';
  const format=(value,suffix='',scale=1)=>value===null?'Not available':(value*scale).toFixed(1)+suffix;
  const decisive=count('N_HITS')+count('N_MISSES');
  const settled=decisive+count('N_PUSHES');
  const metrics=[['Hit rate',decisive?format(number(row,'HIT_RATE'),'%',100):'Not available'],['Recorded-price return',count('N_PRICED')?format(number(row,'ROI_PCT'),'%'):'Not available'],['Net units',count('N_PRICED')?format(number(row,'NET_UNITS')):'Not available'],['Unique selections',count('N_SELECTED')],['Priced / settled',count('N_PRICED')+' / '+settled],['Pending / DNP',count('N_PENDING')+' / '+count('N_DNP')]];
  const evidence=matching.filter(r=>r.EVIDENCE!=='ALL');
  const labels={DIRECT:'Verified publication receipt',RECONSTRUCTED:'Reconstructed pregame feed',RECORDED_PUBLICATION:'Recorded board publication'};
  return intro+'<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,180px),1fr));gap:20px;margin:24px 0">'+metrics.map(([name,value])=>'<div><div>'+name+'</div><strong style="font-size:1.6rem">'+escape(value)+'</strong></div>').join('')+'</div><p>'+count('N_HITS')+' wins · '+count('N_MISSES')+' losses · '+count('N_PUSHES')+' pushes. '+(settled-count('N_PRICED'))+' settled selections lack a valid captured price. Pushes return the stake; DNPs do not count toward hit rate or return.</p><h3>Publication evidence</h3>'+evidence.map(r=>'<p><strong>'+escape(labels[r.EVIDENCE]||r.EVIDENCE)+':</strong> '+escape(r.N_SELECTED)+' selections · '+format(number(r,'HIT_RATE'),'%',100)+' hit rate · '+format(number(r,'ROI_PCT'),'%')+' return</p>').join('')+'<p>Evidence groups partition the total; do not add them to it. Feed publication is not proof of shortlist placement or viewing. Same-game selections can be correlated.</p></section>';
}
function rrPerformanceView(){const w=st.statsTimeWindow||'last_30d';return renderTimeWindowSelector(w)+renderComparisonReport(st.comparisonPerformance||[],w,'NHL','RESEARCH_FEED');}
function rrPerformanceViewLegacy(){const window=st.statsTimeWindow||'last_30d';const days={last_7d:7,last_30d:30,last_90d:90}[window];const cutoff=days?new Date(Date.parse(easternTodayISO()+'T00:00:00Z')-(days-1)*864e5).toISOString().slice(0,10):'';const rows=rrPerformanceWindow(st.picksHistory||[],window);const m=rrPerformance(rows);const groups=key=>[...new Set(rows.map(p=>p[key]).filter(Boolean))].map(value=>({value,...rrPerformance(rows.filter(p=>p[key]===value))}));return `<section class="rr-page-heading"><div class="analysis-eyebrow">MEASURED RESULTS</div><h2>Pick performance</h2><p>One unit per priced, settled pick. Pushes return the stake; DNPs are excluded. Old picks without captured odds are excluded from return calculations.</p></section>${renderTimeWindowSelector(window)}${renderPublicationEvidence(st.pickPerformance||[],window,m.hits+m.misses)}<div class="rr-kpis">${[['Actual ROI',m.roi===null?'—':rrFmt(m.roi)+'%'],['Net units',rrFmt(m.profit,2)],['Priced / settled',m.priced+' / '+m.settled],['Unpriced',m.unpriced],['Hit rate',m.hitRate===null?'—':rrFmt(m.hitRate)+'%'],['Pending / DNP',m.pending+' / '+m.dnp]].map(([k,v])=>`<div><span>${k}</span><strong>${v}</strong></div>`).join('')}</div><p class="rr-note">${m.hits} wins · ${m.misses} losses · ${m.pushes} pushes. Hit rate excludes pushes. Each recorded pick is counted; results are not a deduplicated portfolio.</p><div class="rr-analysis-grid">${[['Market','prop_type'],['Direction','lean'],['Captured book','PICK_BOOK'],['Confidence label','confidence']].map(([title,key])=>`<section class="rr-panel"><h3>${title}</h3><div class="rr-table-wrap"><table><thead><tr><th>Group</th><th>W–L–P</th><th>Priced</th><th>Actual ROI</th></tr></thead><tbody>${groups(key).map(g=>`<tr><td>${esc(g.value)}</td><td>${g.hits}–${g.misses}–${g.pushes}</td><td>${g.priced}</td><td>${g.roi===null?'—':rrFmt(g.roi)+'%'}</td></tr>`).join('')}</tbody></table></div></section>`).join('')}</div><section class="rr-panel"><h3>Pick ledger</h3>${rrLedgerTable(rows)}</section>`}
function rrBuilderGames(){const current=(st.schedule||[]).filter(g=>g.GAME_DATE===easternTodayISO());if(current.length)return current.map(g=>({id:[g.AWAY,g.HOME].sort().join('|'),label:g.AWAY+' @ '+g.HOME,start:parseStartMs(g.COMMENCE_TIME),teams:[g.AWAY,g.HOME]}));const map=new Map();for(const row of [...st.tonight,...st.gTonight]){if(!rrIsCurrent(row)||!row.team_abbr||!row.opp_abbr_tonight)continue;const teams=[row.team_abbr,row.opp_abbr_tonight].sort();const id=teams.join('|');map.set(id,{id,label:teams.join(' vs '),teams,start:getRowStartMs(row)})}return [...map.values()]}
function rrBuilderCandidates(){const r=rrState();const game=rrBuilderGames().find(g=>g.id===r.builderGame);return game?rrCurrentMarkets('current').filter(x=>game.teams.includes(x.team)&&rrOpenLeg(x)):[]}
function rrRelated(legs){const warnings=[];const groups=new Map();for(const leg of legs){const key=normalizePlayerName(leg.player);if(!groups.has(key))groups.set(key,[]);groups.get(key).push(leg)}for(const list of groups.values())if(list.length>1)warnings.push(`${list[0].player} appears more than once; related scoring markets can overlap.`);if(new Set(legs.map(x=>x.book)).size>1)warnings.push('Selections use different books. There is no single quoted entry price.');if(legs.length>1)warnings.push('Same-game outcomes can be correlated. Multiplying individual prices does not produce a valid sportsbook quote.');return warnings}
function rrBuilder(){const r=rrState();const games=rrBuilderGames().sort((a,b)=>(a.start||Infinity)-(b.start||Infinity));const candidates=rrBuilderCandidates();const legs=r.builderLegs;return `<section class="rr-page-heading"><div class="analysis-eyebrow">BUILD & REVIEW</div><h2>Game Builder</h2><p>Choose a matchup, add the exact selections you want, then save or copy the entry.</p></section><div class="rr-game-grid">${games.map(g=>`<button data-rr="builderGame" data-value="${esc(g.id)}" class="${g.id===r.builderGame?'selected':''}" ${!g.start||g.start<=Date.now()?'disabled':''}><strong>${esc(g.label)}</strong><small>${rrTime(g.start?new Date(g.start).toISOString():'')} · ${!g.start?'unverified':g.start<=Date.now()?'locked':'open'}</small></button>`).join('')||rrEmpty('No verified current matchups','The next engine run will populate the daily schedule.')}</div><div class="rr-shortlist-layout"><section class="rr-panel"><h3>Available selections</h3>${candidates.length?`<div class="rr-builder-candidates">${candidates.map((x,i)=>`<button data-rr="builderAdd" data-value="${esc(rrLegKey(x))}" ${legs.some(l=>rrLegKey(l)===rrLegKey(x))?'disabled':''}><strong>${esc(x.player)} · ${esc(x.metric)} ${x.lean} ${x.line}</strong><small>${esc(formatBookName(x.book))} ${fmtOdds(x.odds)} · ${x.counts.n} current-season measured games</small><span>+ Add</span></button>`).join('')}</div>`:rrEmpty('Select a matchup','Only dated current quotes for games that have not started are eligible.')}</section><aside class="rr-panel"><h3>Your entry · ${legs.length}/8</h3>${legs.map((x,i)=>`<div class="rr-tray-leg"><strong>${esc(x.player)}</strong><p>${esc(x.metric)} ${x.lean} ${x.line} · ${esc(formatBookName(x.book))} ${fmtOdds(x.odds)}</p><small>${rrLegStatus(x)}</small><button data-rr="builderRemove" data-index="${i}">Remove</button></div>`).join('')}<div class="rr-evidence">${rrRelated(legs).map(w=>`<p>${esc(w)}</p>`).join('')}</div><div class="rr-actions"><button data-rr="builderSave" ${legs.length&&!legs.some(l=>!rrOpenLeg(l))?'':'disabled'}>Save entry</button><button data-rr="builderCopy" ${legs.length?'':'disabled'}>Copy entry</button><button data-rr="builderClear">Clear</button></div><p class="rr-note" role="status">${esc(r.notice)}</p></aside></div><section class="rr-panel"><h3>Saved entries</h3>${r.savedEntries.map((entry,i)=>`<div class="rr-saved-entry"><div><strong>${esc(entry.label)}</strong><p>${esc(entry.date)} · ${entry.legs.length} selections · ${entry.legs.every(rrOpenLeg)?'open':'historical / locked'}</p><small>${entry.legs.map(x=>esc(x.player)+' '+esc(x.metric)+' '+esc(x.lean)+' '+esc(x.line)).join(' · ')}</small></div><button data-rr="entryCopy" data-index="${i}">Copy</button><button data-rr="entryRemove" data-index="${i}">Delete</button></div>`).join('')||'<p class="rr-note">Saved entries stay on this browser and retain their captured prices.</p>'}</section>`}
function rrCopyText(legs,title){return title+'\n'+legs.map((x,i)=>`${i+1}. ${x.player} — ${x.metric} ${x.lean} ${x.line} | ${formatBookName(x.book)} ${fmtOdds(x.odds)} | ${x.date} ${rrTime(x.start?new Date(x.start).toISOString():'')} | ${rrLegStatus(x)}`).join('\n')+'\nCaptured quotes; no combined entry price is implied.'}
async function rrCopy(legs,title){const text=rrCopyText(legs,title);try{await navigator.clipboard.writeText(text);rrState().notice='Copied.';render()}catch{rrState().notice='Clipboard unavailable. Copy the text below.';rrState().copyFallback=text;render()}}
function rrHandle(action,value,index,el){const r=rrState();r.notice='';if(['scope','lean','shortMetric','shortScope','lookup','lookupMetric','lookupLine','leadersDate','leadersMetric'].includes(action))r[action]=value;
else if(action==='window')r.window=value==='all'?'all':Number(value);
else if(action==='chartOpponent'||action==='chartVenue')r[action]=value;
else if(action==='lookupMode'){r.lookupMode=value;r.lookupPlayer='';r.lookupMetric=value==='goalie'?'SV':'PTS'}
else if(action==='lookupPlayer')r.lookupPlayer=value;
else if(action==='leadersMode'){r.leadersMode=value;r.leadersMetric=value==='goalie'?'SV':'PTS'}
else if(action==='leaderPlayer'||action==='researchPlayer'){r.lookupMode=action==='leaderPlayer'?r.leadersMode:el.dataset.goalie==='true'?'goalie':'skater';r.lookupPlayer=value;r.lookupMetric=r.lookupMode==='goalie'?'SV':'PTS';r.lookup='';st.activeTab='lookup'}
else if(action==='trayToggle'){const rows=st.picksView==='bets'?rrSignalRows():rrShortlistRows();const x=rows.find(x=>rrLegKey(x)===value);if(!x||!rrOpenLeg(x))return;const key=rrLegKey(x);if(r.tray.some(t=>rrLegKey(t)===key))r.tray=r.tray.filter(t=>rrLegKey(t)!==key);else if(r.tray.length<100)r.tray.push({...x});rrPersist()}
else if(action==='trayRemove'){r.tray.splice(index,1);rrPersist()}
else if(action==='trayClear'){const visible=new Set(rrVisibleTray());r.tray=r.tray.filter(x=>!visible.has(x));rrPersist()}
else if(action==='trayCopy'){rrCopy(rrVisibleTray(),'NHL saved tray');return}
else if(action==='builderGame'){r.builderGame=value;r.builderLegs=[]}
else if(action==='builderAdd'){const leg=rrBuilderCandidates().find(x=>rrLegKey(x)===value);if(!leg||!rrOpenLeg(leg))return;if(r.builderLegs.length>=8)r.notice='Maximum eight selections per entry.';else if(r.builderLegs.some(x=>normalizePlayerName(x.player)===normalizePlayerName(leg.player)&&x.metric===leg.metric))r.notice='This player and market are already selected. Remove that selection before choosing another side or line.';else r.builderLegs.push({...leg})}
else if(action==='builderRemove')r.builderLegs.splice(index,1);
else if(action==='builderClear')r.builderLegs=[];
else if(action==='builderSave'){if(!r.builderLegs.length||r.builderLegs.some(x=>!rrOpenLeg(x)))return;r.savedEntries.unshift({label:rrBuilderGames().find(g=>g.id===r.builderGame)?.label||'NHL entry',date:easternTodayISO(),legs:r.builderLegs.map(x=>({...x}))});r.savedEntries=r.savedEntries.slice(0,20);if(rrPersist())r.notice='Entry saved.'}
else if(action==='builderCopy'){rrCopy(r.builderLegs,'NHL entry');return}
else if(action==='entryCopy'){const e=r.savedEntries[index];if(e)rrCopy(e.legs,e.label);return}
else if(action==='entryRemove'){r.savedEntries.splice(index,1);rrPersist()}
render()}
function rrBind(){const app=document.getElementById('app');if(app.dataset?.researchBound)return;if(app.dataset)app.dataset.researchBound='true';app.addEventListener('click',e=>{const el=e.target.closest?.('button[data-rr]');if(el&&!el.disabled)rrHandle(el.dataset.rr,el.dataset.value,Number(el.dataset.index),el)});app.addEventListener('change',e=>{const el=e.target;if(el.matches?.('select[data-rr],input[data-rr]'))rrHandle(el.dataset.rr,el.value,Number(el.dataset.index),el)});app.addEventListener('input',e=>{const el=e.target;if(el.dataset?.rr==='lookup')rrHandle('lookup',el.value,0,el)})}
function rrInfo(){return `<section class="rr-page-heading"><div class="analysis-eyebrow">HOW TO READ THIS</div><h2>Research notes</h2></section><div class="rr-analysis-grid"><section class="rr-panel"><h3>Samples stay separate</h3><p>Current regular season, prior regular season and current playoffs are separate choices. All loaded history includes legacy games without game-type tags. Missing measurements are excluded, not counted as zero.</p></section><section class="rr-panel"><h3>Engine picks and history</h3><p>Shortlist and Slips use only open published engine picks. Historical Signals covers the broader market. Clear rates and historical returns describe observed games at the displayed line and price. They are not calibrated forecasts. A minimum of three games is an availability filter, not proof of reliability.</p></section><section class="rr-panel"><h3>Prices and results</h3><p>The engine captures book, price and line together when saving a pick. Returns use one unit per priced settled pick. Pushes return the stake, DNPs are excluded, and legacy picks without prices remain unpriced.</p></section><section class="rr-panel"><h3>Usage and goalie status</h3><p>Ice time and power-play points come from game logs. Line and power-play unit assignments display only if supplied. A goalie listed on a roster is not a confirmed starter.</p></section><section class="rr-panel"><h3>Saved selections</h3><p>Tray and saved entries persist only in this browser. They retain their captured prices and slate date. Started games lock automatically; archived selections are still available for review and copying.</p></section><section class="rr-panel"><h3>Coverage</h3><p>The engine collects logs for slate teams and preserves historical records. Lookup and Leaders cover those loaded players and dates, not a guaranteed complete league archive. The dashboard checks Sheets every five minutes; source timestamps show when the data was produced.</p></section></div>`}
