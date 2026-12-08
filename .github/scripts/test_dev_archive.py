"""Behavior tests for the dev archive recovery path (no AWS credentials)."""
import unittest
from unittest.mock import patch

import dev_archive as archive


class RestoreTest(unittest.TestCase):
    def test_restore_preserves_dev_2026_player_data_and_backs_up_before_copy(self):
        with (patch.object(archive, 'verify_source'),
              patch.object(archive, 'run', side_effect=lambda *args: '["data/seasons.json"]'
                           if args[0] == 's3api' else '[]') as run,
              patch.object(archive, 'read_json', return_value=['2025', '2026']),
              patch.object(archive, 'publish_manifest', side_effect=lambda: run('manifest'))):
            archive.restore('123-2')

        commands = [args for args, _ in run.call_args_list]
        backups = [args for args in commands if args[:2] == ('s3', 'sync')]
        copies = [args for args in commands if args[:2] == ('s3', 'cp') and '--recursive' in args]
        manifest_backup = ('s3', 'cp', f'{archive.DEV}/data/seasons.json',
                           f'{archive.DEV}/recovery/123-2/seasons.json', '--only-show-errors')
        self.assertEqual(len(backups), 2)
        self.assertEqual(len(copies), 2)
        self.assertLess(commands.index(manifest_backup), commands.index(copies[0]))
        for year, backup, restore in zip(archive.YEARS, backups, copies):
            prod = f'{archive.PROD}/data/{year}/'
            dev = f'{archive.DEV}/data/{year}/'
            self.assertEqual(backup[2:4], (dev, f'{archive.DEV}/recovery/123-2/{year}/'))
            self.assertEqual(restore[2:4], (prod, dev))
            self.assertNotIn('--delete', backup + restore)
            self.assertNotIn('--size-only', restore)
        self.assertIn('--exclude', copies[-1])
        self.assertNotIn('players/*', copies[-1])
        self.assertNotIn('games/*', copies[-1])
        self.assertNotIn('player-ratings.json', copies[-1])
        self.assertIn('schedules/*', copies[-1])
        self.assertGreater(commands.index(('manifest',)), commands.index(copies[-1]))

    def test_source_preflight_failure_prevents_backup_and_write(self):
        with patch.object(archive, 'verify_source', side_effect=ValueError('missing division')):
            with patch.object(archive, 'run') as run:
                with self.assertRaisesRegex(ValueError, 'missing division'):
                    archive.restore('123-2')
        run.assert_not_called()

    def test_archive_coverage_requires_all_six_divisions(self):
        games = {'2026-03-01': [dict(source='ncaa', homeDiv=division, result={'points_for': 1})
                                for division in archive.DIVISIONS]}
        archive.verify_scores(games)
        games['2026-03-01'].pop()
        with self.assertRaisesRegex(ValueError, 'all six NCAA divisions'):
            archive.verify_scores(games)

    def test_backup_name_cannot_change_destination(self):
        with patch.object(archive, 'run') as run:
            with self.assertRaises(ValueError):
                archive.restore('../data/2026')
        run.assert_not_called()

    def test_active_dev_scrape_refuses_to_write(self):
        with (patch.object(archive, 'verify_source'),
              patch.object(archive, 'run', return_value='["active-task"]') as run):
            with self.assertRaisesRegex(RuntimeError, 'dev scrape is running'):
                archive.restore('123-2')
        self.assertEqual(run.call_count, 1)
