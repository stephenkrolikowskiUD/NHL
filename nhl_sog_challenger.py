"""Prospective ice-time/shot-rate challenger. No production selection outputs."""
import json
import os
import time
from email.utils import parsedate_to_datetime
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from statistics import mean, pstdev

import requests
from nhl_research import number, normalized_name, season_rows, toi_minutes, workload_context, capture_pick_price, fresh_quote
from nhl_role_verification import read_rows, write_rows, instant, EASTERN
from nhl_sog_tracking import fetch_box, result_for

POLICY = 'nhl-sog-ice-shadow-v2-two-sided'
MODE = 'OBSERVATION_ONLY'
HISTORY = 'SOG_Ice_V2_Captures'
RESULTS = 'SOG_Ice_V2_Results'
SUMMARY = 'SOG_Ice_V2_Summary'
STATUS = 'SOG_Ice_V2_Status'
CACHE = 'SOG_Ice_V2_Final_Boxes'


def fetch_final_input(gid):
    """Bounded retry of transient HTTP/JSON failures; never synthesize a result."""
    for attempt in range(3):
        try:
            box = fetch_box(gid)
            if not isinstance(box, dict):
                raise ValueError('Box score response is not an object')
            return box
        except (requests.RequestException, ValueError) as error:
            if attempt == 2:
                raise
            response = getattr(error, 'response', None)
            code = getattr(response, 'status_code', None)
            if code and code not in (429, 500, 502, 503, 504):
                raise
            delay = 10 * 2**attempt if code == 429 else 2**attempt
            header = response.headers.get('Retry-After') if response is not None else None
            if header:
                try:
                    delay = max(delay, float(header))
                except ValueError:
                    try:
                        delay = max(delay, (parsedate_to_datetime(header)-datetime.now(timezone.utc)).total_seconds())
                    except (ValueError, TypeError):
                        pass
            if delay > 60:
                raise  # Do not retry sooner than a long server-requested cooldown.
            time.sleep(delay)


def quote_time(value):
    parsed = instant(value)
    if parsed:
        return parsed
    # Existing props use an explicitly named Eastern zone, not ISO timestamps.
    try:
        text, zone = str(value).rsplit(' ', 1)
        if zone not in ('EST', 'EDT'):
            return None
        parsed = datetime.strptime(text, '%Y-%m-%d %I:%M %p').replace(tzinfo=EASTERN)
        return parsed if parsed.tzname() == zone else None
    except ValueError:
        return None


def estimate(values, line, over, under, payout_odds, side='OVER'):
    implied = lambda o: abs(o)/(abs(o)+100) if o < 0 else 100/(o+100)
    wins, losses = sum(v > line for v in values), sum(v < line for v in values)
    n = wins+losses
    if n < 5:
        return None
    prior = implied(over)/(implied(over)+implied(under))
    probability = (wins+20*prior)/(n+20)
    if side == 'UNDER':
        probability = 1-probability
    payout = payout_odds/100 if payout_odds > 0 else 100/abs(payout_odds)
    return dict(probability=probability, ev=100*n/len(values)*(probability*payout-(1-probability)), games=n)


def decision(estimates):
    over, under = estimates['OVER']['ev'], estimates['UNDER']['ev']
    if max(over, under) <= 0:
        return 'PASS', 'Neither side has positive estimated return'
    if abs(over-under) <= 1e-9:
        return 'PASS', 'Equal side estimates; no directional preference'
    return ('OVER' if over > under else 'UNDER'), 'Highest positive estimated return; observation only'


def side_units(outcome, side, odds):
    if side == 'PASS' or outcome not in ('OVER', 'UNDER', 'PUSH'):
        return ''
    if outcome == 'PUSH':
        return 0
    return (odds/100 if odds > 0 else 100/abs(odds)) if outcome == side else -1


def snapshots(props, roster, logs, schedule, now, season, kind=2):
    day = now.astimezone(EASTERN).date().isoformat()
    output, skipped = [], defaultdict(int)
    for prop in props:
        if prop.get('METRIC') != 'SOG':
            continue
        people = [p for p in roster if normalized_name(p.get('player_name')) == normalized_name(prop.get('PLAYER_NAME'))
                  and p.get('player_type') != 'goalie']
        if len(people) != 1:
            skipped['IDENTITY'] += 1
            continue
        player = people[0]
        pid = str(player.get('id') or player.get('player_id') or '')
        team = player.get('team_abbr')
        games = [g for g in schedule if g.get('GAME_DATE') == day and team in (g.get('HOME'), g.get('AWAY'))]
        if not pid.isdigit() or len(games) != 1:
            skipped['IDENTITY_OR_GAME'] += 1
            continue
        game = games[0]; start = instant(game.get('COMMENCE_TIME')); quote = instant(prop.get('QUOTE_TIME'))
        if not start or now > start-timedelta(minutes=30) or not quote or not timedelta(0) <= now-quote <= timedelta(hours=2):
            skipped['TIMING'] += 1
            continue
        line, over, under = [number(prop.get(k)) for k in ('DK_LINE', 'OVER_ODDS', 'UNDER_ODDS')]
        if line is None or line < 0 or over is None or under is None or min(abs(over), abs(under)) < 100:
            skipped['MARKET'] += 1
            continue
        prices = {side: capture_pick_price(dict(player=player['player_name'], prop_type='SOG', line=line, lean=side),
                                          [prop], now.isoformat()) for side in ('OVER', 'UNDER')}
        if any(price.get('PRICE_STATUS') != 'CAPTURED' or not fresh_quote(price.get('QUOTE_TIME'), now)
               for price in prices.values()):
            skipped['PRICE'] += 1
            continue
        history = {}
        for log in season_rows(logs, season, kind):
            if str(log.get('player_id')) != pid or str(log.get('game_date', ''))[:10] >= day:
                continue
            date = str(log.get('game_date', ''))[:10]
            if date and number(log.get('SOG')) is not None:
                history.setdefault(date, log)
        workload = workload_context(logs, player, now, season, kind)
        since = workload.get('WORKLOAD_BASELINE_SINCE') if workload.get('WORKLOAD_STATUS') == 'STABLE' else ''
        base_rows = [r for d, r in history.items() if not since or d >= since]
        recent = [r for r in sorted(base_rows, key=lambda r: r['game_date'], reverse=True)
                  if r.get('team_abbr') == team and toi_minutes(r.get('TOI')) is not None
                  and toi_minutes(r.get('TOI')) > 0][:10]
        if len(recent) < 5:
            skipped['HISTORY'] += 1
            continue
        minutes = [toi_minutes(r['TOI']) for r in recent]
        expected = .5*mean(minutes[:3])+.5*mean(minutes)
        rate = sum(float(r['SOG']) for r in recent)/sum(minutes)
        scaled = [float(r['SOG'])/m*expected for r, m in zip(recent, minutes)]
        base = {side: estimate([float(r['SOG']) for r in base_rows], line, over, under, prices[side]['PICK_ODDS'], side)
                for side in prices}
        shadow = {side: estimate(scaled, line, over, under, prices[side]['PICK_ODDS'], side) for side in prices}
        if any(value is None for value in list(base.values())+list(shadow.values())):
            skipped['DECISIVE_SAMPLE'] += 1
            continue
        state = workload.get('WORKLOAD_STATUS', 'UNKNOWN')
        state = state if state in ('STABLE', 'CHANGING') else 'UNKNOWN'
        frozen = dict(player=player['player_name'], player_id=pid, team=team, date=day,
                      game_id=str(game['GAME_ID']), start=start.isoformat(), quote_at=quote.isoformat(),
                      line=line, prices=prices, reference_over_odds=over, reference_under_odds=under,
                      recent_min=mean(minutes[:3]),
                      expected_min=expected, min_spread=max(2., pstdev(minutes)), shot_rate=rate,
                      expected_sog=rate*expected, workload=state, workload_reason=workload.get('WORKLOAD_REASON', ''),
                      base=base, shadow=shadow, base_decision=decision(base)[0], shadow_decision=decision(shadow)[0],
                      base_reason=decision(base)[1], shadow_reason=decision(shadow)[1], history=recent)
        output.append(dict(POLICY=POLICY, MODE=MODE, DATE=day, CAPTURED_AT=now.isoformat(),
                           SAMPLE_KEY=str(game['GAME_ID'])+'|'+pid, INPUTS_JSON=json.dumps(frozen, sort_keys=True),
                           RECOMMENDATION_ALLOWED=False))
    return output, dict(skipped)


def capture(book, props, roster, logs, schedule, now, season, run_id, kind=2):
    existing = read_rows(book, HISTORY)
    incoming, skipped = snapshots(props, roster, logs, schedule, now, season, kind)
    cutoff = (now.astimezone(EASTERN).date()-timedelta(days=90)).isoformat()
    kept = {(r['RUN_ID'], r['SAMPLE_KEY']): r for r in existing if str(r.get('DATE', '')) >= cutoff}
    for row in sorted(incoming, key=lambda r: r['INPUTS_JSON']):
        kept.setdefault((run_id, row['SAMPLE_KEY']), dict(row, RUN_ID=run_id))
    if kept:
        rows = list(kept.values()); write_rows(book, HISTORY, rows, list(rows[0]))
    status = dict(MODE=MODE, POLICY=POLICY, CAPTURED_AT=now.isoformat(), RUN_ID=run_id,
                  NEW_ROWS=sum(k[0] == run_id for k in kept), SKIPPED=json.dumps(skipped), RECOMMENDATION_ALLOWED=False)
    write_rows(book, 'SOG_Ice_V2_Capture_Status', [status], list(status))


SETTLED_ACTUALS = {'PLAYED', 'ZERO_ICE_TIME'}
CACHEABLE_ACTUALS = SETTLED_ACTUALS | {'NOT_LISTED_UNKNOWN'}


def report(captures, now, fetch=fetch_final_input, final_boxes=None, refresh_cache=False):
    final_boxes = final_boxes if final_boxes is not None else {}
    selected = {}
    for row in sorted(captures, key=lambda r: r['CAPTURED_AT']):
        if row.get('POLICY') != POLICY or row.get('MODE') != MODE:
            continue
        p = json.loads(row['INPUTS_JSON']); stamp = instant(row['CAPTURED_AT'])
        start, quote = instant(p['start']), instant(p['quote_at'])
        if not stamp or not start or not quote or not quote <= stamp <= min(now, start-timedelta(minutes=30)):
            continue
        selected.setdefault(row['SAMPLE_KEY'], (row, p))
    results, boxes, fetch_errors = [], {}, {}
    cached_games = set()
    requests_made = 0
    rate_limited = False
    ordered = sorted(selected.values(), key=lambda pair: instant(pair[1]['start']))
    players = defaultdict(list)
    for _, p in ordered:
        if instant(p['start']) <= now:
            players[p['game_id']].append(p)
    # Evaluate each game as a unit: one player's complete line cannot certify
    # the rest of the roster, and a weaker refresh must not replace good data.
    for gid, group in players.items():
        cache = final_boxes.get(gid)
        prior = [result_for(p, cache['box'])['ACTUAL_STATUS'] for p in group] if cache else []
        if prior and all(s in CACHEABLE_ACTUALS for s in prior) and not refresh_cache:
            boxes[gid] = cache['box']
            cached_games.add(gid)
            continue
        if rate_limited or requests_made >= 24:
            fetch_errors[gid] = 'DEFERRED_RATE_LIMIT' if rate_limited else 'FETCH_LIMIT'
            continue
        try:
            if requests_made and fetch is fetch_final_input:
                time.sleep(2)
            requests_made += 1
            box = fetch(gid)
            if not isinstance(box, dict):
                fetch_errors[gid] = 'EMPTY_OR_INVALID_RESPONSE'
                continue
            boxes[gid] = box
            statuses = [result_for(p, box)['ACTUAL_STATUS'] for p in group]
            regressed = any(old in SETTLED_ACTUALS and new not in SETTLED_ACTUALS
                            for old, new in zip(prior, statuses))
            if regressed or not all(s in CACHEABLE_ACTUALS for s in statuses):
                if regressed or any(s != 'NOT_FINAL' for s in statuses):
                    fetch_errors[gid] = 'INCOMPLETE_OR_MISMATCHED_FINAL'
                if prior:
                    continue
            if any(s in SETTLED_ACTUALS for s in statuses):
                final_boxes[gid] = {'box': box, 'checked_at': now.isoformat()}
        except (requests.RequestException, ValueError) as error:
            code = getattr(getattr(error, 'response', None), 'status_code', None)
            fetch_errors[gid] = type(error).__name__ + (':'+str(code) if code else '')
            rate_limited = rate_limited or code == 429

    for row, p in ordered:
        gid = p['game_id']
        reused = gid in cached_games
        if instant(p['start']) > now:
            actual = dict(ACTUAL_STATUS='NOT_STARTED', FINAL_SOG='', FINAL_TOI_MIN='',
                          SHADOW_RESULT='PENDING', TOI_CHANGE_FROM_RECENT='')
        else:
            actual = result_for(p, boxes.get(gid))
            if (not reused and gid in final_boxes and actual['ACTUAL_STATUS'] in
                    {'UNAVAILABLE', 'SOG_UNAVAILABLE', 'MINUTES_UNAVAILABLE', 'NOT_LISTED_UNKNOWN',
                     'INCOMPLETE_BOXSCORE', 'NOT_FINAL'}):
                cached = result_for(p, final_boxes[gid]['box'])
                if cached['ACTUAL_STATUS'] in SETTLED_ACTUALS:
                    actual, reused = cached, True
        result = actual['SHADOW_RESULT']
        side_nets = {side: side_units(result, side, p['prices'][side]['PICK_ODDS']) for side in ('OVER', 'UNDER')}
        results.append(dict(MODE=MODE, POLICY=POLICY, SAMPLE_KEY=row['SAMPLE_KEY'], DATE=p['date'], PLAYER=p['player'],
                            GAME_ID=gid, CAPTURED_AT=row['CAPTURED_AT'], WORKLOAD=p['workload'],
                            WORKLOAD_REASON=p['workload_reason'], EXPECTED_MIN=p['expected_min'], EXPECTED_SOG=p['expected_sog'],
                            SHOTS_PER_MIN=p['shot_rate'], CAPTURED_LINE=p['line'],
                            OVER_ODDS=p['prices']['OVER']['PICK_ODDS'], UNDER_ODDS=p['prices']['UNDER']['PICK_ODDS'],
                            OVER_BOOK=p['prices']['OVER']['PICK_BOOK'], UNDER_BOOK=p['prices']['UNDER']['PICK_BOOK'],
                            QUOTE_AT=p['quote_at'],
                            BASE_OVER_PROB=p['base']['OVER']['probability'], BASE_UNDER_PROB=p['base']['UNDER']['probability'],
                            SHADOW_OVER_PROB=p['shadow']['OVER']['probability'], SHADOW_UNDER_PROB=p['shadow']['UNDER']['probability'],
                            BASE_OVER_EV=p['base']['OVER']['ev'], BASE_UNDER_EV=p['base']['UNDER']['ev'],
                            SHADOW_OVER_EV=p['shadow']['OVER']['ev'], SHADOW_UNDER_EV=p['shadow']['UNDER']['ev'],
                            BASE_DECISION=p['base_decision'], SHADOW_DECISION=p['shadow_decision'],
                            BASE_REASON=p['base_reason'], SHADOW_REASON=p['shadow_reason'],
                            BASE_NET_UNITS=side_nets.get(p['base_decision'], ''),
                            SHADOW_NET_UNITS=side_nets.get(p['shadow_decision'], ''),
                            OVER_NET_UNITS=side_nets['OVER'], UNDER_NET_UNITS=side_nets['UNDER'],
                            **actual, FETCH_ERROR=fetch_errors.get(gid, ''), FINAL_BOX_REUSED=reused,
                            ACTUAL_CHECKED_AT=final_boxes[gid]['checked_at'] if reused else now.isoformat(),
                            ACTUAL_SOURCE='https://api-web.nhle.com/v1/gamecenter/'+gid+'/boxscore',
                            CHECKED_AT=now.isoformat(), RECOMMENDATION_ALLOWED=False))
    summary = []
    for workload in ('ALL', 'STABLE', 'CHANGING', 'UNKNOWN'):
        for model in ('BASE', 'SHADOW'):
            for side in ('SELECTED', 'OVER', 'UNDER', 'PASS'):
                group = [r for r in results if (workload == 'ALL' or r['WORKLOAD'] == workload)
                         and (r[model+'_DECISION'] != 'PASS' if side == 'SELECTED' else r[model+'_DECISION'] == side)]
                observed = [r for r in group if r['OVER_NET_UNITS'] != '']
                settled = [r for r in observed if r[model+'_NET_UNITS'] != '']; n = len(settled)
                summary.append(dict(MODE=MODE, POLICY=POLICY, WORKLOAD=workload, GROUP=model+'_'+side,
                                    TRACKED=len(group), OBSERVED=len(observed), SETTLED=n,
                                    PENDING_OR_UNRESOLVED=len(group)-len(observed), SLATES=len({r['DATE'] for r in observed}),
                                    NET_UNITS=sum(r[model+'_NET_UNITS'] for r in settled) if side != 'PASS' else '',
                                    ROI_PCT=100*sum(r[model+'_NET_UNITS'] for r in settled)/n if n else '',
                                    TOI_MAE=mean(abs(float(r['FINAL_TOI_MIN'])-r['EXPECTED_MIN']) for r in observed) if observed else '',
                                    SOG_MAE=mean(abs(float(r['FINAL_SOG'])-r['EXPECTED_SOG']) for r in observed) if observed else '',
                                    RECOMMENDATION_ALLOWED=False))
    return results, summary


def main():
    import gspread
    from google.oauth2.service_account import Credentials
    credentials = Credentials.from_service_account_info(json.loads(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON']),
        scopes=['https://www.googleapis.com/auth/spreadsheets'])
    book = gspread.authorize(credentials).open_by_key('1OpER7aRmMFWyxMONdg_LqiyQ47cA3dWRSR8UEQH8FIM')
    now = datetime.now(timezone.utc)
    status = dict(MODE=MODE, POLICY=POLICY, CHECKED_AT=now.isoformat(), STATUS='BUILDING', RECOMMENDATION_ALLOWED=False)
    write_rows(book, STATUS, [status], list(status))
    try:
        final_boxes = {str(r['GAME_ID']): {'box': json.loads(r['BOX_JSON']), 'checked_at': r['CHECKED_AT']}
                       for r in read_rows(book, CACHE)}
        results, summary = report(read_rows(book, HISTORY), now, final_boxes=final_boxes,
                                  refresh_cache=os.getenv('NHL_SOG_REFRESH_FINALS', '') == '1')
        if final_boxes:
            cache_rows = [dict(GAME_ID=gid, CHECKED_AT=value['checked_at'], BOX_JSON=json.dumps(value['box']),
                               MODE=MODE, RECOMMENDATION_ALLOWED=False) for gid, value in final_boxes.items()]
            write_rows(book, CACHE, cache_rows, list(cache_rows[0]))
        write_rows(book, RESULTS, results, list(results[0]) if results else ['MODE', 'POLICY', 'SAMPLE_KEY'])
        write_rows(book, SUMMARY, summary, list(summary[0]))
        failed = sum(bool(r['FETCH_ERROR']) for r in results)
        status.update(STATUS=('DEGRADED' if failed else 'READY') if results else 'WAITING_FOR_CAPTURES',
                      FETCH_ERROR_ROWS=failed, FINAL_ROWS=sum(r['ACTUAL_STATUS']=='PLAYED' for r in results),
                      REUSED_FINAL_ROWS=sum(r['FINAL_BOX_REUSED'] for r in results),
                      NOT_STARTED_ROWS=sum(r['ACTUAL_STATUS']=='NOT_STARTED' for r in results))
    except Exception:
        status['STATUS'] = 'FAILED'
        write_rows(book, STATUS, [status], list(status))
        raise
    write_rows(book, STATUS, [status], list(status))


if __name__ == '__main__':
    main()
