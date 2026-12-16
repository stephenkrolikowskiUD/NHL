"""Forward-only comparison of the published NHL board, prior checks and holds."""
from collections import Counter, defaultdict
import time

import requests

from grading_evidence import name_key
from nhl_research import LIVE_POLICY, fresh_quote, number, settled_units
from nhl_role_verification import EASTERN, read_rows, write_rows
from role_history import instant


POLICY = 'nhl-quality-comparison-v1'
CAPTURES = 'Quality_Captures'
RESULTS = 'Quality_Results'
SUMMARY = 'Quality_Summary'
ARMS = ('PUBLISHED', 'PRIOR_RULES', 'HELD')
FIELDS = ('KEY', 'POLICY', 'GROUP', 'DATE', 'RUN_ID', 'CAPTURED_AT', 'GAME_ID',
          'COMMENCE_TIME', 'PLAYER_ID', 'player', 'team', 'prop_type', 'lean', 'line',
          'PICK_BOOK', 'PICK_ODDS', 'QUOTE_TIME', 'REFERENCE_QUOTE_TIME', 'BOARD_RANK',
          'QUALITY_HOLD', 'WORKLOAD_STATUS', 'WORKLOAD_REASON', 'SELECTION_POLICY')


class StudyRequests:
    """Only for cache misses after normal grading. Defer excess work to the next run."""

    def __init__(self, limit=48):
        self.remaining = limit
        self.last_request = None

    def get(self, url, **kwargs):
        if self.remaining <= 0:
            raise RuntimeError('Study request deferred')
        if self.last_request is not None:
            time.sleep(max(0, 1 - (time.monotonic() - self.last_request)))
        self.last_request = time.monotonic()
        self.remaining -= 1
        response = requests.get(url, **kwargs)
        if response.status_code == 429:
            self.remaining = 0
        return response


def prior_board(candidates):
    # Freeze the previous caps here. Never relax identity, quote or game checks.
    counts, selected = Counter(), []
    for row in sorted(candidates, key=lambda p: p['rank']):
        if row['lean'] == 'UNDER' and row['WORKLOAD_STATUS'] != 'STABLE':
            continue
        market = row['prop_type']
        if counts[market] < 3:
            counts[market] += 1
            selected.append(dict(row, rank=len(selected) + 1))
            if len(selected) == 10:
                break
    return selected


def sample_key(row):
    return '|'.join(str(row[k]) for k in ('GROUP', 'GAME_ID', 'PLAYER_ID', 'prop_type', 'lean'))


def valid(row, now):
    stamp, start = instant(row['CAPTURED_AT']), instant(row['COMMENCE_TIME'])
    return (stamp and start and stamp <= now and stamp < start
            and stamp.astimezone(EASTERN).date().isoformat() == str(row['DATE'])
            and row['POLICY'] == POLICY and row['SELECTION_POLICY'] == LIVE_POLICY
            and row['GROUP'] in ARMS and row['KEY'] == sample_key(row)
            and row['lean'] in ('OVER', 'UNDER') and number(row['line']) is not None
            and str(row['GAME_ID']).isdigit() and str(row['PLAYER_ID']).isdigit()
            and settled_units('YES', row['PICK_ODDS'], row['PICK_BOOK']) is not None
            and all(fresh_quote(row[k], stamp) for k in ('QUOTE_TIME', 'REFERENCE_QUOTE_TIME')))


def snapshots(candidates, published, schedule, roster, now, run_id):
    """Called only after the engine has read the complete published board back."""
    day = now.astimezone(EASTERN).date().isoformat()
    players, games = defaultdict(list), defaultdict(list)
    for player in roster:
        players[name_key(player['player_name'])].append(player)
    for game in schedule:
        if game['GAME_DATE'] == day:
            for team in (game['HOME'], game['AWAY']):
                games[team].append(game)
    held = [r for r in candidates if r['RECOMMENDATION_STATUS'] == 'RESEARCH_ONLY']
    rows = []
    for group, picks in zip(ARMS, (published, prior_board(candidates), held)):
        for pick in picks:
            team = pick['team']
            player, = players[name_key(pick['player'])]
            game, = games[team]
            start = instant(game['COMMENCE_TIME'])
            if (not start or player['team_abbr'] != team or
                    instant(player['COMMENCE_TIME']) != start):
                raise ValueError('Unverified quality study identity or start')
            if group == 'PUBLISHED' and (pick['RUN_ID'] != run_id or
                                         instant(pick['COMMENCE_TIME']) != start):
                raise ValueError('Published board does not match the study run')
            if start <= now or not all(fresh_quote(pick[k], now)
                                       for k in ('QUOTE_TIME', 'REFERENCE_QUOTE_TIME')):
                continue
            row = {k: pick.get(k, '') for k in FIELDS}
            row.update(POLICY=POLICY, GROUP=group, DATE=day, RUN_ID=run_id,
                       GAME_ID=str(game['GAME_ID']), PLAYER_ID=str(player['player_id']),
                       CAPTURED_AT=now.isoformat(), COMMENCE_TIME=start.isoformat(),
                       BOARD_RANK='' if group == 'HELD' else pick['rank'])
            row['KEY'] = sample_key(row)
            if not valid(row, now):
                raise ValueError('Invalid quality study input')
            rows.append(row)
    return rows


def capture(book, candidates, published, schedule, roster, now, run_id):
    import gspread
    rows = snapshots(candidates, published, schedule, roster, now, run_id)
    try:
        sheet = book.worksheet(CAPTURES)
    except gspread.exceptions.WorksheetNotFound:
        sheet = book.add_worksheet(title=CAPTURES, rows=100, cols=len(FIELDS))
        sheet.update(range_name='A1', values=[list(FIELDS)], value_input_option='RAW')
    if sheet.row_values(1) != list(FIELDS):
        raise ValueError('Unexpected quality capture headers')
    # Engine and grader share the workflow writer lock. Never replace an earlier
    # price on a rerun, even if a player moves from held to published later.
    seen = set(sheet.col_values(1))
    new = []
    for row in rows:
        if row['KEY'] not in seen:
            new.append([row[k] for k in FIELDS])
            seen.add(row['KEY'])
    if new:
        sheet.append_rows(new, value_input_option='RAW')
    print(f'NHL quality study: {dict(Counter(r["GROUP"] for r in rows))}; {len(new)} new records')


def settle(captures, previous, now, official_stats, grade_pick):
    """Reuse verified actuals, not another arm's grade, line or payout."""
    unique = {}
    for r in captures:
        if not valid(r, now):
            raise ValueError('Invalid or late quality capture')
        unique.setdefault(r['KEY'], r)
    if any(r['KEY'] not in unique for r in previous):
        raise ValueError('Incomplete quality history; keeping previous report')

    def stat_key(r):
        return (str(r['GAME_ID']), str(r['PLAYER_ID']), r['team'], r['COMMENCE_TIME'], r['prop_type'])

    actuals = {}
    for r in previous:
        if r['HIT'] in ('YES', 'NO', 'PUSH') and number(r['ACTUAL_STAT']) is not None:
            actuals[stat_key(r)] = number(r['ACTUAL_STAT'])
    boards = defaultdict(set)
    for r in unique.values():
        if r['GROUP'] != 'HELD':
            boards[r['KEY'].split('|', 1)[1]].add(r['GROUP'])

    requests_budget = StudyRequests()
    results = []
    for r in sorted(unique.values(), key=lambda row: row['DATE'], reverse=True):
        key = stat_key(r)
        if key not in actuals and instant(r['COMMENCE_TIME']) <= now:
            stats = official_stats(r, study_get=requests_budget.get) or {}
            actuals[key] = 'DNP' if stats.get('_confirmed_dnp') else number(stats.get(r['prop_type']))
        actual = actuals.get(key)
        hit = 'PENDING'
        if actual == 'DNP':
            hit = 'DNP'
        elif actual is not None:
            hit, _ = grade_pick(actual, number(r['line']), r['lean'])
        units = settled_units(hit, r['PICK_ODDS'], r['PICK_BOOK'])
        detail = {k: r[k] for k in ('DATE', 'GROUP', 'player', 'team', 'prop_type', 'lean',
                                    'line', 'PICK_BOOK', 'PICK_ODDS', 'QUALITY_HOLD', 'BOARD_RANK',
                                    'CAPTURED_AT', 'GAME_ID', 'PLAYER_ID', 'COMMENCE_TIME', 'RUN_ID', 'KEY')}
        # Classify by first selections across all runs, not the last refresh.
        membership = boards[r['KEY'].split('|', 1)[1]]
        impact = ('BOTH_BOARDS' if len(membership) == 2 else
                  'ADDED' if 'PUBLISHED' in membership else
                  'REMOVED' if 'PRIOR_RULES' in membership else 'OFF_BOTH')
        detail.update(IMPACT=impact, HIT=hit, ACTUAL_STAT='' if actual is None else actual,
                      NET_UNITS='' if units is None else units)
        results.append(detail)
    return results


def metrics(rows):
    counts = Counter(r['HIT'] for r in rows)
    decisions = counts['YES'] + counts['NO']
    settled = decisions + counts['PUSH']
    net = sum(r['NET_UNITS'] for r in rows if r['NET_UNITS'] != '')
    return dict(SETTLED=settled, NET_UNITS=net, ROI_PCT=100*net/settled if settled else '',
                HIT_PCT=100*counts['YES']/decisions if decisions else '',
                WINS=counts['YES'], LOSSES=counts['NO'], PUSHES=counts['PUSH'],
                DNP=counts['DNP'], PENDING=counts['PENDING'])


def summarize(results, now):
    days, markets, reasons, impacts = (defaultdict(list) for _ in range(4))
    for r in results:
        days[r['DATE']].append(r)
        impacts[r['IMPACT']].append(r)
        markets[r['prop_type'] + ' ' + r['lean']].append(r)
        if r['QUALITY_HOLD']:
            reasons[r['QUALITY_HOLD']].append(r)
    # A held candidate that never made either capped board cannot delay a pair.
    today = now.astimezone(EASTERN).date().isoformat()
    complete = {day for day, group in days.items() if day < today
                and any(r['GROUP'] != 'HELD' for r in group)
                and not any(r['HIT'] == 'PENDING' and r['GROUP'] != 'HELD' for r in group)}

    def summary(scope, label, rows):
        groups = {arm: [r for r in rows if r['GROUP'] == arm] for arm in ARMS}
        current, prior, held = [metrics(groups[arm]) for arm in ARMS]
        net_delta, roi_delta = '', ''
        if scope == 'COMPLETE_SLATES' or (scope == 'SLATE' and label in complete):
            if rows:
                net_delta = current['NET_UNITS'] - prior['NET_UNITS']
            if current['SETTLED'] and prior['SETTLED']:
                roi_delta = current['ROI_PCT'] - prior['ROI_PCT']
        out = dict(SCOPE=scope, BREAKDOWN=label, SLATES=len({r['DATE'] for r in rows}),
                   NET_DELTA_UNITS=net_delta, ROI_DELTA_PP=roi_delta)
        for arm, values in zip(ARMS, (current, prior, held)):
            out.update({arm + '_' + k: v for k, v in values.items()})
        out.update(CHECKED_AT=now.isoformat(), POLICY=POLICY, MODE='OBSERVATION_ONLY')
        return out

    paired = [r for r in results if r['DATE'] in complete]
    rows = [summary('COMPLETE_SLATES', 'Published minus prior rules', paired),
            summary('ALL', 'Includes pending', results)]
    for scope, groups in [('IMPACT', impacts), ('SLATE', days), ('MARKET_SIDE', markets), ('HOLD_REASON', reasons)]:
        rows.extend(summary(scope, k, groups[k]) for k in sorted(groups, reverse=scope == 'SLATE'))
    return rows


def grade(book, now, official_stats, grade_pick):
    captures = read_rows(book, CAPTURES)
    previous = read_rows(book, RESULTS)
    if not captures and not previous:
        print('NHL quality study: waiting for a pregame engine run')
        return
    results = settle(captures, previous, now, official_stats, grade_pick)
    summary = summarize(results, now)
    write_rows(book, RESULTS, results, list(results[0]))
    write_rows(book, SUMMARY, summary, list(summary[0]))
    print(f'NHL quality study: {len(results)} observations, {summary[0]["SLATES"]} complete slates')
