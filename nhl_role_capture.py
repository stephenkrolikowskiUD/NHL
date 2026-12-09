"""Later pregame role capture only. Never imports the engine or writes picks."""
import json
import os
from datetime import datetime, timedelta, timezone

import requests
from nhl_free_roles import run_observer
from nhl_role_verification import EASTERN, instant, write_rows


def upcoming(schedule, now):
    return [g for g in schedule if instant(g.get('COMMENCE_TIME'))
            and timedelta(minutes=30) <= instant(g['COMMENCE_TIME'])-now <= timedelta(hours=3)]


def fetch_json(url):
    response = requests.get(url, timeout=(5, 20))
    response.raise_for_status()
    return response.json()


def run(book, now, fetch=fetch_json, observer=run_observer):
    day = now.astimezone(EASTERN).date().isoformat()
    payload = fetch('https://api-web.nhle.com/v1/schedule/'+day)
    days = [d for d in payload.get('gameWeek', []) if d.get('date') == day]
    if len(days) != 1:
        raise ValueError('Requested schedule day unavailable')
    schedule = [dict(GAME_ID=g['id'], GAME_DATE=day, HOME=g['homeTeam']['abbrev'],
                     AWAY=g['awayTeam']['abbrev'], COMMENCE_TIME=g['startTimeUTC'])
                for g in days[0]['games']]
    games = upcoming(schedule, now)
    status = dict(MODE='OBSERVATION_ONLY', CHECKED_AT=now.isoformat(), DATE=day,
                  STATUS='NO_GAMES_IN_WINDOW', GAMES_IN_WINDOW=len(games),
                  RECOMMENDATION_ALLOWED=False)
    if games:
        roster = []
        for team in sorted({g[k] for g in games for k in ('HOME', 'AWAY')}):
            players = fetch('https://api-web.nhle.com/v1/roster/'+team+'/current')
            for group in ('forwards', 'defensemen', 'goalies'):
                roster.extend(dict(id=p['id'], team_abbr=team, position=p.get('positionCode', ''),
                                   player_name=p['firstName']['default']+' '+p['lastName']['default'])
                              for p in players.get(group, []))
        result = observer(day, now, games, roster, book,
                          'role-only-'+now.isoformat(), lambda *args: None)
        if result is None or result['summary'].get('HISTORY_STATUS') != 'SAVED':
            raise RuntimeError('Pregame role history not saved')
        status['STATUS'] = result['summary']['STATUS']
        status['NOTE'] = 'Window-only capture; does not refresh prices or SOG candidate captures.'
    write_rows(book, 'Free_Role_Capture_Status', [status], list(status))
    return status


def main():
    import gspread
    from google.oauth2.service_account import Credentials
    credentials = Credentials.from_service_account_info(json.loads(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON']),
        scopes=['https://www.googleapis.com/auth/spreadsheets'])
    book = gspread.authorize(credentials).open_by_key('1OpER7aRmMFWyxMONdg_LqiyQ47cA3dWRSR8UEQH8FIM')
    now = datetime.now(timezone.utc)
    try:
        print(json.dumps(run(book, now)))
    except Exception as error:
        status = dict(MODE='OBSERVATION_ONLY', CHECKED_AT=now.isoformat(), STATUS='FAILED',
                      ERROR=type(error).__name__, RECOMMENDATION_ALLOWED=False)
        write_rows(book, 'Free_Role_Capture_Status', [status], list(status))
        raise


if __name__ == '__main__':
    main()
