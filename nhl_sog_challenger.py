"""Prospective ice-time/shot-rate challenger. No production selection outputs."""
import json
import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from statistics import mean, pstdev

import requests
from nhl_research import number, normalized_name, season_rows, toi_minutes, workload_context, capture_pick_price
from nhl_role_verification import read_rows, write_rows, instant, EASTERN
from nhl_sog_tracking import fetch_box, result_for

POLICY = 'nhl-sog-ice-shadow-v1'
MODE = 'OBSERVATION_ONLY'
HISTORY = 'SOG_Ice_Captures'
RESULTS = 'SOG_Ice_Results'
SUMMARY = 'SOG_Ice_Summary'
STATUS = 'SOG_Ice_Status'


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


def estimate(values, line, over, under, payout_odds):
    implied = lambda o: abs(o)/(abs(o)+100) if o < 0 else 100/(o+100)
    wins, losses = sum(v > line for v in values), sum(v < line for v in values)
    n = wins+losses
    if n < 5:
        return None
    prior = implied(over)/(implied(over)+implied(under))
    probability = (wins+20*prior)/(n+20)
    payout = payout_odds/100 if payout_odds > 0 else 100/abs(payout_odds)
    return dict(probability=probability, ev=100*n/len(values)*(probability*payout-(1-probability)), games=n)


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
        game = games[0]; start = instant(game.get('COMMENCE_TIME')); quote = quote_time(prop.get('LAST_UPDATED'))
        if not start or now > start-timedelta(minutes=30) or not quote or not timedelta(0) <= now-quote <= timedelta(hours=2):
            skipped['TIMING'] += 1
            continue
        line, over, under = [number(prop.get(k)) for k in ('DK_LINE', 'OVER_ODDS', 'UNDER_ODDS')]
        if line is None or line < 0 or over is None or under is None or min(abs(over), abs(under)) < 100:
            skipped['MARKET'] += 1
            continue
        price = capture_pick_price(dict(player=player['player_name'], prop_type='SOG', line=line, lean='OVER'), [prop], quote.isoformat())
        if price.get('PRICE_STATUS') != 'CAPTURED':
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
        base = estimate([float(r['SOG']) for r in base_rows], line, over, under, price['PICK_ODDS'])
        shadow = estimate(scaled, line, over, under, price['PICK_ODDS'])
        if base is None or shadow is None:
            skipped['DECISIVE_SAMPLE'] += 1
            continue
        state = workload.get('WORKLOAD_STATUS', 'UNKNOWN')
        state = state if state in ('STABLE', 'CHANGING') else 'UNKNOWN'
        frozen = dict(player=player['player_name'], player_id=pid, team=team, date=day,
                      game_id=str(game['GAME_ID']), start=start.isoformat(), quote_at=quote.isoformat(),
                      line=line, odds=price['PICK_ODDS'], book=price['PICK_BOOK'], recent_min=mean(minutes[:3]),
                      expected_min=expected, min_spread=max(2., pstdev(minutes)), shot_rate=rate,
                      expected_sog=rate*expected, workload=state, workload_reason=workload.get('WORKLOAD_REASON', ''),
                      base=base, shadow=shadow, history=recent)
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
    write_rows(book, 'SOG_Ice_Capture_Status', [status], list(status))


def report(captures, now, fetch=fetch_box):
    selected = {}
    for row in sorted(captures, key=lambda r: r['CAPTURED_AT']):
        if row.get('POLICY') != POLICY or row.get('MODE') != MODE:
            continue
        p = json.loads(row['INPUTS_JSON']); stamp = instant(row['CAPTURED_AT'])
        start, quote = instant(p['start']), instant(p['quote_at'])
        if not stamp or not start or not quote or not quote <= stamp <= min(now, start-timedelta(minutes=30)):
            continue
        selected.setdefault(row['SAMPLE_KEY'], (row, p))
    results, boxes = [], {}
    for row, p in selected.values():
        gid = p['game_id']
        if instant(p['start']) <= now and gid not in boxes:
            try:
                boxes[gid] = fetch(gid) if len(boxes) < 64 else None
            except (requests.RequestException, ValueError):
                boxes[gid] = None
        actual = result_for(p, boxes.get(gid))
        result = actual['SHADOW_RESULT']
        net = (p['odds']/100 if p['odds'] > 0 else 100/abs(p['odds'])) if result == 'OVER' else -1 if result == 'UNDER' else 0 if result == 'PUSH' else ''
        results.append(dict(MODE=MODE, POLICY=POLICY, SAMPLE_KEY=row['SAMPLE_KEY'], DATE=p['date'], PLAYER=p['player'],
                            GAME_ID=gid, CAPTURED_AT=row['CAPTURED_AT'], WORKLOAD=p['workload'],
                            WORKLOAD_REASON=p['workload_reason'], EXPECTED_MIN=p['expected_min'], EXPECTED_SOG=p['expected_sog'],
                            SHOTS_PER_MIN=p['shot_rate'], CAPTURED_LINE=p['line'], CAPTURED_ODDS=p['odds'], BOOK=p['book'],
                            BASE_PROB=p['base']['probability'], SHADOW_PROB=p['shadow']['probability'],
                            BASE_ELIGIBLE=p['base']['ev'] > 0, SHADOW_ELIGIBLE=p['shadow']['ev'] > 0,
                            **actual, NET_UNITS=net, CHECKED_AT=now.isoformat(), RECOMMENDATION_ALLOWED=False))
    summary = []
    for workload in ('ALL', 'STABLE', 'CHANGING', 'UNKNOWN'):
        for label, field in [('ALL_TRACKED', None), ('BASE_OVER', 'BASE_ELIGIBLE'), ('SHADOW_OVER', 'SHADOW_ELIGIBLE')]:
            group = [r for r in results if (workload == 'ALL' or r['WORKLOAD'] == workload) and (field is None or r[field])]
            settled = [r for r in group if r['NET_UNITS'] != '']; n = len(settled)
            summary.append(dict(MODE=MODE, POLICY=POLICY, WORKLOAD=workload, GROUP=label, TRACKED=len(group), SETTLED=n,
                                PENDING_OR_UNRESOLVED=len(group)-n, SLATES=len({r['DATE'] for r in settled}),
                                NET_UNITS=sum(r['NET_UNITS'] for r in settled),
                                ROI_PCT=100*sum(r['NET_UNITS'] for r in settled)/n if n else '',
                                TOI_MAE=mean(abs(float(r['FINAL_TOI_MIN'])-r['EXPECTED_MIN']) for r in settled) if n else '',
                                SOG_MAE=mean(abs(float(r['FINAL_SOG'])-r['EXPECTED_SOG']) for r in settled) if n else '',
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
        results, summary = report(read_rows(book, HISTORY), now)
        write_rows(book, RESULTS, results, list(results[0]) if results else ['MODE', 'POLICY', 'SAMPLE_KEY'])
        write_rows(book, SUMMARY, summary, list(summary[0]))
        status['STATUS'] = 'READY' if results else 'WAITING_FOR_CAPTURES'
    except Exception:
        status['STATUS'] = 'FAILED'
        write_rows(book, STATUS, [status], list(status))
        raise
    write_rows(book, STATUS, [status], list(status))


if __name__ == '__main__':
    main()
