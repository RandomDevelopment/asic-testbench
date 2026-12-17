import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/appliance'))
import publish_development as publisher


REVISION = 'a' * 40
TARGET = 'RandomDevelopment/asic-testbench'


class DevelopmentReleaseTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.ova = self.directory / f'asic-testbench-0.1.0-dev.6-12-{REVISION}-amd64.ova'
        self.ova.write_bytes(b'ova test bytes')
        self.checksum = self.ova.with_suffix('.ova.sha256')
        self.checksum.write_text(f'{hashlib.sha256(self.ova.read_bytes()).hexdigest()}  {self.ova.name}\n')
        (self.directory / f'testbench-update-12-{REVISION}.tar.gz').write_bytes(b'bundle test bytes')

    def test_publication_target_is_this_repository(self):
        self.assertEqual(publisher.SOURCE, TARGET)
        self.assertEqual(publisher.TARGET, TARGET)
        root = Path(__file__).resolve().parents[1]
        workflow = (root / '.github/workflows/development-release.yml').read_text()
        self.assertFalse((root / '.github/workflows/sync-public-mirror.yml').exists())
        self.assertNotIn('asic-testbench-public', workflow)
        self.assertNotIn('PUBLIC_MIRROR', workflow)
        self.assertNotIn('pull_request_target', workflow)
        self.assertNotIn('docker-ci', workflow)
        self.assertNotIn('secrets.', workflow)
        self.assertIn('TARGET: RandomDevelopment/asic-testbench', workflow)
        self.assertIn('https://github.com/RandomDevelopment/asic-testbench.git', workflow)
        self.assertEqual(workflow.count('contents: write'), 1)
        self.assertIn('github.token', workflow)
        self.assertIn("event == 'push'", workflow)
        self.assertIn("head_branch == 'main'", workflow)
        self.assertIn("conclusion == 'success'", workflow)
        self.assertIn('head.repo.full_name == github.repository', workflow)

    def test_wrong_target_is_rejected_before_contacting_github(self):
        with patch.object(publisher, 'public_api') as api:
            with self.assertRaisesRegex(ValueError, 'target'):
                publisher.require_public_target('RandomDevelopment/asic-testbench-public', REVISION)
            api.assert_not_called()

    def test_public_repository_must_contain_the_exact_revision_in_main(self):
        for repo in (None, {'full_name': TARGET, 'private': True}, {'full_name': 'other/name', 'private': False},
                     {'full_name': TARGET}):
            with self.subTest(repo=repo), patch.object(publisher, 'public_api', return_value=repo):
                with self.assertRaisesRegex(ValueError, 'public repository'):
                    publisher.require_public_target(TARGET, REVISION)
        for status in ('ahead', 'identical'):
            with self.subTest(status=status), patch.object(publisher, 'public_api', side_effect=[
                {'full_name': TARGET, 'private': False}, {'status': status},
            ]):
                publisher.require_public_target(TARGET, REVISION)
        for status in ('behind', 'diverged', None):
            with self.subTest(status=status), patch.object(publisher, 'public_api', side_effect=[
                {'full_name': TARGET, 'private': False}, {'status': status},
            ]):
                with self.assertRaisesRegex(ValueError, 'public main'):
                    publisher.require_public_target(TARGET, REVISION)

    def test_mismatched_ci_revision_is_rejected(self):
        with patch.object(publisher, 'gh_json', return_value=[{'jobs': [
            {'name': 'Full CI gate', 'head_sha': 'b' * 40, 'conclusion': 'success'},
        ]}]):
            with self.assertRaisesRegex(ValueError, 'Full CI gate'):
                publisher.require_source(REVISION, 1, 1)

    def test_missing_or_invalid_checksum_is_rejected(self):
        for contents in (None, 'bad checksum'):
            with self.subTest(contents=contents):
                self.checksum.unlink(missing_ok=True)
                if contents is not None:
                    self.checksum.write_text(contents)
                with self.assertRaisesRegex(ValueError, 'checksum'):
                    publisher.release_files(self.directory, REVISION, 12)

    def test_asset_at_another_revision_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'OVA filename'):
            publisher.release_files(self.directory, 'b' * 40, 12)

    def test_stale_sequence_is_rejected_before_mutation(self):
        with patch.object(publisher, 'require_public_target'), patch.object(publisher, 'release_assets', return_value=[
            {'name': f'asic-testbench-0.1.0-dev.6-13-{"b" * 40}-amd64.ova', 'state': 'uploaded'},
        ]), patch.object(publisher, 'gh') as gh:
            with self.assertRaisesRegex(ValueError, 'newer'):
                publisher.publish(TARGET, self.directory, REVISION, 12)
            gh.assert_not_called()

    def test_pruning_waits_for_verified_upload_and_keeps_previous_pairs(self):
        files, hashes = publisher.release_files(self.directory, REVISION, 12)
        old = []
        for sequence in (10, 11):
            ova = f'asic-testbench-0.1.0-dev.6-{sequence}-{REVISION}-amd64.ova'
            old.extend([asset(name, 'e' * 64, len(old) + offset) for offset, name in enumerate(
                (ova, ova + '.sha256', f'testbench-update-{sequence}-{REVISION}.tar.gz'), start=1)])
        new = [asset(path.name, hashes[path.name], index) for index, path in enumerate(files, start=100)]
        for verified in (False, True):
            with (self.subTest(verified=verified), patch.object(publisher, 'require_public_target'),
                  patch.object(publisher, 'release_assets', side_effect=[old, old + new[1:2], old + (new if verified else new[:-1])]),
                  patch.object(publisher, 'gh', return_value='') as gh, patch('builtins.print')):
                if verified:
                    publisher.publish(TARGET, self.directory, REVISION, 12)
                else:
                    with self.assertRaisesRegex(ValueError, 'did not confirm'):
                        publisher.publish(TARGET, self.directory, REVISION, 12)
                deleted = [call.args[-1] for call in gh.call_args_list if call.args[:1] == ('api',)]
                expected = [f'repos/{TARGET}/releases/assets/{number}' for number in (1, 2, 3)] if verified else []
                self.assertEqual(deleted, expected)

    def test_first_publication_can_retry_after_only_the_checksum_uploads(self):
        files, hashes = publisher.release_files(self.directory, REVISION, 12)
        published = [asset(path.name, hashes[path.name], index) for index, path in enumerate(files, start=1)]
        with (patch.object(publisher, 'require_public_target'), patch.object(publisher, 'release_assets',
              side_effect=[None, [], published[1:2], published]), patch.object(publisher, 'public_api', return_value=None),
              patch.object(publisher, 'gh', return_value='') as gh, patch('builtins.print')):
            with self.assertRaisesRegex(ValueError, 'did not confirm the OVA checksum'):
                publisher.publish(TARGET, self.directory, REVISION, 12)
            create, upload_checksum = [call.args for call in gh.call_args_list]
            self.assertEqual(create[:4], ('api', '--method', 'POST', f'repos/{TARGET}/releases'))
            self.assertIn('draft=false', create)
            self.assertEqual(upload_checksum[:4], ('release', 'upload', 'development', str(self.checksum)))
            gh.reset_mock()
            publisher.publish(TARGET, self.directory, REVISION, 12)
            self.assertEqual([call.args[3] for call in gh.call_args_list], [str(files[0]), str(files[2])])

    def test_release_creation_rejects_an_existing_tag_at_another_revision(self):
        with (patch.object(publisher, 'require_public_target'), patch.object(publisher, 'release_assets', return_value=None),
              patch.object(publisher, 'public_api', side_effect=[
                  {'object': {'type': 'tag', 'sha': 'b' * 40}},
                  {'object': {'type': 'commit', 'sha': 'c' * 40}},
              ]), patch.object(publisher, 'gh') as gh):
            with self.assertRaisesRegex(ValueError, 'tag points to a different revision'):
                publisher.publish(TARGET, self.directory, REVISION, 12)
            gh.assert_not_called()


def asset(name, digest, asset_id):
    return {'name': name, 'digest': 'sha256:' + digest, 'id': asset_id, 'state': 'uploaded'}
