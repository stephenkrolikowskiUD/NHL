"""Licensed NHL role-feed adapter. Never scrape blocked pages or use trial data."""
import json
import os
from collections import defaultdict
from datetime import timedelta
from zoneinfo import ZoneInfo
import requests
from role_history import instant

BASE = 'https://api.sportsdata.io/v3/nhl/'
ALIASES = {'LA': 'LAK', 'NJ': 'NJD', 'SJ': 'SJS', 'TB': 'TBL', 'WAS': 'WSH', 'MON': 'MTL'}


def abbr(value):
    return ALIASES.get(str(value), str(value))


def parse_roles(lines, players, goalies, day, now, starts, source):
    if not all(isinstance(v, list) for v in (lines, players, goalies)):
        raise ValueError('NHL role feed schema unavailable')
    people = defaultdict(list)
    for p in players:
        people[abbr(p.get('Team'))].append(p)
    output = []
    def record(team, player_id, name, role, unit, confidence, verified=True):
        start = instant(starts.get(team))
        if not start or start <= now or not name or not player_id:
            return
        if start.astimezone(ZoneInfo('America/New_York')).date().isoformat() != day:
            return
        roster = people[team]
        complete = (len(roster) >= 18 and len({p.get('PlayerID') for p in roster}) == len(roster)
                    and all('InjuryStatus' in p and p.get('PlayerID') and p.get('FirstName')
                            and p.get('LastName') for p in roster))
        absent = [str(p.get('FirstName', ''))+' '+str(p.get('LastName', '')) for p in roster
                  if str(p.get('InjuryStatus') or '').upper() == 'OUT']
        uncertain = any(str(p.get('InjuryStatus') or '').upper()
                        not in {'', 'OUT'} for p in roster)
        own = [p for p in roster if p.get('PlayerID') == player_id]
        if len(own) != 1 or own[0].get('InjuryStatus'):
            verified = False
        output.append(dict(PLAYER_NAME=name, PLAYER_ID=str(player_id), TEAM=team, ROLE_DATE=day,
                           ROLE=role, PP_UNIT=unit, ABSENCES=json.dumps(absent), UNCERTAIN=uncertain,
                           ROLE_VERIFIED=verified, CONTEXT_VERIFIED=complete,
                           SOURCE=source, CONFIDENCE=confidence, OBSERVED_AT=now.isoformat(),
                           SOURCE_UPDATED_AT='', VALID_UNTIL=min(now+timedelta(hours=6), start).isoformat(),
                           GAME_START=start.isoformat(), EVIDENCE_KIND='PREGAME_OBSERVATION'))
    for team in lines:
        code = abbr(team.get('Key'))
        ev, pp = team.get('EvenStrengthLines'), team.get('PowerPlayLines')
        if not isinstance(ev, list) or not isinstance(pp, list):
            continue
        # A missing PP array cannot be interpreted as "not on the power play".
        pp_complete = all(sum(p.get('LineNumber') == n for p in pp) == 5 for n in (1, 2))
        ids = [p.get('PlayerID') for p in ev]
        if len(ids) != len(set(ids)) or None in ids:
            continue
        for p in ev:
            position, line = p.get('Position'), p.get('LineNumber')
            if position not in {'LW', 'RW', 'C', 'D'} or line not in {1, 2, 3, 4}:
                continue
            assignments = {r.get('LineNumber') for r in pp if r.get('PlayerID') == p['PlayerID']}
            unit = str(next(iter(assignments))) if len(assignments) == 1 and assignments <= {1, 2} else ('NONE' if not assignments and pp_complete else '')
            record(code, p['PlayerID'], p.get('Name'), ('D' if position == 'D' else 'F')+str(line),
                   unit, 'DEPTH_CHART')
    for game in goalies:
        if str(game.get('Day', ''))[:10] != day or game.get('Status') != 'Scheduled':
            continue
        for side in ('Home', 'Away'):
            p = game.get(side+'Goaltender') or {}
            record(abbr(game.get(side+'Team')), p.get('PlayerID'),
                   (str(p.get('FirstName', ''))+' '+str(p.get('LastName', ''))).strip(),
                   'STARTER', '', 'CONFIRMED' if p.get('Confirmed') is True else 'PROJECTED',
                   p.get('Confirmed') is True)
    return output


def fetch_roles(day, now, starts, season, get=None, environ=None):
    env = os.environ if environ is None else environ
    key = env.get('SPORTSDATAIO_NHL_KEY')
    if not key:
        return [], ['NHL role feed not activated: SPORTSDATAIO_NHL_KEY is missing']
    if env.get('SPORTSDATAIO_NHL_LIVE', '').lower() != 'true':
        return [], ['NHL role feed disabled: confirm licensed, non-scrambled data with SPORTSDATAIO_NHL_LIVE=true']
    get = get or requests.get
    # SportsDataIO uses the season END year; NHL logs use YYYYyyyy.
    end_year = str(season)[-4:]
    paths = [f'stats/json/LinesBySeason/{end_year}', 'scores/json/Players',
             f'projections/json/StartingGoaltendersByDate/{day}']
    try:
        payloads = []
        for path in paths:
            response = get(BASE+path, headers={'Ocp-Apim-Subscription-Key': key}, timeout=15)
            response.raise_for_status()
            payloads.append(response.json())
        return parse_roles(*payloads, day, now, starts, BASE+paths[0]), []
    except (requests.RequestException, ValueError, TypeError, KeyError) as exc:
        # Never log request objects or exception messages containing credentials.
        return [], ['NHL role feed unavailable: '+exc.__class__.__name__]
