"""Publish the season index used by the rankings frontend."""
import argparse
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory


def s3(operation: str, bucket: str, *args: str, check: bool = True):
    return subprocess.run([
        'aws', 's3api', operation, '--bucket', bucket,
        '--output', 'json', '--no-cli-pager', *args,
    ], check=check, capture_output=True, text=True)


def published_years(bucket: str, prefix: str) -> list[str]:
    result = s3('list-objects-v2', bucket, '--prefix', prefix, '--delimiter', '/')
    years = set()
    for entry in json.loads(result.stdout).get('CommonPrefixes', []):
        key = entry['Prefix']
        if key.startswith(prefix) and (year := re.fullmatch(r'([0-9]{4})/', key[len(prefix):])):
            if year[1] >= '2021':
                years.add(year[1])
    if not years:
        raise ValueError('No published seasons found; refusing to write an empty manifest')
    return sorted(years, reverse=True)


def publish_seasons(bucket_url: str, *, bootstrap: bool = False) -> None:
    bucket, sep, prefix = bucket_url.removeprefix('s3://').rstrip('/').partition('/')
    if not bucket_url.startswith('s3://') or not bucket:
        raise ValueError('Expected an S3 bucket URL')
    prefix = prefix + '/' if sep else ''
    with TemporaryDirectory() as directory:
        manifest = Path(directory) / 'seasons.json'
        key = prefix + manifest.name
        for _ in range(3):
            # Read the ETag before listing. A concurrent publisher invalidates
            # this write, so we must take a fresh inventory before retrying.
            current = s3('head-object', bucket, '--key', key, check=False)
            if current.returncode == 0:
                if bootstrap:
                    return
                condition = ('--if-match', json.loads(current.stdout)['ETag'])
            elif re.search(r'\((404|NotFound|NoSuchKey)\)', current.stderr):
                condition = ('--if-none-match', '*')
            else:
                raise RuntimeError(f'Could not check season manifest: {current.stderr.strip()}')

            years = published_years(bucket, prefix)
            manifest.write_text(json.dumps(years, separators=(',', ':')) + '\n', encoding='utf-8')
            upload = s3('put-object', bucket, '--key', key, '--body', str(manifest),
                        '--content-type', 'application/json', *condition, check=False)
            if upload.returncode == 0:
                return
            if not re.search(r'\((PreconditionFailed|ConditionalRequestConflict|409|412)\)', upload.stderr):
                raise RuntimeError(f'Could not publish season manifest: {upload.stderr.strip()}')
        raise RuntimeError('Season manifest changed during each publish attempt')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bucket_url')
    parser.add_argument('--bootstrap', action='store_true', help='Create the manifest only if missing')
    args = parser.parse_args()
    publish_seasons(args.bucket_url, bootstrap=args.bootstrap)
