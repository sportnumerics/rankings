import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from .season_manifest import publish_seasons
from .sync import sync


MISSING = subprocess.CompletedProcess([], 254, stderr='An error occurred (404): Not Found')


class TestSeasonManifest(unittest.TestCase):
    def test_concurrent_publish_relists_before_replacing_newer_manifest(self):
        commands = []
        state = {'etag': '"first"', 'years': ['2026']}

        def aws(cmd, **kwargs):
            operation = cmd[2]
            commands.append(operation)
            if operation == 'head-object':
                return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({'ETag': state['etag']}))
            if operation == 'list-objects-v2':
                return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({'CommonPrefixes': [
                    {'Prefix': f'data/{year}/'} for year in state['years']
                ]}))
            if state['etag'] == '"first"':
                self.assertEqual(cmd[cmd.index('--if-match') + 1], '"first"')
                state.update(etag='"second"', years=['2026', '2027'])
                return subprocess.CompletedProcess(cmd, 254, stderr='An error occurred (PreconditionFailed)')
            self.assertEqual(cmd[cmd.index('--if-match') + 1], '"second"')
            manifest = Path(cmd[cmd.index('--body') + 1])
            self.assertEqual(json.loads(manifest.read_text()), ['2027', '2026'])
            return subprocess.CompletedProcess(cmd, 0)

        with patch('subprocess.run', side_effect=aws):
            publish_seasons('s3://rankings/data')
        self.assertEqual(commands, ['head-object', 'list-objects-v2', 'put-object'] * 2)

    def args(self, *, dry_run=False):
        return SimpleNamespace(input_dir='out', year='2025-2026',
                               bucket_url='s3://rankings/custom/data/', dry_run=dry_run)

    def test_publishes_once_after_syncing_and_keeps_other_published_seasons(self):
        calls = []

        def aws(cmd, **kwargs):
            calls.append(cmd[1:3])
            if cmd[1:3] == ['s3api', 'head-object']:
                return MISSING
            if cmd[1:3] == ['s3api', 'list-objects-v2']:
                self.assertEqual(cmd[cmd.index('--prefix') + 1], 'custom/data/')
                self.assertEqual(cmd[cmd.index('--delimiter') + 1], '/')
                return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({'CommonPrefixes': [
                    {'Prefix': f'custom/data/{name}/'} for name in ('2022', '2026', '2025', 'v2', '2010')
                ]}))
            if cmd[1:3] == ['s3api', 'put-object']:
                self.assertEqual(cmd[cmd.index('--key') + 1], 'custom/data/seasons.json')
                self.assertEqual(cmd[cmd.index('--content-type') + 1], 'application/json')
                manifest = Path(cmd[cmd.index('--body') + 1]).read_text()
                self.assertEqual(json.loads(manifest), ['2026', '2025', '2022'])
            return subprocess.CompletedProcess(cmd, 0)

        with patch('subprocess.run', side_effect=aws):
            sync(self.args())
        self.assertEqual(calls, [['s3', 'sync'], ['s3', 'sync'], ['s3api', 'head-object'],
                                 ['s3api', 'list-objects-v2'], ['s3api', 'put-object']])

    def test_dry_run_only_previews_sync(self):
        with patch('subprocess.run') as aws:
            sync(self.args(dry_run=True))
        self.assertEqual(aws.call_count, 2)
        self.assertTrue(all(call.args[0][1:3] == ['s3', 'sync'] and '--dryrun' in call.args[0]
                            for call in aws.call_args_list))

    def test_failed_sync_does_not_publish(self):
        with patch('subprocess.run', side_effect=subprocess.CalledProcessError(1, 'aws')) as aws:
            with self.assertRaises(subprocess.CalledProcessError):
                sync(self.args())
        self.assertEqual(aws.call_count, 1)

    def test_bootstrap_does_not_overwrite_existing_manifest(self):
        existing = subprocess.CompletedProcess([], 0, stdout='{"ETag":"existing"}')
        with patch('subprocess.run', return_value=existing) as aws:
            publish_seasons('s3://rankings/data', bootstrap=True)
        self.assertEqual([call.args[0][2] for call in aws.call_args_list], ['head-object'])

    def test_bootstrap_respects_manifest_created_while_listing(self):
        existing = subprocess.CompletedProcess([], 0, stdout='{"ETag":"existing"}')
        listing = subprocess.CompletedProcess([], 0, stdout='{"CommonPrefixes":[{"Prefix":"data/2026/"}]}')
        conflict = subprocess.CompletedProcess([], 254, stderr='An error occurred (PreconditionFailed)')
        with patch('subprocess.run', side_effect=[MISSING, listing, conflict, existing]) as aws:
            publish_seasons('s3://rankings/data', bootstrap=True)
        self.assertEqual(aws.call_args_list[2].args[0][-2:], ['--if-none-match', '*'])
        self.assertEqual([call.args[0][2] for call in aws.call_args_list],
                         ['head-object', 'list-objects-v2', 'put-object', 'head-object'])

    def test_no_manifest_is_written_for_empty_inventory(self):
        listing = subprocess.CompletedProcess([], 0, stdout='{"CommonPrefixes":[{"Prefix":"data/staging/"}]}')
        with patch('subprocess.run', side_effect=[MISSING, listing]) as aws:
            with self.assertRaisesRegex(ValueError, 'No published seasons'):
                publish_seasons('s3://rankings/data', bootstrap=True)
        self.assertEqual(aws.call_count, 2)
