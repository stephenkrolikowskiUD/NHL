"""NHL.com lineup observations. Deliberately has no recommendation output."""
import argparse
import hashlib
import json
import re
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

import requests
from role_history import instant, norm

INDEX = 'https://www.nhl.com/news/topic/game-previews/'
MODE = 'OBSERVATION_ONLY'
SCHEMA = 'nhl-free-role-observations-v1'
TEAM_LABELS = {
    'Ducks':'ANA', 'Bruins':'BOS', 'Sabres':'BUF', 'Flames':'CGY', 'Hurricanes':'CAR',
    'Blackhawks':'CHI', 'Avalanche':'COL', 'Blue Jackets':'CBJ', 'Stars':'DAL',
    'Red Wings':'DET', 'Oilers':'EDM', 'Panthers':'FLA', 'Kings':'LAK', 'Wild':'MIN',
    'Canadiens':'MTL', 'Predators':'NSH', 'Devils':'NJD', 'Islanders':'NYI',
    'Rangers':'NYR', 'Senators':'OTT', 'Flyers':'PHI', 'Penguins':'PIT',
    'Sharks':'SJS', 'Kraken':'SEA', 'Blues':'STL', 'Lightning':'TBL',
    'Maple Leafs':'TOR', 'Mammoth':'UTA', 'Canucks':'VAN', 'Golden Knights':'VGK',
    'Capitals':'WSH', 'Jets':'WPG',
}
TEAM_BY_LABEL = {norm(k): v for k, v in TEAM_LABELS.items()}
OBS_COLUMNS = ['MODE', 'DATE', 'GAME_ID', 'TEAM', 'PLAYER_NAME', 'PLAYER_ID',
               'MATCH_STATUS', 'OBSERVED_ROLE', 'PP_UNIT', 'AVAILABILITY',
               'CONFIDENCE', 'SOURCE', 'SOURCE_PUBLISHED_AT', 'SOURCE_UPDATED_AT',
               'OBSERVED_AT', 'GAME_START', 'COLLECTED_BEFORE_START', 'CONTENT_HASH',
               'ROLE_VERIFIED', 'CONTEXT_VERIFIED', 'RECOMMENDATION_ALLOWED', 'NOTES']
COVERAGE_COLUMNS = ['MODE', 'DATE', 'GAME_ID', 'TEAM', 'STATUS', 'ROSTER_PLAYERS',
                    'LISTED_PLAYERS', 'MATCHED_PLAYERS', 'UNMATCHED_PLAYERS',
                    'PROJECTED_SKATERS', 'LISTED_GOALIES', 'PP_ASSIGNMENTS',
                    'SCRATCHED_LIST_PRESENT', 'INJURED_LIST_PRESENT', 'SOURCE',
                    'SOURCE_UPDATED_AT', 'OBSERVED_AT', 'COLLECTED_BEFORE_START', 'NOTES']


class ReportHTML(HTMLParser):
    """Use article paragraphs, not descriptions, navigation or related stories."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.links, self.paragraphs, self.metadata = [], [], [], []
        self.canonical, self.buffer, self.capture, self.script = '', [], None, None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'a' and attrs.get('href'):
            self.links.append(attrs['href'])
        if tag == 'link' and attrs.get('rel') == 'canonical':
            self.canonical = attrs.get('href', '')
        if tag == 'script' and attrs.get('type') == 'application/ld+json':
            self.script = []
        inside = any(body for _, body in self.stack) or 'nhl-c-article__body' in attrs.get('class', '').split()
        if inside and tag in {'p', 'h2', 'h3', 'h4'}:
            self.capture, self.buffer = tag, []
        if tag == 'br' and self.capture:
            self.buffer.append('\n')
        if tag not in {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}:
            self.stack.append((tag, inside))

    def handle_data(self, data):
        if self.script is not None:
            self.script.append(data)
        elif self.capture:
            self.buffer.append(data)

    def handle_endtag(self, tag):
        if tag == 'script' and self.script is not None:
            try:
                value = json.loads(''.join(self.script))
                self.metadata.extend(value if isinstance(value, list) else [value])
            except ValueError:
                pass
            self.script = None
        if tag == self.capture:
            self.paragraphs.extend(' '.join(p.split()) for p in ''.join(self.buffer).splitlines() if p.strip())
            self.capture, self.buffer = None, []
        for i in range(len(self.stack)-1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break


def official_url(url):
    parts = urlsplit(url)
    return parts.scheme == 'https' and parts.netloc == 'www.nhl.com' and not parts.query and not parts.fragment


def report_urls(html, day):
    d = date.fromisoformat(day)
    suffix = f'-game-preview-{d.strftime("%B").lower()}-{d.day}-{d.year}'
    parser = ReportHTML()
    parser.feed(html)
    return sorted({urljoin(INDEX, link) for link in parser.links
                   if official_url(urljoin(INDEX, link))
                   and urlsplit(urljoin(INDEX, link)).path.startswith('/news/')
                   and urlsplit(urljoin(INDEX, link)).path.rstrip('/').endswith(suffix)})[:16]


def read_page(url, get):
    if not official_url(url):
        raise ValueError('Non-official URL')
    response = get(url, timeout=(5, 10), allow_redirects=False)
    if response.status_code != 200:
        raise ValueError('HTTP '+str(response.status_code))
    # NHL declares UTF-8 in the document; some responses omit it in HTTP headers.
    response.encoding = 'utf-8'
    html = response.text
    if len(html) > 2_000_000 or 'nhl.com' not in html.lower():
        raise ValueError('Unexpected page')
    return html


def heading_team(text):
    match = re.fullmatch(r'(.+?) projected lineup', text, flags=re.I)
    return TEAM_BY_LABEL.get(norm(match.group(1))) if match else None


def split_people(text):
    """Drop parenthesized injury detail; preserve hyphens/apostrophes in names."""
    separated = re.sub(r'\)\s+(?=[A-Z])', '), ', text)
    clean = re.sub(r'\([^)]*\)', '', separated).strip()
    if clean.lower().rstrip('.') in {'none', 'none reported'}:
        return []
    return [part.strip() for part in clean.split(',') if part.strip()]


# Reviewed against official NHL season rosters; never expand nicknames globally.
NAME_ALIASES = {
    '8483512': ('Matt Savoie', 'Matthew Savoie'),
    '8478470': ('Samuel Montembeault', 'Sam Montembeault'),
    '8479372': ('Josh Mahura', 'Joshua Mahura'),
    '8484221': ('Calum Ritchie', 'Cal Ritchie'),
    '8482516': ('Matthew Kessel', 'Matt Kessel'),
}


def identity_candidates(roster, team, name, role):
    found = []
    for player in roster:
        if player.get('team_abbr') != team:
            continue
        pid = str(player.get('id') or player.get('player_id') or '')
        names = {norm(player.get('player_name'))}
        aliases = NAME_ALIASES.get(pid, ())
        if names.intersection(norm(alias) for alias in aliases):
            names.update(norm(alias) for alias in aliases)
        if norm(name) in names:
            found.append(player)
    if len(found) > 1 and role:
        positions = {'D'} if role.startswith('D') else {'C', 'L', 'R', 'LW', 'RW', 'F'} if role.startswith('F') else {'G'}
        # Position can distinguish namesakes only when every candidate has one.
        if all(p.get('position') for p in found):
            found = [p for p in found if p['position'] in positions]
    return found


def parse_report(html, source, day, now, schedule, roster):
    if source not in report_urls('<a href="'+source+'">report</a>', day):
        raise ValueError('Report URL does not match requested day')
    parser = ReportHTML()
    parser.feed(html)
    if parser.canonical and parser.canonical.rstrip('/') != source.rstrip('/'):
        raise ValueError('Canonical URL mismatch')
    articles = [m for m in parser.metadata if isinstance(m, dict) and m.get('@type') == 'NewsArticle']
    if len(articles) != 1:
        raise ValueError('Missing or ambiguous article metadata')
    article = articles[0]
    published, modified = instant(article.get('datePublished')), instant(article.get('dateModified'))
    if (published and published > now) or (modified and modified > now):
        raise ValueError('Future source timestamp')
    if published and modified and modified < published:
        raise ValueError('Conflicting source timestamps')
    stamp = modified or published
    fresh = bool(stamp and 0 <= (now-stamp).total_seconds() <= 36*3600)
    sections, active = {}, None
    for paragraph in parser.paragraphs:
        team = heading_team(paragraph)
        if team:
            if team in sections:
                raise ValueError('Duplicate team section')
            sections[team], active = [], team
        elif paragraph.lower() == 'status report':
            active = None
        elif active:
            sections[active].append(paragraph)
    games = [g for g in schedule if str(g.get('GAME_DATE')) == day
             and {g.get('HOME'), g.get('AWAY')} == set(sections)]
    if len(sections) != 2 or len(games) != 1:
        raise ValueError('Report does not match one scheduled matchup')
    game = games[0]
    start = instant(game.get('COMMENCE_TIME'))
    if not start or start.astimezone(ZoneInfo('America/New_York')).date().isoformat() != day:
        raise ValueError('Missing or mismatched game start')
    before_start = now < start
    digest = hashlib.sha256('\n'.join(parser.paragraphs).encode()).hexdigest()
    identities = defaultdict(list)
    for p in roster:
        identities[(p.get('team_abbr'), norm(p.get('player_name')))].append(p)
    observations, coverage = [], []
    for team, paragraphs in sections.items():
        listed, pp, notes = [], {}, []
        forwards = defense = 0
        injured_seen = scratched_seen = False
        pp_mode = None
        for paragraph in paragraphs:
            if paragraph.lower().startswith(('scratched:', 'injured:', 'suspended:')):
                kind, value = paragraph.split(':', 1)
                injured_seen |= kind.lower() == 'injured'
                scratched_seen |= kind.lower() == 'scratched'
                listed.extend((name, '', {'injured':'INJURED_LISTED', 'scratched':'SCRATCHED',
                                         'suspended':'SUSPENDED_LISTED'}[kind.lower()])
                              for name in split_people(value))
                pp_mode = None
                continue
            pp_heading = re.fullmatch(r'(?:power[- ]play (?:unit )?([12])|PP([12])):?', paragraph, re.I)
            if pp_heading:
                pp_mode = pp_heading.group(1) or pp_heading.group(2)
                continue
            parts = [p.strip() for p in re.split(r'\s+(?:--|\u2013|\u2014)\s+', paragraph)]
            if pp_mode:
                if len(parts) == 1:
                    parts = split_people(paragraph)
                if len(parts) == 5:
                    for name in parts:
                        pp.setdefault(norm(name), set()).add(pp_mode)
                else:
                    notes.append('Unrecognized explicit PP unit')
                pp_mode = None
            elif len(parts) == 3 and defense == 0:
                forwards += 1
                listed.extend((name, 'F'+str(forwards), 'PROJECTED_ACTIVE') for name in parts)
            elif len(parts) == 2:
                defense += 1
                listed.extend((name, 'D'+str(defense), 'PROJECTED_ACTIVE') for name in parts)
            elif len(parts) == 1 and forwards == 4 and defense == 3 and len(paragraph.split()) <= 5 and ':' not in paragraph:
                listed.append((paragraph, 'GOALIE_LISTED', 'PROJECTED_ACTIVE'))
            else:
                notes.append('Unrecognized lineup text')
        if forwards != 4 or defense != 3:
            notes.append('Nonstandard or incomplete skater grouping')
        if not injured_seen or not scratched_seen:
            notes.append('Missing injury or scratch section; not assumed empty')
        counts = defaultdict(int)
        for name, _, _ in listed:
            counts[norm(name)] += 1
        team_rows = []
        for name, role, availability in listed:
            found = identity_candidates(roster, team, name, role)
            unique = len(found) == 1 and bool(found[0].get('id') or found[0].get('player_id'))
            match = 'MATCHED' if unique else ('AMBIGUOUS' if len(found) > 1 else 'UNMATCHED')
            issues = []
            same_name_ids = {str(p.get('id') or p.get('player_id') or '')
                             for p in identities[(team, norm(name))]}
            if counts[norm(name)] > 1 and len(same_name_ids) <= 1:
                match = 'CONFLICT'
                issues.append('Player appears in conflicting or repeated sections')
            if unique and norm(name) != norm(found[0].get('player_name')):
                issues.append('Reviewed NHL ID-bound name alias')
            if unique and len(identities[(team, norm(name))]) > 1:
                issues.append('Namesake resolved by roster position')
            if match != 'MATCHED':
                issues.append('Identity needs review; no fuzzy match applied')
            units = pp.get(norm(name), set())
            if len(units) > 1:
                issues.append('Conflicting PP units')
            unit = next(iter(units)) if len(units) == 1 else ''
            if not unit and role.startswith(('F', 'D')):
                issues.append('PP assignment not reported')
            if role == 'GOALIE_LISTED':
                issues.append('Listing order is not starter confirmation')
            team_rows.append(dict(zip(OBS_COLUMNS, [
                MODE, day, str(game.get('GAME_ID', '')), team, name,
                str(found[0].get('id') or found[0].get('player_id')) if match == 'MATCHED' else '',
                match, role, unit, availability, 'PROJECTED' if role else 'REPORTED',
                source, published.isoformat() if published else '', modified.isoformat() if modified else '',
                now.isoformat(), start.isoformat(), before_start, digest, False, False, False,
                '; '.join(issues)])))
        resolved_ids = [r['PLAYER_ID'] for r in team_rows if r['PLAYER_ID']]
        for row in team_rows:
            if row['PLAYER_ID'] and resolved_ids.count(row['PLAYER_ID']) > 1:
                row['MATCH_STATUS'], row['PLAYER_ID'] = 'CONFLICT', ''
                row['NOTES'] += '; Same player ID appears in multiple sections'
        missing = sum(r['MATCH_STATUS'] != 'MATCHED' for r in team_rows)
        if not pp:
            notes.append('PP units not reported')
        elif any(sum(units == {unit} for units in pp.values()) != 5 for unit in ('1', '2')):
            notes.append('Incomplete or conflicting PP coverage')
        if not fresh:
            notes.append('Source timestamp missing or older than 36 hours')
        if not before_start:
            notes.append('Collected after game start; not pregame evidence')
        status = 'LATE' if not before_start else 'STALE' if not fresh else 'PARTIAL' if notes or missing else 'REVIEW'
        coverage.append(dict(zip(COVERAGE_COLUMNS, [
            MODE, day, str(game.get('GAME_ID', '')), team, status,
            sum(p.get('team_abbr') == team for p in roster), len(team_rows), len(team_rows)-missing, missing,
            sum(r['OBSERVED_ROLE'].startswith(('F', 'D')) for r in team_rows),
            sum(r['OBSERVED_ROLE'] == 'GOALIE_LISTED' for r in team_rows),
            sum(bool(r['PP_UNIT']) for r in team_rows), scratched_seen, injured_seen,
            source, modified.isoformat() if modified else '', now.isoformat(), before_start,
            '; '.join(sorted(set(notes)))])))
        observations.extend(team_rows)
    return observations, coverage


def collect(day, now, schedule, roster, get=None):
    """Read-only; never attach observations to tonight's roster or model inputs."""
    date.fromisoformat(day)
    if now.tzinfo is None:
        raise ValueError('Observation time must include timezone')
    get = get or requests.get
    games = [g for g in schedule if str(g.get('GAME_DATE')) == day]
    result = dict(schema=SCHEMA, mode=MODE, date=day, observed_at=now.isoformat(),
                  recommendation_allowed=False, observations=[], coverage=[], errors=[])
    started = time.monotonic()
    deadline = started+90
    if games:
        try:
            urls = report_urls(read_page(INDEX, get), day)
            if not urls:
                result['errors'].append('No dated reports found in official index')
            for url in urls:
                if time.monotonic() >= deadline:
                    result['errors'].append('Observation request budget exhausted')
                    break
                try:
                    body = read_page(url, get)
                    captured = now+timedelta(seconds=time.monotonic()-started)
                    rows, coverage = parse_report(body, url, day, captured, games, roster)
                    result['observations'].extend(rows)
                    result['coverage'].extend(coverage)
                except (requests.RequestException, ValueError, TypeError, KeyError) as exc:
                    result['errors'].append(url + ': ' + type(exc).__name__ + (': '+str(exc) if isinstance(exc, ValueError) else ''))
        except (requests.RequestException, ValueError, TypeError) as exc:
            result['errors'].append('Official index unavailable: '+type(exc).__name__)
    completed = now+timedelta(seconds=time.monotonic()-started)
    result['observed_at'] = completed.isoformat()
    covered = defaultdict(list)
    for row in result['coverage']:
        covered[(row['GAME_ID'], row['TEAM'])].append(row)
    for group in covered.values():
        if len(group) > 1:
            for row in group:
                row['STATUS'] = 'CONFLICT'
                row['NOTES'] += '; Multiple reports need reconciliation'
    for game in games:
        for team in (game.get('AWAY'), game.get('HOME')):
            if (str(game.get('GAME_ID', '')), team) not in covered:
                result['coverage'].append({
                    'MODE': MODE, 'DATE': day, 'GAME_ID': str(game.get('GAME_ID', '')), 'TEAM': team,
                    'STATUS': 'MISSING_REPORT', 'ROSTER_PLAYERS': sum(p.get('team_abbr') == team for p in roster),
                    'LISTED_PLAYERS': 0, 'MATCHED_PLAYERS': 0, 'UNMATCHED_PLAYERS': 0,
                    'PROJECTED_SKATERS': 0, 'LISTED_GOALIES': 0, 'PP_ASSIGNMENTS': 0,
                    'OBSERVED_AT': completed.isoformat(), 'NOTES': 'No matched report; nothing inferred'})
    result['summary'] = {
        'MODE': MODE, 'DATE': day, 'OBSERVED_AT': completed.isoformat(), 'GAMES': len(games),
        'TEAMS': len(games)*2, 'TEAMS_WITH_REPORTS': len(covered),
        'OBSERVATIONS': len(result['observations']),
        'MATCHED_PLAYERS': sum(r['MATCH_STATUS'] == 'MATCHED' for r in result['observations']),
        'PP_ASSIGNMENTS': sum(bool(r['PP_UNIT']) for r in result['observations']),
        'STATUS': 'NO_GAMES' if not games else 'PARTIAL' if result['errors'] or any(r['STATUS'] != 'REVIEW' for r in result['coverage']) else 'REVIEW',
        'ERRORS': '; '.join(result['errors']), 'RECOMMENDATION_ALLOWED': False}
    return result


def publish_observation(book, result):
    """Dedicated snapshots only. Header-only writes clear stale observations."""
    tables = [('Free_Role_Observations', result['observations'], OBS_COLUMNS),
              ('Free_Role_Coverage', result['coverage'], COVERAGE_COLUMNS),
              ('Free_Role_Status', [result['summary']], list(result['summary']))]
    for title, rows, columns in tables:
        try:
            ws = book.worksheet(title)
        except Exception as exc:
            if exc.__class__.__name__ != 'WorksheetNotFound':
                raise
            ws = book.add_worksheet(title=title, rows=max(100, len(rows)+1), cols=len(columns))
        old_rows = ws.row_count
        ws.resize(rows=max(old_rows, len(rows)+1), cols=max(ws.col_count, len(columns)))
        ws.update(values=[columns]+[[r.get(c, '') for c in columns] for r in rows],
                  range_name='A1', value_input_option='RAW')
        if old_rows > len(rows)+1:
            ws.batch_clear([f'A{len(rows)+2}:{chr(64+len(columns))}{old_rows}'])


def run_observer(day, now, schedule, roster, book, run_id, archiver, get=None):
    """Failures must not alter or abort the production recommendation path."""
    try:
        result = collect(day, now, schedule, roster, get)
        try:
            from nhl_role_verification import save_observations
            save_observations(book, result, run_id, instant(result['observed_at']))
            result['summary']['HISTORY_STATUS'] = 'SAVED'
        except Exception as exc:
            result['summary']['HISTORY_STATUS'] = 'FAILED: '+type(exc).__name__
            print('Free role history warning: '+type(exc).__name__)
        try:
            archiver('NHL', 'free-role-observations', run_id, result)
        except Exception as exc:
            print('Free role archive warning: '+type(exc).__name__)
        try:
            publish_observation(book, result)
        except Exception as exc:
            print('Free role sheet warning: '+type(exc).__name__)
        print('Free NHL roles (observation only): '+json.dumps(result['summary']))
        return result
    except Exception as exc:
        print('Free role observer unavailable: '+type(exc).__name__)
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--date', required=True)
    parser.add_argument('--output', required=True, help='Local JSON report; no Sheets or picks are written')
    args = parser.parse_args()
    date.fromisoformat(args.date)
    response = requests.get('https://api-web.nhle.com/v1/schedule/'+args.date, timeout=15)
    response.raise_for_status()
    days = [d for d in response.json().get('gameWeek', []) if d.get('date') == args.date]
    if len(days) != 1:
        raise ValueError('Requested schedule day unavailable')
    schedule = [dict(GAME_ID=g['id'], GAME_DATE=args.date, HOME=g['homeTeam']['abbrev'],
                     AWAY=g['awayTeam']['abbrev'], COMMENCE_TIME=g['startTimeUTC'])
                for g in days[0]['games']]
    roster = []
    for team in sorted({g[side] for g in schedule for side in ('HOME', 'AWAY')}):
        response = requests.get('https://api-web.nhle.com/v1/roster/'+team+'/current', timeout=15)
        response.raise_for_status()
        for group in ('forwards', 'defensemen', 'goalies'):
            roster.extend(dict(id=p['id'], team_abbr=team,
                               position=p.get('positionCode', ''),
                               player_name=p['firstName']['default']+' '+p['lastName']['default'])
                          for p in response.json().get(group, []))
    result = collect(args.date, datetime.now(timezone.utc), schedule, roster)
    Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=True)+'\n')
    print(json.dumps(result['summary']))


if __name__ == '__main__':
    main()
