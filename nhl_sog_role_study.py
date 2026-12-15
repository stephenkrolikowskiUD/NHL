"""Prospective SOG-under workload study; no production selection outputs."""
import json
import math
import os
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import requests
from nhl_role_verification import read_rows, write_rows, eligibility, instant, EASTERN
from nhl_sog_tracking import fetch_box, result_for, previous_final
from role_history import norm

POLICY = 'sog-role-study-v1-cutoff30'
MODE = 'OBSERVATION_ONLY'
HISTORY = 'SOG_Study_Captures'
DETAIL = 'SOG_Study_Results'
SUMMARY = 'SOG_Study_Summary'
STATUS = 'SOG_Study_Status'


def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


def increase(new, old):
    new, old = number(new), number(old)
    return None if new is None or old is None or old <= 0 else new-old >= max(2, .15*old)


def role_signal(current, previous):
    valid = lambda r: bool(re.fullmatch(r'F[1-4]|D[1-3]', str(r)))
    if not valid(current) or not valid(previous) or current[0] != previous[0]:
        return 'UNKNOWN'
    return 'PROMOTION' if int(current[1]) < int(previous[1]) else 'NO_PROMOTION'


def capture(book, candidates, schedule, roster, now, run_id):
    existing = read_rows(book, HISTORY)
    roles = read_rows(book, 'Free_Role_History')
    rows, skipped = [], defaultdict(int)
    for p in candidates:
        if p.get('prop_type') != 'SOG' or p.get('lean') != 'UNDER':
            continue
        games = [g for g in schedule if p.get('team') in (g.get('HOME'), g.get('AWAY'))
                 and str(g.get('GAME_DATE')) == now.astimezone(EASTERN).date().isoformat()]
        if len(games) != 1:
            skipped['MATCHUP_UNKNOWN'] += 1
            continue
        game = games[0]
        start, quote = instant(game.get('COMMENCE_TIME')), instant(p.get('PRICE_CAPTURED_AT'))
        odds, line = number(p.get('PICK_ODDS')), number(p.get('line'))
        if not start or now > start-timedelta(minutes=30):
            skipped['PAST_CAPTURE_CUTOFF'] += 1
            continue
        if (not quote or not timedelta(0) <= now-quote <= timedelta(hours=2)
                or odds is None or abs(odds)<100 or line is None or line<0 or not p.get('PICK_BOOK')):
            skipped['QUOTE_INVALID'] += 1
            continue
        people = [r for r in roster if r.get('team_abbr') == p.get('team')
                  and norm(r.get('player_name')) == norm(p.get('player'))]
        ids = {str(r.get('id') or r.get('player_id') or '') for r in people}
        pid = next(iter(ids)) if len(ids)==1 else ''
        identity = pid or 'unresolved:'+norm(p.get('player'))
        key = str(game['GAME_ID'])+'|'+p['team']+'|'+identity
        sourced = [r for r in roles if pid and str(r.get('PLAYER_ID'))==pid and r.get('TEAM')==p['team']
                   and eligibility(r)=='PREGAME' and instant(r['OBSERVED_AT'])<=now]
        current = [r for r in sourced if str(r['GAME_ID'])==str(game['GAME_ID'])
                   and instant(r['GAME_START'])==start
                   and now-instant(r['OBSERVED_AT'])<=timedelta(hours=6)]
        previous = [r for r in sourced if str(r['DATE'])<str(game['GAME_DATE'])
                    and start-timedelta(days=14)<instant(r['GAME_START'])<start]
        # Conflicting role rows within a single capture are not tie-broken.
        def latest(items):
            if not items:
                return {}
            last = max(items, key=lambda r: instant(r['OBSERVED_AT']))
            peers = [r for r in items if str(r['GAME_ID'])==str(last['GAME_ID'])
                     and r.get('RUN_ID')==last.get('RUN_ID')]
            return last if len(peers)==1 else {}
        current, previous = latest(current), latest(previous)
        signal = role_signal(current.get('OBSERVED_ROLE'), previous.get('OBSERVED_ROLE'))
        frozen = dict(player=p['player'], player_id=pid, team=p['team'], date=game['GAME_DATE'],
            game_id=str(game['GAME_ID']), start=start.isoformat(), line=line, odds=odds, book=p['PICK_BOOK'],
            quote_at=quote.isoformat(), recent_min=p.get('WORKLOAD_RECENT_MIN',''),
            earlier_min=p.get('WORKLOAD_EARLIER_MIN',''), workload=p.get('WORKLOAD_STATUS','UNKNOWN'),
            role=current.get('OBSERVED_ROLE',''), previous_role=previous.get('OBSERVED_ROLE',''),
            role_observation_id=current.get('OBSERVATION_ID',''), previous_role_observation_id=previous.get('OBSERVATION_ID',''),
            role_at=current.get('OBSERVED_AT',''), role_source=current.get('SOURCE',''),
            role_hash=current.get('CONTENT_HASH',''), pp_unit=current.get('PP_UNIT',''),
            role_signal=signal, minutes_signal=increase(p.get('WORKLOAD_RECENT_MIN'),p.get('WORKLOAD_EARLIER_MIN')))
        rows.append(dict(MODE=MODE, POLICY=POLICY, SAMPLE_KEY=key, RUN_ID=run_id, DATE=game['GAME_DATE'],
                         CAPTURED_AT=now.isoformat(), INPUTS_JSON=json.dumps(frozen,sort_keys=True),
                         RECOMMENDATION_ALLOWED=False))
    # Multiple offers in a run use a deterministic book/line tie-break, not results.
    unique = {}
    cutoff = (now.astimezone(EASTERN).date()-timedelta(days=90)).isoformat()
    for r in existing:
        if str(r.get('DATE',''))>=cutoff:
            unique[(r['RUN_ID'],r['SAMPLE_KEY'])]=r
    for r in sorted(rows,key=lambda r:r['INPUTS_JSON']):
        unique.setdefault((r['RUN_ID'],r['SAMPLE_KEY']),r)
    columns=['MODE','POLICY','SAMPLE_KEY','RUN_ID','DATE','CAPTURED_AT','INPUTS_JSON','RECOMMENDATION_ALLOWED']
    write_rows(book,HISTORY,list(unique.values()),columns)
    status=dict(MODE=MODE,POLICY=POLICY,CAPTURED_AT=now.isoformat(),RUN_ID=run_id,
                NEW_CANDIDATE_ROWS=len(rows),SKIPPED=json.dumps(skipped),RECOMMENDATION_ALLOWED=False)
    write_rows(book,'SOG_Study_Capture_Status',[status],list(status))
    return list(unique.values())


def report(captures, now, fetch=fetch_box, previous_results=(), refresh_cache=False):
    selected = {}
    for r in captures:
        if r.get('POLICY')!=POLICY or r.get('MODE')!=MODE:
            continue
        p=json.loads(r['INPUTS_JSON']);stamp=instant(r['CAPTURED_AT']);start=instant(p['start'])
        if not stamp or not start or stamp>now or stamp>start-timedelta(minutes=30):
            continue
        old=selected.get(r['SAMPLE_KEY'])
        if not old or stamp>instant(old[0]['CAPTURED_AT']):
            selected[r['SAMPLE_KEY']]=(r,p)
    rows,cache=[],{}
    prior={r['SAMPLE_KEY']:r for r in previous_results}
    deadline=time.monotonic()+120
    for capture_row,p in sorted(selected.values(),key=lambda pair:pair[1]['date'],reverse=True):
        gid=p['game_id'];start=instant(p['start'])
        reused=False
        actual_checked=now.isoformat()
        measured=dict(ACTUAL_STATUS='NOT_STARTED',FINAL_SOG='',FINAL_TOI_MIN='',SHADOW_RESULT='PENDING',TOI_CHANGE_FROM_RECENT='')
        if start<=now and p['player_id']:
            old=prior.get(capture_row['SAMPLE_KEY'],{})
            same = old.get('POLICY') == POLICY and old.get('CAPTURED_AT') == capture_row['CAPTURED_AT']
            # Older results identify the frozen capture but predate these two columns.
            if same and 'TEAM' not in old and 'GAME_START' not in old:
                old = dict(old, TEAM=p['team'], GAME_START=p['start'])
            saved = previous_final(p, old, now) if same else None
            if gid not in cache and (not saved or refresh_cache):
                try:
                    cache[gid]=fetch(gid) if len(cache)<64 and time.monotonic()<deadline else None
                except (requests.RequestException,ValueError):
                    cache[gid]=None
            measured=result_for(p,cache.get(gid))
            if saved and measured['ACTUAL_STATUS'] in {
                    'UNAVAILABLE', 'SOG_UNAVAILABLE', 'MINUTES_UNAVAILABLE', 'INCOMPLETE_BOXSCORE', 'NOT_FINAL'}:
                measured=saved
                reused=True
                actual_checked=old.get('ACTUAL_CHECKED_AT') or old['CHECKED_AT']
        elif not p['player_id']:
            measured['ACTUAL_STATUS']='IDENTITY_UNKNOWN'
        actual=increase(measured['FINAL_TOI_MIN'],p['recent_min']) if measured['ACTUAL_STATUS']=='PLAYED' else None
        profit=''
        if measured['SHADOW_RESULT'] in ('UNDER','OVER','PUSH'):
            profit=(p['odds']/100 if p['odds']>0 else 100/abs(p['odds'])) if measured['SHADOW_RESULT']=='UNDER' else -1 if measured['SHADOW_RESULT']=='OVER' else 0
        rows.append(dict(MODE=MODE,POLICY=POLICY,CHECKED_AT=now.isoformat(),SAMPLE_KEY=capture_row['SAMPLE_KEY'],
            DATE=p['date'],PLAYER=p['player'],PLAYER_ID=p['player_id'],GAME_ID=gid,CAPTURED_AT=capture_row['CAPTURED_AT'],
            TEAM=p['team'],GAME_START=p['start'],
            CAPTURED_LINE=p['line'],CAPTURED_ODDS=p['odds'],BOOK=p['book'],QUOTE_AT=p['quote_at'],
            PROJECTED_ROLE=p['role'],PREVIOUS_PROJECTED_ROLE=p['previous_role'],ROLE_SIGNAL=p['role_signal'],
            ROLE_OBSERVATION_ID=p['role_observation_id'],PREVIOUS_ROLE_OBSERVATION_ID=p['previous_role_observation_id'],
            MINUTES_SIGNAL='UNKNOWN' if p['minutes_signal'] is None else 'INCREASE' if p['minutes_signal'] else 'NO_INCREASE',
            RECENT_TOI_MIN=p['recent_min'],ACTUAL_INCREASE='UNKNOWN' if actual is None else 'YES' if actual else 'NO',
            ROLE_TIMING='AFTER_QUOTE' if instant(p['role_at']) and instant(p['role_at'])>instant(p['quote_at']) else 'AT_OR_BEFORE_QUOTE' if p['role_at'] else 'MISSING',
            **measured,ACTUAL_REUSED=reused,ACTUAL_CHECKED_AT=actual_checked,
            NET_UNITS=profit,RECOMMENDATION_ALLOWED=False))
    summaries=[]
    # Compare both signals on the SAME complete-case sample, including all negatives.
    complete=[r for r in rows if r['ACTUAL_INCREASE']!='UNKNOWN' and r['ROLE_SIGNAL']!='UNKNOWN' and r['MINUTES_SIGNAL']!='UNKNOWN']
    for signal,positive in [('ROLE_SIGNAL','PROMOTION'),('MINUTES_SIGNAL','INCREASE')]:
        tp=sum(r[signal]==positive and r['ACTUAL_INCREASE']=='YES' for r in complete)
        fp=sum(r[signal]==positive and r['ACTUAL_INCREASE']=='NO' for r in complete)
        fn=sum(r[signal]!=positive and r['ACTUAL_INCREASE']=='YES' for r in complete)
        tn=len(complete)-tp-fp-fn
        priced=[r for r in rows if number(r['NET_UNITS']) is not None]
        net=sum(float(r['NET_UNITS']) for r in priced)
        positives=[r for r in complete if r[signal]==positive and number(r['NET_UNITS']) is not None]
        negatives=[r for r in complete if r[signal]!=positive and number(r['NET_UNITS']) is not None]
        summaries.append(dict(MODE=MODE,POLICY=POLICY,CHECKED_AT=now.isoformat(),SIGNAL=signal,
            TRACKED=len(rows),EVALUATED=len(complete),EXCLUDED_OR_PENDING=len(rows)-len(complete),
            SLATES=len({r['DATE'] for r in complete}),GAMES=len({r['GAME_ID'] for r in complete}),
            TRUE_POSITIVE=tp,FALSE_POSITIVE=fp,FALSE_NEGATIVE=fn,TRUE_NEGATIVE=tn,
            PRECISION=tp/(tp+fp) if tp+fp else '',RECALL=tp/(tp+fn) if tp+fn else '',
            BASE_INCREASE_RATE=(tp+fn)/len(complete) if complete else '',
            ALL_PRICED_SETTLED=len(priced),ALL_NET_UNITS=net,
            ALL_ROI_PCT=100*net/len(priced) if priced else '',
            SIGNAL_POSITIVE_PRICED=len(positives),SIGNAL_POSITIVE_NET_UNITS=sum(float(r['NET_UNITS']) for r in positives),
            SIGNAL_NEGATIVE_PRICED=len(negatives),SIGNAL_NEGATIVE_NET_UNITS=sum(float(r['NET_UNITS']) for r in negatives),
            RECOMMENDATION_ALLOWED=False))
    return rows,summaries


def main():
    import gspread
    from google.oauth2.service_account import Credentials
    creds=Credentials.from_service_account_info(json.loads(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON']),
        scopes=['https://www.googleapis.com/auth/spreadsheets'])
    book=gspread.authorize(creds).open_by_key('1OpER7aRmMFWyxMONdg_LqiyQ47cA3dWRSR8UEQH8FIM')
    now=datetime.now(timezone.utc)
    status=dict(MODE=MODE,CHECKED_AT=now.isoformat(),STATUS='BUILDING',RECOMMENDATION_ALLOWED=False)
    write_rows(book,STATUS,[status],list(status))
    try:
        rows,summary=report(read_rows(book,HISTORY),now,previous_results=read_rows(book,DETAIL),
                            refresh_cache=os.getenv('NHL_SOG_REFRESH_FINALS')=='1')
        # Preserve a stable empty-table schema before the first engine capture.
        write_rows(book,DETAIL,rows,list(rows[0]) if rows else ['MODE','POLICY','SAMPLE_KEY','RECOMMENDATION_ALLOWED'])
        write_rows(book,SUMMARY,summary,list(summary[0]))
        status['STATUS']='READY' if rows else 'WAITING_FOR_CAPTURES'
        write_rows(book,STATUS,[status],list(status))
    except Exception:
        status['STATUS']='FAILED'
        write_rows(book,STATUS,[status],list(status))
        raise


if __name__=='__main__':
    main()
