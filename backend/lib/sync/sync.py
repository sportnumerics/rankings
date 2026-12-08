import subprocess
import os
import logging
from ..shared import shared
from .season_manifest import publish_seasons

LOGGER = logging.getLogger(__name__)


def sync(args):
    dry_run = ['--dryrun'] if args.dry_run else []
    years = list(shared.years(args.year))
    bucket_url = args.bucket_url.rstrip('/')
    for year in years:
        input_path = os.path.join(args.input_dir, year)
        output_path = bucket_url + '/' + year
        LOGGER.info(f'Syncing {input_path} to {output_path}')
        subprocess.run([
            'aws', 's3', 'sync', input_path, output_path, '--delete',
            '--quiet', *dry_run
        ], check=True)
        LOGGER.info('Completed sync successfully.')
    if years and not args.dry_run:
        publish_seasons(bucket_url)
