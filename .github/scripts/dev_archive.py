"""Restore existing historical NCAA data to Sportnumerics dev only."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys

PROD = 's3://sportnumerics-rankings-bucket-prod'
DEV = 's3://sportnumerics-rankings-bucket-dev'
YEARS = (2025, 2026)
DIVISIONS = {f'{sport}{div}' for sport in ('ml', 'wl') for div in (1, 2, 3)}
# The 2026 archive has team results but no NCAA player box scores. Do not
# replace dev's existing 2026 player or box-score files with that archive.
TEAM_FILES_2026 = (
    'ncaa-teams.json', 'mcla-teams.json', 'team-ratings.json', 'games.json',
    'team-metadata.parquet', 'team-schedules.parquet', 'teams-list.parquet',
    'schedules/*', 'v2/teams/*', 'v2/schedules/*', 'v2/team_ratings/*',
)


def run(*args: str) -> str:
    return subprocess.run(['aws', '--region', 'us-west-2', '--no-cli-pager', *args],
                          check=True, stdout=subprocess.PIPE, text=True).stdout


def read_json(bucket: str, path: str):
    return json.loads(run('s3', 'cp', f'{bucket}/data/{path}', '-', '--only-show-errors'))


def verify_scores(games: dict):
    counts = Counter(g['homeDiv'] for results in games.values() for g in results
                     if g.get('source') == 'ncaa' and g.get('result'))
    if not DIVISIONS <= counts.keys():
        raise ValueError('2026 archive does not have completed games for all six NCAA divisions')
    return {div: counts[div] for div in sorted(DIVISIONS)}


def verify_source(bucket: str):
    verified = {}
    for year in YEARS:
        teams = read_json(bucket, f'{year}/ncaa-teams.json')
        if not DIVISIONS <= {t['div'] for t in teams if t['year'] == str(year)}:
            raise ValueError(f'{year} archive is missing NCAA divisions')
        verified[year] = teams
    schedule = read_json(bucket, '2025/schedules/ml-ncaa-princeton.json')
    game_id = next(game['id'] for game in schedule['games'] if game.get('id') and game.get('result'))
    game = read_json(bucket, f'2025/games/{game_id}.json')
    if not (game['home_stats'] and game['away_stats']):
        raise ValueError('2025 archive is missing NCAA player box-score data')
    games = read_json(bucket, '2026/games.json')
    print(f'{bucket}: 2026 completed NCAA games by division: '
          f'{verify_scores(games)}; '
          f'2025 NCAA box score verified: {game_id}', flush=True)
    return verified, schedule, game, games


def publish_manifest():
    publisher = Path(__file__).resolve().parents[2] / 'backend/lib/sync/season_manifest.py'
    subprocess.run([sys.executable, str(publisher), '--bootstrap', f'{DEV}/data'], check=True)


def require_idle_dev():
    active = json.loads(run('ecs', 'list-tasks', '--cluster', 'rankings-backend-dev',
                            '--query', 'taskArns', '--output', 'json'))
    if active:
        raise RuntimeError('A dev scrape is running; refusing to replace its output')


def restore(run_id: str):
    if not re.fullmatch(r'[0-9]{1,20}-[0-9]{1,5}', run_id):
        raise ValueError('Expected a GitHub run ID and attempt')
    source = verify_source(PROD)
    require_idle_dev()
    manifest = json.loads(run('s3api', 'list-objects-v2', '--bucket', DEV.removeprefix('s3://'),
                              '--prefix', 'data/seasons.json', '--query', 'Contents[].Key',
                              '--output', 'json')) or []
    if 'data/seasons.json' in manifest:
        run('s3', 'cp', f'{DEV}/data/seasons.json', f'{DEV}/recovery/{run_id}/seasons.json',
            '--only-show-errors')
    for year in YEARS:
        run('s3', 'sync', f'{DEV}/data/{year}/', f'{DEV}/recovery/{run_id}/{year}/',
            '--only-show-errors')
    print(f'Dev backup: {DEV}/recovery/{run_id}/', flush=True)
    require_idle_dev()
    for year in YEARS:
        args = ['--exclude', '*'] if year == 2026 else []
        if year == 2026:
            for pattern in TEAM_FILES_2026:
                args.extend(('--include', pattern))
        run('s3', 'cp', f'{PROD}/data/{year}/', f'{DEV}/data/{year}/',
            '--recursive', '--only-show-errors', *args)
    if verify_source(DEV) != source:
        raise ValueError('Restored data did not match the verified source samples')
    publish_manifest()
    if not {'2026', '2025'} <= set(read_json(DEV, 'seasons.json')):
        raise ValueError('Dev manifest does not contain both restored seasons')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', required=True)
    restore(parser.parse_args().run_id)
