"""Conservative NHL game-specific grading evidence; no I/O or credentials."""
from datetime import datetime
import math
import re
import unicodedata


def name_key(value):
    value = unicodedata.normalize('NFKD', str(value or ''))
    value = ''.join(c for c in value if not unicodedata.combining(c)).lower()
    return re.sub(r'[^a-z0-9]', '', value)


def instant(value):
    try:
        v = str(value or '')
        dt = datetime.fromisoformat(v.replace('Z', '+00:00'))
        return dt.timestamp() if dt.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None


def number(value):
    try:
        if value is None or str(value).strip() == '':
            return None
        v = float(value)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def identities(rows):
    """Return all native IDs per normalized full name, retaining ambiguity."""
    result = {}
    for row in rows:
        pid = str(row.get('player_id') or '').strip()
        name = name_key(row.get('player_name'))
        if re.fullmatch(r'\d+', pid) and name:
            result.setdefault(name, set()).add(pid)
    return result


def resolve_game(pick, games):
    team = str(pick.get('team') or '').strip().upper()
    start = instant(pick.get('COMMENCE_TIME'))
    if not team or start is None:
        return None
    candidates = [g for g in games if isinstance(g, dict)
                  and team in [str((g.get(side) or {}).get('abbrev') or '').upper() for side in ('homeTeam', 'awayTeam')]
                  and instant(g.get('startTimeUTC')) == start
                  and str(g.get('gameState') or '').upper() in ('OFF', 'FINAL')
                  and str(g.get('id') or '').isdigit()]
    return candidates[0] if len(candidates) == 1 else None


def player_stats(pick, game, boxscore, ids):
    """Require a unique native identity on the correct team in the exact final game.

    Missing/ambiguous identity, player, game or statistic remains unavailable.
    Absence in a box score does not prove DNP.
    """
    options = ids.get(name_key(pick.get('player')), set())
    if len(options) != 1 or not isinstance(boxscore, dict):
        return None
    if str(boxscore.get('id') or '') != str(game.get('id') or ''):
        return None
    if str(boxscore.get('gameState') or '').upper() not in ('OFF', 'FINAL'):
        return None
    team = str(pick.get('team') or '').strip().upper()
    sides = [side for side in ('homeTeam', 'awayTeam')
             if str((boxscore.get(side) or {}).get('abbrev') or '').upper() == team]
    if len(sides) != 1:
        return None
    groups = (boxscore.get('playerByGameStats') or {}).get(sides[0])
    if not isinstance(groups, dict):
        return None
    people = [p for group in ('forwards', 'defense', 'goalies') for p in (groups.get(group) or [])
              if isinstance(p, dict) and str(p.get('playerId') or '') in options]
    if len(people) != 1:
        return None
    p = people[0]
    # NHL lists dressed backup goalies with 00:00; listing is not participation.
    toi = re.fullmatch(r'(\d+):(\d{2})', str(p.get('toi') or '').strip())
    if not toi or int(toi.group(2)) >= 60 or int(toi.group(1)) * 60 + int(toi.group(2)) <= 0:
        return None
    mapped = {'G':'goals','A':'assists','PTS':'points','SOG':'sog','BLK':'blockedShots',
              'HITS':'hits','PIM':'pim','SV':'saves','GA':'goalsAgainst','SA':'shotsAgainst','SV_PCT':'savePctg'}
    stats = {metric: number(p.get(field)) for metric, field in mapped.items()}
    if stats['PTS'] is None and stats['G'] is not None and stats['A'] is not None:
        stats['PTS'] = stats['G'] + stats['A']
    stats['PPP'] = number(p.get('powerPlayPoints'))
    if stats['PPP'] is None:
        pg, pa = number(p.get('powerPlayGoals')), number(p.get('powerPlayAssists'))
        if pg is not None and pa is not None:
            stats['PPP'] = pg + pa
    decision = str(p.get('decision') or '').upper()
    stats['W'] = (1.0 if decision.startswith('W') else 0.0) if decision in ('W','L','O','OT','WIN','LOSS') else None
    return stats


def _matched_side(pick, game, boxscore, ids):
    """Find a unique player and team in a verified final game; absence stays unknown."""
    options = ids.get(name_key(pick.get('player')), set())
    if len(options) != 1 or not isinstance(boxscore, dict):
        return None
    if str(boxscore.get('id') or '') != str(game.get('id') or '') or str(boxscore.get('gameState') or '').upper() not in ('OFF', 'FINAL'):
        return None
    if instant(boxscore.get('startTimeUTC')) != instant(game.get('startTimeUTC')) or instant(game.get('startTimeUTC')) is None:
        return None
    team = str(pick.get('team') or '').strip().upper()
    sides = [side for side in ('homeTeam', 'awayTeam') if str((boxscore.get(side) or {}).get('abbrev') or '').upper() == team]
    if len(sides) != 1:
        return None
    groups = (boxscore.get('playerByGameStats') or {}).get(sides[0])
    if not isinstance(groups, dict) or any(not isinstance(groups.get(k), list) for k in ('forwards','defense','goalies')):
        return None
    people = [p for group in ('forwards','defense','goalies') for p in groups[group] if isinstance(p, dict) and str(p.get('playerId') or '') in options]
    if len(people) > 1:
        return None
    return next(iter(options)), team, people[0] if people else None


def confirmed_dnp(pick, game, boxscore, ids, evidence=()):
    """Explicitly reviewed nonparticipation or a named dressed player at 00:00.

    No roster/box-score omission is sufficient by itself. Reviewed entries are
    keyed by native player ID, game, team and cited league/team evidence.
    """
    matched = _matched_side(pick, game, boxscore, ids)
    if matched is None:
        return False
    pid, team, person = matched
    if person is not None:
        toi = re.fullmatch(r'(\d+):(\d{2})', str(person.get('toi') or '').strip())
        if not toi or int(toi.group(2)) >= 60:
            return False
        return int(toi.group(1)) == 0 and int(toi.group(2)) == 0
    verified = [e for e in evidence if isinstance(e, dict)
                and str(e.get('game_id') or '') == str(game['id'])
                and str(e.get('player_id') or '') == pid
                and str(e.get('team') or '').upper() == team
                and e.get('status') == 'confirmed_not_played'
                and isinstance(e.get('source'), str)
                and (e['source'].startswith('https://www.nhl.com/') or e['source'].startswith('https://frontend.d3.nhle.com/utah/'))]
    return len(verified) == 1


def power_play_points(pick, game, boxscore, ids, landing):
    """Count a participating player's PP goals/assists from a complete NHL final summary."""
    matched = _matched_side(pick, game, boxscore, ids)
    if matched is None or matched[2] is None or player_stats(pick, game, boxscore, ids) is None:
        return None
    pid, team, person = matched
    if not isinstance(landing, dict) or str(landing.get('id') or '') != str(game['id']) or str(landing.get('gameState') or '').upper() not in ('OFF','FINAL') or instant(landing.get('startTimeUTC')) != instant(game.get('startTimeUTC')):
        return None
    sides = ('homeTeam','awayTeam')
    if any((landing.get(s) or {}).get('abbrev') != (boxscore.get(s) or {}).get('abbrev') for s in sides):
        return None
    scores = {str(landing[s]['abbrev']): number(landing[s].get('score')) for s in sides}
    if any(v is None or v < 0 or int(v) != v for v in scores.values()) or len(scores) != 2:
        return None
    periods = (landing.get('summary') or {}).get('scoring')
    if not isinstance(periods, list) or not periods:
        return None
    observed = {k: 0 for k in scores}; events = set(); goals = assists = pp = 0
    shootout = (landing.get('periodDescriptor') or {}).get('periodType') == 'SO'
    if shootout:
        # The winning attempt adds one to the team score, never to player totals.
        if len(periods) != 5 or any(not isinstance(p, dict) for p in periods):
            return None
        kinds = [(p.get('periodDescriptor') or {}).get('periodType') for p in periods]
        if kinds != ['REG', 'REG', 'REG', 'OT', 'SO']:
            return None
        deciding = periods[-1].get('goals')
        if not isinstance(deciding, list) or len(deciding) != 1 or not isinstance(deciding[0], dict):
            return None
        winner = max(scores, key=scores.get)
        if (scores[winner] != min(scores.values()) + 1
                or (deciding[0].get('teamAbbrev') or {}).get('default') != winner
                or any(number(deciding[0].get(s+'Score')) != scores[landing[s+'Team']['abbrev']]
                       for s in ('away','home'))):
            return None
        scores[winner] -= 1
        periods = periods[:-1]
    for period in periods:
        if not isinstance(period, dict) or not isinstance(period.get('goals'), list):
            return None
        if (period.get('periodDescriptor') or {}).get('periodType') == 'SO':
            return None  # Unexpected or unverified shootout.
        for goal in period['goals']:
            if not isinstance(goal, dict) or not isinstance(goal.get('assists'), list):
                return None
            event = str(goal.get('eventId') or '')
            club = (goal.get('teamAbbrev') or {}).get('default')
            strength = str(goal.get('strength') or '').lower()
            scorer = str(goal.get('playerId') or '')
            assist_ids = [str(a.get('playerId') or '') for a in goal['assists'] if isinstance(a, dict)]
            if not event.isdigit() or event in events or club not in observed or strength not in ('ev','pp','sh') or not scorer.isdigit() or len(assist_ids) != len(goal['assists']) or any(not a.isdigit() for a in assist_ids) or len(set([scorer]+assist_ids)) != 1+len(assist_ids):
                return None
            events.add(event); observed[club] += 1
            if club == team:
                goals += scorer == pid
                assists += pid in assist_ids
                pp += strength == 'pp' and (scorer == pid or pid in assist_ids)
    if observed != scores or number(person.get('goals')) != goals or number(person.get('assists')) != assists:
        return None
    return float(pp)
