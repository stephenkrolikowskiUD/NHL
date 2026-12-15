"""Fixed research cohort tracking; never publishes or promotes selections."""
import argparse
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

import requests
from nhl_role_verification import actual_workload, read_rows, write_rows, instant

COHORT = Path(__file__).with_name('nhl_sog_cohort_2026-12-03.json')
MODE = 'OBSERVATION_ONLY'
SOURCE = 'https://api-web.nhle.com/v1/gamecenter/'


def fetch_box(game_id):
    response = requests.get(SOURCE+str(game_id)+'/boxscore', timeout=(5, 15))
    response.raise_for_status()
    return response.json()


def result_for(candidate, box):
    identity = dict(GAME_ID=candidate['game_id'], GAME_START=candidate['start'],
                    TEAM=candidate['team'], PLAYER_ID=candidate['player_id'])
    measured = actual_workload(identity, box)
    result = dict(ACTUAL_STATUS=measured['ACTUAL_STATUS'], FINAL_SOG='', FINAL_TOI_MIN='',
                  SHADOW_RESULT='PENDING', TOI_CHANGE_FROM_RECENT='')
    if measured['ACTUAL_STATUS'] not in ('PLAYED', 'ZERO_ICE_TIME'):
        return result
    result['FINAL_TOI_MIN'] = measured['ACTUAL_TOI_MIN']
    if measured['ACTUAL_STATUS'] == 'ZERO_ICE_TIME':
        result['SHADOW_RESULT'] = 'NOT_EVALUATED_ZERO_ICE_TIME'
        return result
    side = next(s for s in ('homeTeam','awayTeam') if box[s]['abbrev']==candidate['team'])
    people = [p for group in box['playerByGameStats'][side].values() if isinstance(group,list)
              for p in group if str(p.get('playerId'))==candidate['player_id']]
    return played_result(candidate, people[0].get('sog'), measured['ACTUAL_TOI_MIN'])


def played_result(candidate, raw, minutes):
    result = dict(ACTUAL_STATUS='PLAYED', FINAL_SOG='', FINAL_TOI_MIN=minutes,
                  SHADOW_RESULT='PENDING', TOI_CHANGE_FROM_RECENT='')
    try:
        shots, line = float(raw), float(candidate['line'])
        if not math.isfinite(shots) or shots < 0 or not shots.is_integer() or not math.isfinite(line):
            raise ValueError('Invalid stat')
    except (TypeError, ValueError):
        result['ACTUAL_STATUS'] = 'SOG_UNAVAILABLE'
        return result
    result.update(FINAL_SOG=int(shots), SHADOW_RESULT='UNDER' if shots<line else 'OVER' if shots>line else 'PUSH')
    try:
        baseline = float(candidate['recent_min'])
        if math.isfinite(baseline) and baseline > 0:
            result['TOI_CHANGE_FROM_RECENT'] = round(minutes-baseline,3)
    except (KeyError, ValueError, TypeError):
        pass
    return result


def previous_final(p, old, now):
    """Reuse only verified measurements. Recompute the outcome from frozen inputs."""
    if (old.get('MODE') != MODE or old.get('ACTUAL_STATUS') != 'PLAYED'
            or str(old.get('GAME_ID')) != p['game_id'] or str(old.get('PLAYER_ID')) != p['player_id']
            or old.get('TEAM') != p['team'] or instant(old.get('GAME_START')) != instant(p['start'])):
        return None
    checked = instant(old.get('ACTUAL_CHECKED_AT') or old.get('CHECKED_AT'))
    if not checked or not instant(p['start']) <= checked <= now:
        return None
    try:
        minutes = float(old['FINAL_TOI_MIN'])
    except (KeyError, ValueError, TypeError):
        return None
    if not math.isfinite(minutes) or minutes <= 0:
        return None
    measured = played_result(p, old.get('FINAL_SOG'), minutes)
    return measured if measured['ACTUAL_STATUS'] == 'PLAYED' else None


def track(cohort, now, fetch=fetch_box, previous_results=(), refresh_cache=False):
    candidates = cohort['candidates']
    if cohort.get('mode') != MODE or len(candidates)!=88:
        raise ValueError('Unexpected research cohort')
    keys = {(p['game_id'],p['player_id'],p['line'],p['book']) for p in candidates}
    if len(keys)!=88:
        raise ValueError('Duplicate cohort member')
    cache, rows = {}, []
    prior = {(str(r['GAME_ID']), str(r['PLAYER_ID'])): r for r in previous_results
             if r.get('COHORT') == cohort['cohort']}
    for p in candidates:
        quote, start = instant(p['quote_at']), instant(p['start'])
        if not quote or not start or quote>=start or not p['player_id']:
            raise ValueError('Invalid frozen identity or quote timing')
        gid = p['game_id']
        old = prior.get((gid, p['player_id']), {})
        saved = previous_final(p, old, now)
        if gid not in cache and start<=now and (not saved or refresh_cache):
            try:
                cache[gid] = fetch(gid)
            except (requests.RequestException, ValueError):
                cache[gid] = None
        measured = result_for(p,cache.get(gid)) if start<=now else dict(
            ACTUAL_STATUS='NOT_STARTED', FINAL_SOG='', FINAL_TOI_MIN='',
            SHADOW_RESULT='PENDING', TOI_CHANGE_FROM_RECENT='')
        reused = saved is not None and measured['ACTUAL_STATUS'] in {
            'UNAVAILABLE', 'SOG_UNAVAILABLE', 'MINUTES_UNAVAILABLE', 'INCOMPLETE_BOXSCORE', 'NOT_FINAL'}
        if reused:
            measured = saved
        rows.append(dict(MODE=MODE, COHORT=cohort['cohort'], CHECKED_AT=now.isoformat(),
            ACTUAL_REUSED=reused, ACTUAL_CHECKED_AT=(old.get('ACTUAL_CHECKED_AT') or old['CHECKED_AT']) if reused else now.isoformat(),
            PLAYER=p['player'], PLAYER_ID=p['player_id'], GAME_ID=gid, TEAM=p['team'],
            DATE=p['date'], GAME_START=p['start'], CAPTURED_LINE=p['line'],
            CAPTURED_ODDS=p['odds'], CAPTURED_BOOK=p['book'], QUOTE_AT=p['quote_at'],
            WORKLOAD_STATUS=p['workload'], RECENT_TOI_MIN=p['recent_min'], EARLIER_TOI_MIN=p['earlier_min'],
            PROJECTED_ROLE=p['role'], ROLE_CAPTURED_AT=p['role_at'], ROLE_SOURCE=p['role_source'],
            ROLE_CONTENT_HASH=p['role_hash'], PP_UNIT=p['pp_unit'],
            ROLE_TIMING='AFTER_QUOTE' if instant(p['role_at']) and instant(p['role_at'])>quote else 'AT_OR_BEFORE_QUOTE' if p['role_at'] else 'MISSING',
            ACTUAL_SOURCE=SOURCE+gid+'/boxscore', **measured, RECOMMENDATION_ALLOWED=False))
    summary = dict(MODE=MODE, COHORT=cohort['cohort'], CHECKED_AT=now.isoformat(), CANDIDATES=88,
        UNDER=sum(r['SHADOW_RESULT']=='UNDER' for r in rows), OVER=sum(r['SHADOW_RESULT']=='OVER' for r in rows),
        PUSH=sum(r['SHADOW_RESULT']=='PUSH' for r in rows),
        PENDING_OR_UNRESOLVED=sum(r['SHADOW_RESULT']=='PENDING' for r in rows),
        ZERO_ICE_TIME=sum(r['ACTUAL_STATUS']=='ZERO_ICE_TIME' for r in rows),
        RECOMMENDATION_ALLOWED=False, NOTE='Fixed research cohort, not published picks. Projected roles are unverified; no performance-based promotion.')
    return rows, summary


def correction_plan(values, box):
    """Only the two reviewed Eichel rows; actual stat changes, grades never do."""
    p=dict(game_id='2026020311',start='2026-11-14T03:00:00Z',team='VGK',player_id='8478403',line='2.5',recent_min='')
    actual=result_for(p,box)
    if actual['ACTUAL_STATUS']!='PLAYED' or actual['FINAL_SOG']!=6:
        raise ValueError('Official final evidence no longer matches reviewed correction')
    headers=values[0]
    if len(headers)!=len(set(headers)):
        raise ValueError('Duplicate ledger headers')
    matches=[]
    for index, values_row in enumerate(values[1:],2):
        row=dict(zip(headers,values_row))
        if row.get('player')=='Jack Eichel' and row.get('GAME_DATE')=='2026-11-13' and row.get('prop_type')=='SOG':
            expected={'OVER':('YES','HIT'),'UNDER':('NO','MISS')}.get(row.get('lean'))
            if (not expected or row.get('team')!='VGK' or float(row.get('line','nan'))!=2.5
                or instant(row.get('COMMENCE_TIME'))!=instant(p['start'])
                or (row.get('HIT'),row.get('RESULT'))!=expected
                or float(row.get('ACTUAL_STAT','nan')) not in (5,6)):
                raise ValueError('Reviewed ledger row changed; manual review required')
            matches.append((index,row))
    if len(matches)!=2 or {r['lean'] for _,r in matches}!={'OVER','UNDER'}:
        raise ValueError('Expected exactly the two reviewed rows')
    from nhl_role_verification import column_name
    column=column_name(headers.index('ACTUAL_STAT')+1)
    return [dict(range=column+str(index),values=[[6]]) for index,row in matches if float(row['ACTUAL_STAT'])==5], matches


def correct_eichel(book, fetch=fetch_box):
    sheet=book.worksheet('Daily_Picks')
    before=sheet.get_all_values()
    edits,matches=correction_plan(before,fetch('2026020311'))
    if not edits:
        print('Eichel shot count already corrected; grades unchanged')
        return
    # Durable before-image is written before touching the ledger.
    audit=[dict(CORRECTION='eichel-sog-2026-11-13', SOURCE=SOURCE+'2026020311/boxscore',
                CHECKED_AT=datetime.now(timezone.utc).isoformat(), SOURCE_ROW=index,
                BEFORE_JSON=json.dumps(row,sort_keys=True), TARGET_ACTUAL_STAT=6,
                POLICY='ACTUAL_STAT_ONLY; preserve HIT and RESULT') for index,row in matches]
    write_rows(book,'SOG_Correction_Audit',audit,list(audit[0]))
    if sheet.get_all_values()!=before:
        raise RuntimeError('Ledger changed during review; no correction written')
    sheet.batch_update(edits,value_input_option='RAW')
    after=sheet.get_all_values()
    column=before[0].index('ACTUAL_STAT')
    expected=[list(r) for r in before]
    for index,row in matches:
        expected[index-1][column]=after[index-1][column]
        if float(after[index-1][column])!=6:
            raise RuntimeError('Correction readback failed')
    if after[:len(expected)]!=expected:
        raise RuntimeError('Unexpected ledger difference after correction; inspect audit')
    print('Corrected Eichel ACTUAL_STAT to 6; HIT and RESULT preserved on both rows')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--correct-eichel',action='store_true')
    args=parser.parse_args()
    import gspread
    from google.oauth2.service_account import Credentials
    creds=Credentials.from_service_account_info(json.loads(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON']),
        scopes=['https://www.googleapis.com/auth/spreadsheets'])
    book=gspread.authorize(creds).open_by_key('1OpER7aRmMFWyxMONdg_LqiyQ47cA3dWRSR8UEQH8FIM')
    if args.correct_eichel:
        correct_eichel(book)
        return
    rows,summary=track(json.loads(COHORT.read_text()),datetime.now(timezone.utc),
                       previous_results=read_rows(book,'SOG_Lower_Tracking'),
                       refresh_cache=os.getenv('NHL_SOG_REFRESH_FINALS')=='1')
    write_rows(book,'SOG_Lower_Tracking',rows,list(rows[0]))
    write_rows(book,'SOG_Lower_Summary',[summary],list(summary))
    print(json.dumps(summary))


if __name__=='__main__':
    main()
