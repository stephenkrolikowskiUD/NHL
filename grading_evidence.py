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
