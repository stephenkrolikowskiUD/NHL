"""Observation-only role evidence retention and daily workload verification.

Only Free_Role_* tabs are written. No recommendation, grade or role-history
inputs are changed. Actual minutes do not verify projected line combinations.
"""
import hashlib
import json
import os
import re
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from role_history import instant

MODE = 'OBSERVATION_ONLY'
HISTORY = 'Free_Role_History'
COVERAGE = 'Free_Role_Coverage_History'
DETAIL = 'Free_Role_Verification'
DAILY = 'Free_Role_Verification_Daily'
STATUS = 'Free_Role_Verification_Status'
ALLOWED = {HISTORY, COVERAGE, DETAIL, DAILY, STATUS, 'Free_Role_Capture_Status', 'Free_Role_Flag_Review',
           'SOG_Ice_Captures', 'SOG_Ice_Results', 'SOG_Ice_Summary', 'SOG_Ice_Status', 'SOG_Ice_Capture_Status',
           'SOG_Ice_V2_Captures', 'SOG_Ice_V2_Results', 'SOG_Ice_V2_Summary', 'SOG_Ice_V2_Status', 'SOG_Ice_V2_Capture_Status',
           'SOG_Ice_V2_Final_Boxes',
           'SOG_Lower_Tracking', 'SOG_Lower_Summary', 'SOG_Correction_Audit',
           'SOG_Study_Captures', 'SOG_Study_Results', 'SOG_Study_Summary',
           'SOG_Study_Status', 'SOG_Study_Capture_Status'}
EASTERN = ZoneInfo('America/New_York')


def read_rows(book, tab):
    try:
        return book.worksheet(tab).get_all_records()
    except Exception as exc:
        if exc.__class__.__name__ == 'WorksheetNotFound':
            return []
        raise  # Never replace retained evidence after a failed read.


def column_name(number):
    out = ''
    while number:
        number, digit = divmod(number-1, 26)
        out = chr(65+digit)+out
    return out


def write_rows(book, tab, rows, columns):
    if tab not in ALLOWED:
        raise ValueError('Not a verification tab')
    try:
        sheet = book.worksheet(tab)
    except Exception as exc:
        if exc.__class__.__name__ != 'WorksheetNotFound':
            raise
        sheet = book.add_worksheet(title=tab, rows=max(100, len(rows)+1), cols=len(columns))
    old_count = sheet.row_count
    sheet.resize(rows=max(old_count, len(rows)+1), cols=max(sheet.col_count, len(columns)))
    sheet.update(range_name='A1', values=[columns]+[[r.get(c, '') for c in columns] for r in rows],
                 value_input_option='RAW')
    if old_count > len(rows)+1:
        sheet.batch_clear([f'A{len(rows)+2}:{column_name(len(columns))}{old_count}'])


def retain(existing, incoming, now):
    """Keep immutable per-run observations, including late/missing evidence."""
    cutoff = (now.astimezone(EASTERN).date()-timedelta(days=90)).isoformat()
    today = now.astimezone(EASTERN).date().isoformat()
    result = {}
    for row in existing + incoming:
        stamp = instant(row.get('OBSERVED_AT'))
        if (row.get('MODE') != MODE or not cutoff <= str(row.get('DATE', '')) <= today
                or not stamp or stamp > now or not row.get('OBSERVATION_ID')):
            continue
        result.setdefault(row['OBSERVATION_ID'], dict(row))
    return sorted(result.values(), key=lambda r: (str(r['DATE']), str(r['OBSERVED_AT']), r['OBSERVATION_ID']))


def save_observations(book, result, run_id, now):
    from nhl_free_roles import OBS_COLUMNS, COVERAGE_COLUMNS
    # Read both before any write. Engine alone owns these two history tables.
    previous = {tab: read_rows(book, tab) for tab in (HISTORY, COVERAGE)}
    for tab, key, columns in ((HISTORY, 'observations', OBS_COLUMNS),
                              (COVERAGE, 'coverage', COVERAGE_COLUMNS)):
        incoming = []
        for index, row in enumerate(result[key]):
            fingerprint = json.dumps([run_id, tab, index, row], sort_keys=True, default=str)
            incoming.append({**row, 'RUN_ID': run_id,
                             'OBSERVATION_ID': hashlib.sha256(fingerprint.encode()).hexdigest()})
        kept = retain(previous[tab], incoming, now)
        write_rows(book, tab, kept, ['OBSERVATION_ID', 'RUN_ID']+columns)


def eligibility(row):
    stamp, start = instant(row.get('OBSERVED_AT')), instant(row.get('GAME_START'))
    source = instant(row.get('SOURCE_UPDATED_AT')) or instant(row.get('SOURCE_PUBLISHED_AT'))
    if row.get('MODE') != MODE:
        return 'WRONG_MODE'
    if row.get('MATCH_STATUS') != 'MATCHED' or not str(row.get('PLAYER_ID', '')).isdigit():
        return 'IDENTITY_UNRESOLVED'
    if not stamp or not start or not source or source > stamp or stamp-source > timedelta(hours=36):
        return 'TIMING_UNVERIFIED'
    if str(row.get('DATE')) != start.astimezone(EASTERN).date().isoformat():
        return 'DATE_MISMATCH'
    if stamp >= start:
        return 'LATE'
    return 'PREGAME'


def seconds(value):
    match = re.fullmatch(r'(\d+):(\d{2})', str(value))
    if not match or int(match[2]) >= 60:
        return None
    return int(match[1])*60+int(match[2])


def actual_workload(row, box):
    """Require native game/player IDs, exact start and team; absence isn't DNP."""
    if not isinstance(box, dict):
        return {'ACTUAL_STATUS': 'UNAVAILABLE'}
    if str(box.get('id')) != str(row.get('GAME_ID')) or instant(box.get('startTimeUTC')) != instant(row.get('GAME_START')):
        return {'ACTUAL_STATUS': 'GAME_MISMATCH'}
    if box.get('gameState') not in ('OFF', 'FINAL'):
        return {'ACTUAL_STATUS': 'NOT_FINAL'}
    sides = [side for side in ('homeTeam', 'awayTeam') if (box.get(side) or {}).get('abbrev') == row.get('TEAM')]
    if len(sides) != 1:
        return {'ACTUAL_STATUS': 'TEAM_MISMATCH'}
    groups = (box.get('playerByGameStats') or {}).get(sides[0], {})
    if not all(isinstance(groups.get(group), list) for group in ('forwards', 'defense', 'goalies')):
        return {'ACTUAL_STATUS': 'INCOMPLETE_BOXSCORE'}
    people = [p for group in groups.values() if isinstance(group, list) for p in group
              if str(p.get('playerId')) == str(row.get('PLAYER_ID'))]
    if len(people) != 1:
        return {'ACTUAL_STATUS': 'NOT_LISTED_UNKNOWN' if not people else 'IDENTITY_CONFLICT'}
    played = seconds(people[0].get('toi'))
    if played is None:
        return {'ACTUAL_STATUS': 'MINUTES_UNAVAILABLE'}
    availability = row.get('AVAILABILITY')
    signal = 'NO_PARTICIPATION_INFERENCE'
    if played > 0:
        signal = ('PROJECTED_ACTIVE_PLAYED' if availability == 'PROJECTED_ACTIVE'
                  else 'REPORTED_ABSENCE_PLAYED_REVIEW')
    return {'ACTUAL_STATUS': 'PLAYED' if played else 'ZERO_ICE_TIME',
            'ACTUAL_TOI_MIN': round(played/60, 3), 'AVAILABILITY_CHECK': signal}


DETAIL_COLUMNS = ['MODE', 'REPORT_AT', 'OBSERVATION_ID', 'RUN_ID', 'DATE', 'GAME_ID', 'TEAM',
                  'PLAYER_ID', 'PLAYER_NAME', 'OBSERVED_ROLE', 'AVAILABILITY', 'OBSERVED_AT',
                  'GAME_START', 'SOURCE', 'CONTENT_HASH', 'MATCH_STATUS', 'SOURCE_UPDATED_AT',
                  'ELIGIBILITY', 'ACTUAL_STATUS',
                  'ACTUAL_TOI_MIN', 'AVAILABILITY_CHECK', 'ACTUAL_SOURCE', 'SOURCE_REVIEW',
                  'LINE_VERIFICATION', 'PP_VERIFICATION', 'RANKING_EVALUATION',
                  'RECOMMENDATION_ALLOWED']


def review_flags(details, history):
    """Explain later updates without rewriting first-capture evidence."""
    reviews = []
    for row in details:
        if row.get('AVAILABILITY_CHECK') != 'REPORTED_ABSENCE_PLAYED_REVIEW':
            continue
        peers = [p for p in history if all(str(p.get(k)) == str(row.get(k))
                 for k in ('GAME_ID', 'TEAM', 'PLAYER_ID'))
                 and p.get('AVAILABILITY') == 'PROJECTED_ACTIVE'
                 and instant(p.get('OBSERVED_AT')) and instant(row.get('OBSERVED_AT'))
                 and instant(p['OBSERVED_AT']) > instant(row['OBSERVED_AT'])]
        pregame = [p for p in peers if eligibility(p) == 'PREGAME']
        late = [p for p in peers if eligibility(p) == 'LATE']
        status = ('LATER_PREGAME_ACTIVE' if pregame else
                  'ACTIVE_UPDATE_ONLY_AFTER_START' if late else 'NO_VERIFIED_ACTIVE_UPDATE')
        reviews.append({**{k: row.get(k, '') for k in
                        ('OBSERVATION_ID', 'DATE', 'GAME_ID', 'TEAM', 'PLAYER_ID', 'PLAYER_NAME',
                         'AVAILABILITY', 'OBSERVED_AT', 'GAME_START', 'ACTUAL_TOI_MIN', 'SOURCE',
                         'CONTENT_HASH', 'ACTUAL_SOURCE')},
                        'MODE': MODE, 'REVIEW_STATUS': status,
                        'LATER_ACTIVE_AT': min((p['OBSERVED_AT'] for p in pregame or late), default=''),
                        'SOURCE_REVIEW': 'RETAINED_HISTORY_CHECK_ONLY',
                        'RECOMMENDATION_ALLOWED': False})
    return reviews


def build_report(observations, coverage, now, fetch, final_boxes=None):
    """Last seven ET slate dates; earliest eligible capture per game/team/player.

    All runs remain in history. Later observations cannot replace a first
    pregame capture. Duplicate identities within that capture fail closed.
    """
    today = now.astimezone(EASTERN).date()
    days = [(today-timedelta(days=n)).isoformat() for n in range(6, -1, -1)]
    rows = [r for r in observations if str(r.get('DATE')) in days]
    grouped = defaultdict(list)
    boxes = dict(final_boxes or {})
    for r in rows:
        key = (str(r.get('DATE')), str(r.get('GAME_ID')), r.get('TEAM'), str(r.get('PLAYER_ID') or r.get('PLAYER_NAME')))
        grouped[key].append(r)
        gid = key[1]
        if gid in boxes and eligibility(r) == 'PREGAME':
            status = actual_workload(r, boxes[gid])['ACTUAL_STATUS']
            if status not in ('PLAYED', 'ZERO_ICE_TIME', 'NOT_LISTED_UNKNOWN'):
                del boxes[gid]
    details = []
    for group in grouped.values():
        eligible = [r for r in group if eligibility(r) == 'PREGAME']
        chosen = min(eligible or group, key=lambda r: instant(r.get('OBSERVED_AT')) or datetime.max.replace(tzinfo=timezone.utc))
        state = eligibility(chosen)
        if instant(chosen.get('OBSERVED_AT')) and instant(chosen['OBSERVED_AT']) > now:
            state = 'TIMING_UNVERIFIED'
        if sum(r.get('RUN_ID') == chosen.get('RUN_ID') for r in group) > 1:
            state = 'CAPTURE_CONFLICT'
        detail = {key: chosen.get(key, '') for key in DETAIL_COLUMNS}
        detail.update(MODE=MODE, REPORT_AT=now.isoformat(), ELIGIBILITY=state,
                      ACTUAL_STATUS='NOT_EVALUATED', SOURCE_REVIEW='NOT_MANUALLY_REVIEWED',
                      LINE_VERIFICATION='NOT_MEASURED', PP_VERIFICATION='NOT_MEASURED',
                      RANKING_EVALUATION='NOT_SIMULATED', RECOMMENDATION_ALLOWED=False)
        gid = str(chosen.get('GAME_ID'))
        if state == 'PREGAME' and instant(chosen['GAME_START']) <= now:
            if gid not in boxes:
                try:
                    boxes[gid] = fetch(gid) if gid.isdigit() else None
                except (requests.RequestException, ValueError, TypeError):
                    boxes[gid] = None
            detail.update(actual_workload(chosen, boxes[gid]))
            detail['ACTUAL_SOURCE'] = 'https://api-web.nhle.com/v1/gamecenter/'+gid+'/boxscore'
        elif state == 'PREGAME':
            detail['ACTUAL_STATUS'] = 'NOT_STARTED'
        details.append(detail)
    daily = []
    for day in days:
        selected = [r for r in details if r['DATE'] == day]
        cov = [r for r in coverage if str(r.get('DATE')) == day]
        teams = {(str(r.get('GAME_ID')), r.get('TEAM')) for r in cov}
        reported = {(str(r.get('GAME_ID')), r.get('TEAM')) for r in cov if r.get('SOURCE')}
        pregame_teams = {(str(r.get('GAME_ID')), r.get('TEAM')) for r in cov
                         if r.get('SOURCE') and str(r.get('COLLECTED_BEFORE_START')).upper() == 'TRUE'}
        timed = [r for r in cov if instant(r.get('OBSERVED_AT'))]
        first_run = min(timed, key=lambda r: instant(r['OBSERVED_AT'])).get('RUN_ID') if timed else None
        first_capture = [r for r in timed if r.get('RUN_ID') == first_run] if first_run else []
        first_teams = {(str(r.get('GAME_ID')), r.get('TEAM')) for r in first_capture}
        first_reports = {(str(r.get('GAME_ID')), r.get('TEAM')) for r in first_capture
                         if r.get('SOURCE') and str(r.get('COLLECTED_BEFORE_START')).upper() == 'TRUE'}
        counts = Counter(r['ACTUAL_STATUS'] for r in selected)
        daily.append(dict(MODE=MODE, DATE=day, REPORT_AT=now.isoformat(),
                          STATUS='OBSERVED' if cov else 'NO_CAPTURE_HISTORY',
                          TEAMS_CAPTURED=len(teams), TEAMS_WITH_REPORTS=len(reported),
                          TEAMS_WITH_PREGAME_REPORTS=len(pregame_teams), CAPTURE_ROWS=len([r for r in rows if r['DATE'] == day]),
                          FIRST_RUN_ID=first_run or '', FIRST_RUN_TEAMS=len(first_teams),
                          FIRST_RUN_PREGAME_REPORTS=len(first_reports),
                          UNIQUE_IDENTITIES=len(selected), PREGAME_IDENTITIES=sum(r['ELIGIBILITY']=='PREGAME' for r in selected),
                          EXCLUDED_IDENTITIES=sum(r['ELIGIBILITY']!='PREGAME' for r in selected),
                          PLAYED=counts['PLAYED'], ZERO_ICE_TIME=counts['ZERO_ICE_TIME'],
                          ACTUAL_UNAVAILABLE=sum(v for k,v in counts.items() if k not in ('PLAYED','ZERO_ICE_TIME')),
                          ABSENCE_PLAYED_REVIEW=sum(r['AVAILABILITY_CHECK']=='REPORTED_ABSENCE_PLAYED_REVIEW' for r in selected),
                          SOURCE_REVIEWS_COMPLETED=0, LINE_VERIFICATION='NOT_MEASURED',
                          PP_VERIFICATION='NOT_MEASURED', RANKING_EVALUATION='NOT_SIMULATED',
                          RECOMMENDATION_ALLOWED=False))
    return details, daily


def run_report(book, now, fetch=None):
    started = time.monotonic()
    calls = 0
    def limited_fetch(gid):
        nonlocal calls
        if calls >= 64 or time.monotonic()-started > 120:
            return None
        calls += 1
        response = requests.get('https://api-web.nhle.com/v1/gamecenter/'+gid+'/boxscore', timeout=(5, 10))
        response.raise_for_status()
        return response.json()
    status = dict(MODE=MODE, REPORT_AT=now.isoformat(), STATUS='BUILDING', ERROR='', RECOMMENDATION_ALLOWED=False)
    write_rows(book, STATUS, [status], list(status))
    try:
        history = read_rows(book, HISTORY)
        # Read-only reuse across observation jobs; never feed these into official grading.
        finals = {}
        if history and os.getenv('NHL_SOG_REFRESH_FINALS') != '1':
            for row in read_rows(book, 'SOG_Ice_V2_Final_Boxes'):
                checked = instant(row.get('CHECKED_AT'))
                if row.get('MODE') != MODE or not checked or checked > now:
                    continue
                try:
                    box = json.loads(row.get('BOX_JSON', ''))
                    start = instant(box.get('startTimeUTC')) if isinstance(box, dict) else None
                    if start and start <= checked:
                        finals[str(row['GAME_ID'])] = box
                except (KeyError, TypeError, ValueError):
                    continue
        details, daily = build_report(history, read_rows(book, COVERAGE), now, fetch or limited_fetch, finals)
        # Retain flagged cases beyond the report's rolling seven-day window.
        reviews = {r['OBSERVATION_ID']: r for r in read_rows(book, 'Free_Role_Flag_Review')}
        reviews.update({r['OBSERVATION_ID']: r for r in review_flags(details, history)})
        if reviews:
            values = list(reviews.values())
            write_rows(book, 'Free_Role_Flag_Review', values, list(values[0]))
        write_rows(book, DETAIL, details, DETAIL_COLUMNS)
        write_rows(book, DAILY, daily, list(daily[0]))
        status['STATUS'] = 'READY' if details else 'WAITING_FOR_HISTORY'
        write_rows(book, STATUS, [status], list(status))
        return details, daily
    except Exception as exc:
        status.update(STATUS='FAILED', ERROR=type(exc).__name__)
        write_rows(book, STATUS, [status], list(status))
        raise


def main():
    import gspread
    from google.oauth2.service_account import Credentials
    credentials = Credentials.from_service_account_info(json.loads(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON']),
        scopes=['https://www.googleapis.com/auth/spreadsheets'])
    book = gspread.authorize(credentials).open_by_key('1OpER7aRmMFWyxMONdg_LqiyQ47cA3dWRSR8UEQH8FIM')
    details, daily = run_report(book, datetime.now(timezone.utc))
    print(json.dumps({'mode': MODE, 'identities': len(details), 'days': len(daily), 'recommendation_allowed': False}))


if __name__ == '__main__':
    main()
