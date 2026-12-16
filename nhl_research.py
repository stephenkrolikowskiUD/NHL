"""Pure season, usage and captured-price helpers shared by engine and grader."""
from datetime import date, datetime, timedelta
import math
import re
import unicodedata
from workload_policy import assess, classify, flag


def number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (ValueError, TypeError):
        return None


def season_for_date(value):
    try:
        day = date.fromisoformat(str(value)[:10])
        year = day.year if day.month >= 7 else day.year - 1
        return f'{year}{year + 1}'
    except ValueError:
        return ''


def game_type(row):
    explicit = number(row.get('GAME_TYPE') or row.get('gameTypeId') or row.get('game_type'))
    if explicit in (1, 2, 3):
        return int(explicit)
    gid = str(row.get('gameId') or row.get('game_id') or '')
    if re.fullmatch(r'\d{10}(?:\.0)?', gid) and gid[4:6] in ('01', '02', '03'):
        return int(gid[4:6])
    return None  # Legacy goalie rows lack game IDs; do not guess playoff status.


def annotate_log(row):
    out = dict(row)
    out['SEASON_ID'] = str(row.get('SEASON_ID') or season_for_date(row.get('game_date')))
    out['GAME_TYPE'] = game_type(row) or ''
    return out


def season_rows(rows, season, kind=2):
    return [r for r in rows if str(r.get('SEASON_ID') or season_for_date(r.get('game_date'))) == str(season) and game_type(r) == kind]


def toi_minutes(value):
    if isinstance(value, str) and ':' in value:
        try:
            minutes, seconds = value.split(':')
            seconds = float(seconds)
            return float(minutes) + seconds / 60 if 0 <= seconds < 60 else None
        except (ValueError, TypeError):
            return None
    return number(value)


def skater_counts(blocks, hits):
    values = [number(blocks), number(hits)]
    if any(v is None or v < 0 or not v.is_integer() for v in values):
        return None
    return dict(BLK=int(values[0]), HITS=int(values[1]))


def needs_box(row):
    return skater_counts(row.get('BLK'), row.get('HITS')) is None


def enrich_skater(row, lookup):
    """Missing box data leaves affected fields blank and retryable, not a zero game."""
    box = lookup.get((str(row['gameId']), str(row['player_id'])))
    if not box or needs_box(box):
        row.update(DK_FP=None, UD_FP=None)
        return
    row.update(BLK=box['BLK'], HITS=box['HITS'], FOW=box.get('FOW', row.get('FOW')))
    row['DK_FP'] = round(row['G']*8.5 + row['A']*5 + row['SOG']*1.5 + row['BLK']*1.3, 1)
    row['UD_FP'] = round(row['G']*6 + row['A']*4 + row['PPP']*0.5 + row['SOG'] + row['HITS']*0.5 + row['BLK'], 1)


def observed_mean(rows, key):
    vals = [v for row in rows if (v := number(row.get(key))) is not None]
    return round(sum(vals)/len(vals), 3) if vals else None


def season_summary(rows, season, stats, kind=2):
    current = sorted(season_rows(rows, season, kind), key=lambda r: str(r.get('game_date', '')), reverse=True)
    prior = season_rows(rows, f'{int(str(season)[:4])-1}{int(str(season)[:4])}', kind)
    out = {'SEASON_ID': season, 'GAME_TYPE': kind, 'CURRENT_SEASON_GP': len(current), 'PRIOR_SEASON_GP': len(prior),
           'HISTORY_GP': len(rows), 'SAMPLE_BASIS': 'current season regular season' if kind == 2 else 'current season playoffs',
           'LIMITED_SAMPLE': len(current) < 5}
    for stat in stats:
        for prefix, sample in [('Seas_', current), ('Prior_', prior), ('L5_', current[:5]), ('L3_', current[:3])]:
            out[prefix + stat] = observed_mean(sample, stat) if sample else 0
    for prefix, sample in [('L5_', current[:5]), ('Seas_', current)]:
        vals = [toi_minutes(r.get('TOI')) for r in sample]
        vals = [v for v in vals if v is not None]
        out[prefix+'TOI_MIN'] = round(sum(vals)/len(vals), 3) if vals else ''
    return out


def normalized_name(value):
    text = unicodedata.normalize('NFKD', str(value or '')).lower()
    return re.sub(r'[^a-z0-9]', '', text)


def fresh_quote(value, now):
    try:
        updated = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return updated.tzinfo is not None and timedelta(0) <= now - updated <= timedelta(hours=2)
    except (TypeError, ValueError):
        return False


def capture_pick_price(pick, props, captured_at):
    """Match the same player, metric AND line. Never assign another line's odds."""
    lean = str(pick.get('lean', '')).upper()
    lean = 'UNDER' if lean == 'FADE' else lean
    target_line = number(pick.get('line'))
    if lean not in ('OVER', 'UNDER') or target_line is None:
        return {'PRICE_STATUS': 'UNPRICED'}
    metric = str(pick.get('prop_type', '')).upper().strip()
    for prop in props:
        if normalized_name(prop.get('PLAYER_NAME')) != normalized_name(pick.get('player')):
            continue
        if str(prop.get('METRIC', '')).upper().strip() != metric or number(prop.get('DK_LINE')) != target_line:
            continue
        book, odds = prop.get(f'BEST_{lean}_BOOK'), number(prop.get(f'BEST_{lean}_ODDS'))
        updated = prop.get(f'BEST_{lean}_QUOTE_TIME')
        if not book or odds is None or abs(odds) < 100:
            book = prop.get('REFERENCE_BOOK') or prop.get('BOOK')
            odds = number(prop.get(f'{lean}_ODDS'))
            updated = prop.get('QUOTE_TIME')
        if book and odds is not None and abs(odds) >= 100:
            return {'PICK_BOOK': book, 'PICK_ODDS': odds, 'PICK_LINE': target_line,
                    'QUOTE_TIME': updated, 'REFERENCE_QUOTE_TIME': prop.get('QUOTE_TIME'),
                    'PRICE_CAPTURED_AT': captured_at, 'PRICE_STATUS': 'CAPTURED'}
    return {'PRICE_STATUS': 'UNPRICED'}


def settled_units(result, odds, book):
    """One unit per settled priced pick; DNP excluded, pushes return the stake."""
    value = number(odds)
    if str(book or '').strip().lower() in {'', 'nan', 'none', 'null'} or value is None or abs(value) < 100:
        return None
    result = str(result or '').upper()
    if result == 'YES':
        return value/100 if value > 0 else 100/abs(value)
    if result == 'NO':
        return -1.0
    if result == 'PUSH':
        return 0.0
    return None


def eligible_market_picks(picks, props, roster, starts, now):
    """Fail closed on invented markets, unknown players and unverified starts."""
    from datetime import datetime
    players = {}
    for r in roster:
        name = normalized_name(r.get('player_name'))
        players[name] = None if name in players else r
    result, seen = [], set()
    for pick in picks:
        player = players.get(normalized_name(pick.get('player')))
        if not player:
            continue
        team = player.get('team_abbr', '')
        try:
            start = datetime.fromisoformat(str(starts.get(team, '')).replace('Z', '+00:00'))
            if start.tzinfo is None or start <= now:
                continue
        except (ValueError, TypeError):
            continue
        side = str(pick.get('lean', '')).upper().replace('FADE', 'UNDER')
        metric = str(pick.get('prop_type', '')).strip().upper()
        is_goalie = player.get('player_type') == 'goalie'
        if metric not in ({'SV'} if is_goalie else {'PTS', 'G', 'SOG', 'PPP', 'HITS'}):
            continue
        if pick.get('SELECTION_POLICY') == LIVE_POLICY:
            if pick.get('RECOMMENDATION_STATUS') != 'ELIGIBLE' or quality_hold(pick):
                continue
            if side == 'UNDER' or metric == 'PPP':
                try:
                    expiry = datetime.fromisoformat(str(pick.get('WORKLOAD_VALID_UNTIL')))
                    if expiry.tzinfo is None or expiry <= now:
                        continue
                except ValueError:
                    continue
        candidate = {**pick, 'player': player['player_name'], 'team': team,
                     'game': f"{team} vs {player.get('opp_abbr_tonight', '')}",
                     'prop_type': metric, 'lean': side}
        price = capture_pick_price(candidate, props, now.isoformat())
        if (price.get('PRICE_STATUS') != 'CAPTURED'
                or not fresh_quote(price['QUOTE_TIME'], now)
                or not fresh_quote(price['REFERENCE_QUOTE_TIME'], now)):
            continue
        if pick.get('MODEL_POLICY') and any(pick.get(k) != price.get(k) for k in ('PICK_BOOK', 'PICK_ODDS', 'PICK_LINE')):
            continue  # Never attach an estimate to a different publication price.
        key = (normalized_name(candidate['player']), metric, number(pick.get('line')), side)
        if key in seen:
            continue
        seen.add(key)
        result.append({**candidate, **price, 'confidence': 'LEAN',
                       'SELECTION_POLICY': LIVE_POLICY if pick.get('SELECTION_POLICY') == LIVE_POLICY else 'nhl-exact-market-pregame-v1',
                       'rank': len(result) + 1})
    return result


NUMERIC_POLICY = 'nhl-market-prior-research-v1'
LIVE_POLICY = 'nhl-live-workload-quality-v3'


def quality_hold(row):
    """Reject the candidate, never infer a positive estimate for the other side."""
    if row.get('WORKLOAD_STATUS') not in ('STABLE', 'UNKNOWN'):
        return 'Changing workload or return-risk flag'
    if not flag(row.get('WORKLOAD_HISTORY_OK')):
        return 'Need eight or more consistent same-team ice-time records'
    if row.get('lean') == 'UNDER' and row.get('WORKLOAD_STATUS') != 'STABLE':
        return 'Lower requires verified stable workload'
    if row.get('prop_type') == 'SV' and not flag(row.get('LIVE_START_CONFIRMED')):
        return 'Goalie start not confirmed'
    if row.get('prop_type') == 'PPP' and row.get('lean') == 'OVER' and not flag(row.get('LIVE_PP_CONFIRMED')):
        return 'Power-play over requires verified stable PP1 or PP2 assignment'
    return ''


def workload_context(logs, player, now, season, kind=2):
    goalie = player.get('player_type') == 'goalie'
    player_logs = [r for r in season_rows(logs, season, kind)
                   if normalized_name(r.get('player_name')) == normalized_name(player.get('player_name'))]
    history = [{'date': r.get('game_date'), 'minutes': toi_minutes(r.get('TOI')),
                'team': r.get('team_abbr'), 'role': r.get('STARTER_STATUS') if goalie else r.get('LINE'),
                'pp_unit': r.get('PP_UNIT'), 'absences': r.get('ROLE_ABSENCES'),
                'context_verified': r.get('ROLE_CONTEXT_VERIFIED')} for r in player_logs]
    context = {'team': player.get('team_abbr'), 'date': player.get('LINEUP_DATE'),
               'checked_at': player.get('LINEUP_CHECKED_AT'), 'source': player.get('LINEUP_SOURCE'),
               'verified': flag(player.get('LINEUP_VERIFIED')) and flag(player.get('TEAMMATE_CONTEXT_VERIFIED')),
               'teammate_absences': player.get('TEAMMATE_ABSENCES'), 'returning': player.get('RETURNING'),
               'restricted': player.get('MINUTES_RESTRICTED'), 'goalie': goalie,
               'role': player.get('STARTER_STATUS') if goalie else player.get('LINE'),
               'pp_unit': player.get('PP_UNIT'),
               'require_teammate_history': player.get('ROLE_HISTORY_REQUIRED'),
               'teammate_uncertain': player.get('TEAMMATE_UNCERTAIN'),
               'valid_until': player.get('LINEUP_VALID_UNTIL')}
    context['source_note'] = player.get('ROLE_FEED_NOTE')
    workload = assess(history, context, now.date().isoformat(), now, 'NHL')
    stable = workload['WORKLOAD_STATUS'] == 'STABLE'
    workload['LIVE_START_CONFIRMED'] = goalie and (
        str(player.get('starter_status', '')).lower() == 'confirmed' or
        (stable and player.get('STARTER_STATUS') == 'STARTER'))
    workload['LIVE_PP_CONFIRMED'] = stable and str(player.get('PP_UNIT')) in ('1', '2')
    return workload


def rank_market_candidates(props, roster, logs, starts, now, season, kind=2):
    """Unvalidated, deterministic baseline. No AI, H2H or role bonuses.

    Twenty no-vig market-prior observations temper historical clear rates.
    Five decisive games and positive estimated return are availability gates,
    not evidence of calibration. Pushes contribute zero estimated profit.
    """
    from collections import defaultdict
    history = defaultdict(dict)
    for row in season_rows(logs, season, kind):
        day = str(row.get('game_date', ''))[:10]
        try:
            date.fromisoformat(day)
        except ValueError:
            continue
        if day >= now.date().isoformat():
            continue
        key = normalized_name(row.get('player_name'))
        history[key].setdefault(day, row)
    output = []
    workloads = {normalized_name(p.get('player_name')): workload_context(logs, p, now, season, kind)
                 for p in roster}
    for prop in props:
        line = number(prop.get('DK_LINE'))
        over, under = number(prop.get('OVER_ODDS')), number(prop.get('UNDER_ODDS'))
        if line is None or over is None or under is None or min(abs(over), abs(under)) < 100:
            continue
        if not fresh_quote(prop.get('QUOTE_TIME'), now):
            continue
        implied = lambda o: abs(o)/(abs(o)+100) if o < 0 else 100/(o+100)
        prior = implied(over)/(implied(over)+implied(under))
        metric = str(prop.get('METRIC', '')).upper()
        workload = workloads.get(normalized_name(prop.get('PLAYER_NAME')), {})
        since = workload.get('WORKLOAD_BASELINE_SINCE') if workload.get('WORKLOAD_STATUS') == 'STABLE' else ''
        values = [number(r.get(metric)) for r in history[normalized_name(prop.get('PLAYER_NAME'))].values()
                  if not since or str(r.get('game_date', ''))[:10] >= since]
        values = [v for v in values if v is not None]
        wins, losses = sum(v > line for v in values), sum(v < line for v in values)
        n = wins + losses
        if n < 5:
            continue
        probability = (wins + 20 * prior)/(n + 20)
        for side, p in [('OVER', probability), ('UNDER', 1-probability)]:
            candidate = {'player': prop.get('PLAYER_NAME'), 'prop_type': metric,
                         'line': line, 'lean': side}
            eligible = eligible_market_picks([candidate], [prop], roster, starts, now)
            if not eligible:
                continue
            row = eligible[0]
            odds = row['PICK_ODDS']
            payout = odds/100 if odds > 0 else 100/abs(odds)
            ev = 100 * (n/len(values)) * (p*payout-(1-p))
            if ev <= 0:
                continue
            row.update(MODEL_POLICY=NUMERIC_POLICY, MODEL_PROBABILITY=p,
                       MODEL_EV_PCT=ev, MODEL_GAMES=n,
                       MODEL_PUSH_PROBABILITY=1-n/len(values),
                       SELECTION_POLICY=LIVE_POLICY,
                       rationale='Market-adjusted historical estimate; unvalidated research, not a proven edge.')
            row = classify(row, workloads[normalized_name(row['player'])])
            hold = quality_hold(row)
            if hold:
                row.update(RECOMMENDATION_STATUS='RESEARCH_ONLY', QUALITY_HOLD=hold)
            elif row['WORKLOAD_STATUS'] == 'UNKNOWN':
                row['rationale'] += ' Ice-time history checked; current role unverified.'
            output.append(row)
    output.sort(key=lambda r: (-r['MODEL_EV_PCT'], -r['MODEL_GAMES'],
                              normalized_name(r['player']), r['prop_type'], r['line'], r['lean'],
                              r['PICK_BOOK']))
    unique, seen = [], set()
    for row in output:
        key = (normalized_name(row['player']), row['prop_type'], row['lean'])
        if key not in seen:
            unique.append({**row, 'rank': len(unique)+1})
            seen.add(key)
    return unique


def cap_ranked_candidates(candidates):
    """Existing maximums, applied after numerical ranking, never quotas."""
    counts, selected = {}, []
    for row in sorted(candidates, key=lambda r: r['rank']):
        if row.get('RECOMMENDATION_STATUS') != 'ELIGIBLE' or quality_hold(row):
            continue
        metric = row['prop_type']
        if counts.get(metric, 0) >= 3:
            continue
        counts[metric] = counts.get(metric, 0)+1
        selected.append({**row, 'rank': len(selected)+1})
        if len(selected) == 10:
            break
    return selected
