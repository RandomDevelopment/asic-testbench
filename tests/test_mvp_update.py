import gzip
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

APPLIANCE_DIR = Path(__file__).resolve().parents[1] / 'scripts/appliance'
spec = importlib.util.spec_from_file_location('update', APPLIANCE_DIR / 'update.py')
update = importlib.util.module_from_spec(spec)
spec.loader.exec_module(update)

REVISION = 'a' * 40
MIGRATION_FILE = '2026_01_01_000000_create_example.php'
MIGRATION_HASH = 'd' * 64
ADDED_MIGRATION_FILE = '2026_02_01_000000_add_bench_table.php'
ADDED_MIGRATION_HASH = 'e' * 64
CURRENT_MIGRATIONS = {MIGRATION_FILE: MIGRATION_HASH}
CURRENT_PROBE = json.dumps(CURRENT_MIGRATIONS).encode()
SCHEMA = update.migrations_digest(CURRENT_MIGRATIONS)
ADDED_MIGRATIONS = {MIGRATION_FILE: MIGRATION_HASH, ADDED_MIGRATION_FILE: ADDED_MIGRATION_HASH}
ADDED_PROBE = json.dumps(ADDED_MIGRATIONS).encode()
ADDED_SCHEMA = update.migrations_digest(ADDED_MIGRATIONS)
MANIFEST = {
    'schema_version': 1,
    'version': '0.1.0-dev.6',
    'sequence': 4,
    'source_sha': REVISION,
    'image_sha256': 'c' * 64,
    'migrations_sha256': SCHEMA,
}
V2_MANIFEST = {
    'schema_version': 2,
    'version': '0.1.0-dev.6',
    'sequence': 5,
    'source_sha': REVISION,
    'image_sha256': 'c' * 64,
    'migrations_sha256': ADDED_SCHEMA,
    'images': {
        'web': 'c' * 64,
        'observation-agent': 'f' * 64,
        'proxy': '1' * 64,
    },
}


class DevelopmentUpdateTest(unittest.TestCase):
    def updater(self, root, *, enabled=False):
        if enabled:
            preferences = root / 'update-preferences'
            preferences.mkdir()
            (preferences / 'preferences.json').write_text('{"automatic":true}')
        return update.Updater(root, 'http://127.0.0.1/health')

    def test_image_restart_clears_persisted_views_before_health_checks(self):
        for services in (
            ['web', 'worker', 'scheduler'],
            ['web', 'worker', 'scheduler', 'discovery-worker', 'observation-agent', 'proxy'],
        ):
            with self.subTest(services=services), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / 'compose.json').write_text(json.dumps({'services': {role: {} for role in services}}))
                updater = self.updater(root)
                with patch.object(update, 'execute') as execute:
                    updater.restart()
                self.assertEqual(execute.call_args_list[0].args[0], updater.compose + ['up', '-d', '--wait', '--wait-timeout', '180', *services])
                self.assertEqual(execute.call_args_list[1].args[0], updater.compose + ['exec', '-T', 'web', 'php', 'artisan', 'view:clear'])

    def test_backup_and_release_failure_preserves_recovery_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            updater = self.updater(root, enabled=True)

            def command(action):
                if action == 'acquire':
                    return {'fence': 7}
                raise RuntimeError('failed ' + action)

            with patch.object(update, 'load_image', return_value='sha256:' + 'a' * 64), patch.object(update, 'execute', return_value=CURRENT_PROBE), patch.object(updater, 'command', side_effect=command), patch.object(updater, 'restart') as restart:
                updater.check(root, MANIFEST)
                restart.assert_not_called()
            self.assertEqual(updater.state['state'], 'recovery_required')
            self.assertEqual(updater.state['fence'], 7)
            self.assertEqual(updater.state['error'], 'maintenance_release_requires_inspection')

    def test_interrupted_backup_holds_maintenance_and_never_fetches(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'update-status.json').write_text('{"version":"0.1.0-dev.3","state":"backing_up","owner":"retained","fence":7}')
            updater = self.updater(root)
            with patch.object(update, 'GithubFeed') as feed, patch.object(updater, 'command') as command:
                updater.run()
                feed.assert_not_called()
                command.assert_not_called()
            self.assertEqual(updater.state['state'], 'recovery_required')
            self.assertEqual(updater.state['fence'], 7)

    def test_feed_failure_preserves_installed_version_and_never_restarts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'update-status.json').write_text('{"version":"0.1.0-dev.3","state":"current","sequence":3}')
            updater = self.updater(root, enabled=True)
            with patch.object(update, 'GithubFeed', side_effect=update.FeedError('feed_not_published')), patch.object(updater, 'restart') as restart:
                updater.run()
                restart.assert_not_called()
            self.assertEqual(updater.state['version'], '0.1.0-dev.3')
            self.assertEqual(updater.state['state'], 'download_failed')
            self.assertEqual(updater.state['error'], 'feed_not_published')

    def test_disabled_never_contacts_github_or_changes_last_check(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'update-status.json').write_text(
                '{"version":"0.1.0-dev.6","state":"current","checked_at":123}')
            updater = self.updater(root)
            with patch.object(update, 'GithubFeed') as feed, patch.object(update, 'execute') as execute:
                updater.run()
                feed.assert_not_called()
                execute.assert_not_called()
            self.assertEqual(updater.state['state'], 'disabled')
            self.assertEqual(updater.state['checked_at'], 123)

    def test_destructive_migration_change_or_deletion_is_rejected_before_maintenance(self):
        altered = {MIGRATION_FILE: '2' * 64}
        deleted = {ADDED_MIGRATION_FILE: ADDED_MIGRATION_HASH}
        for incoming_map in (altered, deleted):
            manifest = {
                **V2_MANIFEST,
                'migrations_sha256': update.migrations_digest(incoming_map),
            }
            with self.subTest(incoming_map=incoming_map), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                updater = self.updater(root, enabled=True)
                with patch.object(update, 'execute', side_effect=[CURRENT_PROBE, json.dumps(incoming_map).encode()]), patch.object(update, 'load_image', return_value='sha256:' + 'c' * 64) as load, patch.object(updater, 'command') as command:
                    updater.check(root, manifest)
                    load.assert_called_once()
                    command.assert_not_called()
                self.assertEqual(updater.state['state'], 'rejected')
                self.assertEqual(updater.state['error'], 'destructive_migration_rejected')

    def test_idle_denial_never_backs_up_or_restarts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            updater = self.updater(root, enabled=True)
            with patch.object(update, 'load_image', return_value='sha256:' + 'a' * 64), patch.object(update, 'execute', return_value=CURRENT_PROBE), patch.object(updater, 'command', return_value={'fence': 0}) as command, patch.object(updater, 'restart') as restart:
                updater.check(root, MANIFEST)
                command.assert_called_once_with('acquire')
                restart.assert_not_called()
            self.assertEqual(updater.state['state'], 'waiting_idle')

    def test_disabling_after_backup_releases_fence_without_changing_running_application(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            updater = self.updater(root, enabled=True)
            compose = root / 'compose.json'
            compose.write_text('{"services":{"web":{},"worker":{},"scheduler":{}}}')

            def command(action):
                if action == 'acquire':
                    return {'fence': 7}
                if action == 'backup':
                    (root / 'update-preferences/preferences.json').write_text('{"automatic":false}')
                    return {'backup': 'verified'}
                self.assertEqual(action, 'release')
                return {}

            before = compose.read_bytes()
            with patch.object(update, 'load_image'), patch.object(update, 'execute', return_value=CURRENT_PROBE), patch.object(updater, 'command', side_effect=command), patch.object(updater, 'restart') as restart:
                updater.check(root, MANIFEST)
                restart.assert_not_called()
            self.assertEqual(compose.read_bytes(), before)
            self.assertEqual(updater.state['state'], 'disabled')

    def test_health_failure_rolls_back_and_success_persists_then_acknowledges_flag(self):
        for failure in (False, True):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                updater = self.updater(root, enabled=True)
                compose = root / 'compose.json'
                initial = {'services': {name: {} for name in ('web', 'worker', 'scheduler')}}
                compose.write_text(json.dumps(initial))

                def health(version, revision=None):
                    if revision == REVISION and failure:
                        raise ValueError('wrong revision')

                with patch.object(update, 'load_image', return_value='sha256:' + 'a' * 64), patch.object(update, 'execute', return_value=CURRENT_PROBE), patch.object(updater, 'command', side_effect=[{'fence': 7}, {'backup': 'verified'}, {}]), patch.object(updater, 'restart') as restart, patch.object(updater, 'health', side_effect=health) as verify_health:
                    updater.check(root, MANIFEST)
                    self.assertEqual(restart.call_count, 2 if failure else 1)
                    self.assertEqual(verify_health.call_args_list[0].args, (MANIFEST['version'], REVISION))
                public = json.loads((root / 'update-public/status.json').read_bytes())
                recovered = self.updater(root)
                if failure:
                    self.assertEqual(json.loads(compose.read_text()), initial)
                    self.assertEqual(recovered.state['state'], 'rolled_back')
                    self.assertEqual(recovered.state['failed_manifest'], REVISION)
                    self.assertIsNone(public['post_update_pending'])
                else:
                    self.assertEqual(recovered.state['post_update_pending'], REVISION)
                    self.assertEqual(public['post_update_pending'], REVISION)
                    (root / 'update-preferences/preferences.json').write_text(json.dumps({
                        'automatic': False, 'acknowledged_revision': REVISION,
                    }))
                    recovered.run()
                    self.assertIsNone(self.updater(root).state['post_update_pending'])

    def test_failed_rollback_keeps_maintenance_and_data(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'previous-compose.json').write_text('{"previous":true}')
            (root / 'data-evidence').write_text('retained')
            updater = self.updater(root)
            with patch.object(updater, 'restart', side_effect=RuntimeError), patch.object(updater, 'command') as command:
                updater.rollback()
                command.assert_not_called()
            self.assertEqual(updater.state['state'], 'recovery_required')
            self.assertEqual((root / 'data-evidence').read_text(), 'retained')

    def test_interrupted_completion_releases_idempotently_and_never_restarts(self):
        for changed_fence in (False, True):
            with self.subTest(changed_fence=changed_fence), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                updater = self.updater(root)
                with patch.object(updater, 'command', side_effect=KeyboardInterrupt):
                    with self.assertRaises(KeyboardInterrupt):
                        updater.finish('current', version='0.1.0-dev.2', sequence=2, post_update_pending=REVISION)
                recovered = self.updater(root)
                with patch.object(recovered, 'command', side_effect=RuntimeError('lease changed') if changed_fence else None), patch.object(recovered, 'restart') as restart:
                    recovered.run()
                    restart.assert_not_called()
                self.assertEqual(recovered.state['state'], 'recovery_required' if changed_fence else 'current')
                self.assertEqual(recovered.state['version'], '0.1.0-dev.2')
                public = json.loads((root / 'update-public/status.json').read_bytes())
                self.assertEqual(public['post_update_pending'], None if changed_fence else REVISION)

    def test_verify_candidate_enforces_exact_files_per_schema_version(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            updater = self.updater(root)
            v1_dir = root / 'v1'
            v1_dir.mkdir()
            (v1_dir / 'manifest.json').write_bytes(update.canonical(MANIFEST))
            (v1_dir / 'web.oci').write_bytes(b'web')
            self.assertEqual(updater.verify_candidate(v1_dir, 4, REVISION)['schema_version'], 1)
            (v1_dir / 'unexpected.oci').write_bytes(b'extra')
            with self.assertRaises(ValueError):
                updater.verify_candidate(v1_dir, 4, REVISION)

            v2_dir = root / 'v2'
            v2_dir.mkdir()
            (v2_dir / 'manifest.json').write_bytes(update.canonical(V2_MANIFEST))
            for name in ('web.oci', 'observation-agent.oci', 'proxy.oci'):
                (v2_dir / name).write_bytes(b'oci')
            self.assertEqual(updater.verify_candidate(v2_dir, 5, REVISION)['schema_version'], 2)
            (v2_dir / 'proxy.oci').unlink()
            with self.assertRaises(ValueError):
                updater.verify_candidate(v2_dir, 5, REVISION)
            (v2_dir / 'proxy.oci').symlink_to(v2_dir / 'web.oci')
            with self.assertRaises(ValueError):
                updater.verify_candidate(v2_dir, 5, REVISION)

    def test_package_update_builds_v1_and_v2_bundles_and_validates_flags(self):
        pkg_spec = importlib.util.spec_from_file_location('package_update', APPLIANCE_DIR / 'package-update.py')
        package_update = importlib.util.module_from_spec(pkg_spec)
        pkg_spec.loader.exec_module(package_update)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'src'
            (source / 'config').mkdir(parents=True)
            (source / 'database/migrations').mkdir(parents=True)
            (source / 'config/development.php').write_text("<?php return ['version' => '0.1.0-dev.6'];\n")
            (source / 'database/migrations' / MIGRATION_FILE).write_bytes(b'<?php return new class {};\n')
            expected_mig = hashlib.sha256((MIGRATION_FILE + hashlib.sha256(b'<?php return new class {};\n').hexdigest()).encode()).hexdigest()

            web = root / 'web.oci'
            obs = root / 'observation-agent.oci'
            proxy = root / 'proxy.oci'
            for p in (web, obs, proxy):
                p.write_bytes(b'oci-content')

            digests = {web: 'sha256:' + '1' * 64, obs: 'sha256:' + '2' * 64, proxy: 'sha256:' + '3' * 64}
            import build
            with patch.dict(sys.modules, {'update': update}), patch.object(update, 'normalized_oci', side_effect=lambda p: digests[p]), patch.object(build, 'inspect_payload'):
                b1 = package_update.release(web, root / 'out-v1', REVISION, 10, source=source)
                with tarfile.open(b1, 'r:gz') as tar:
                    self.assertEqual(set(tar.getnames()), {'manifest.json', 'web.oci'})
                    m1 = update.verify_manifest(tar.extractfile('manifest.json').read())
                    self.assertEqual(m1['schema_version'], 1)
                    self.assertEqual(m1['migrations_sha256'], expected_mig)

                b2 = package_update.release(web, root / 'out-v2', REVISION, 11, source=source, observation_image=obs, proxy_image=proxy)
                with tarfile.open(b2, 'r:gz') as tar:
                    self.assertEqual(set(tar.getnames()), {'manifest.json', 'web.oci', 'observation-agent.oci', 'proxy.oci'})
                    m2 = update.verify_manifest(tar.extractfile('manifest.json').read())
                    self.assertEqual(m2['schema_version'], 2)
                    self.assertEqual(m2['images'], {'web': '1' * 64, 'observation-agent': '2' * 64, 'proxy': '3' * 64})
                    self.assertEqual(m2['image_sha256'], '1' * 64)

            for bad_args in (
                ['--kit', '--observation-image', str(obs), '--output', str(root / 'bad1')],
                ['--image', str(web), '--observation-image', str(obs), '--revision', REVISION, '--output', str(root / 'bad2')],
            ):
                res = subprocess.run([sys.executable, str(APPLIANCE_DIR / 'package-update.py'), *bad_args], capture_output=True, text=True)
                self.assertEqual(res.returncode, 2)

    def test_forward_additive_migration_dumps_updates_v2_images_and_cleans_dump(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            updater = self.updater(root, enabled=True)
            compose_path = root / 'compose.json'
            initial = {
                'services': {
                    role: {'image': 'old-' + role}
                    for role in ('web', 'worker', 'scheduler', 'discovery-worker', 'observation-agent', 'proxy')
                }
            }
            compose_path.write_text(json.dumps(initial))

            recorded_states = []
            original_record = updater.record

            def spy_record(**values):
                original_record(**values)
                recorded_states.append(dict(updater.state))

            executed_commands = []

            def fake_execute(args, **kwargs):
                executed_commands.append(args)
                if args[-2:] == ['-r', update.MIGRATIONS_MAP_PROBE]:
                    return CURRENT_PROBE if 'exec' in args else ADDED_PROBE
                return b''

            def fake_dump(path):
                with gzip.open(path, 'wb') as gz:
                    gz.write(b'-- MariaDB dump\nCREATE TABLE t (id INT);\n-- Dump completed\n')
                path.chmod(0o600)

            loaded = {
                root / 'web.oci': 'sha256:new-web',
                root / 'observation-agent.oci': 'sha256:new-obs',
                root / 'proxy.oci': 'sha256:new-proxy',
            }
            updater.record = spy_record
            with patch.object(update, 'execute', side_effect=fake_execute), patch.object(update, 'load_image', side_effect=lambda p, _: loaded[p]), patch.object(updater, 'command', side_effect=[{'fence': 9}, {'backup': 'b1'}, {}]), patch.object(updater, 'dump_database', side_effect=fake_dump) as dump_mock, patch.object(updater, 'health') as health_mock:
                updater.check(root, V2_MANIFEST)

            dump_mock.assert_called_once_with(root / 'pre-update.sql.gz')
            health_mock.assert_called_once_with(V2_MANIFEST['version'], REVISION)
            self.assertFalse((root / 'pre-update.sql.gz').exists())
            self.assertEqual(updater.state['state'], 'current')
            self.assertFalse(updater.state['migrations_applied'])
            self.assertIsNone(updater.state['pre_update_dump'])
            final_compose = json.loads(compose_path.read_text())
            for role in ('web', 'worker', 'scheduler', 'discovery-worker'):
                self.assertEqual(final_compose['services'][role]['image'], 'sha256:new-web')
            self.assertEqual(final_compose['services']['observation-agent']['image'], 'sha256:new-obs')
            self.assertEqual(final_compose['services']['proxy']['image'], 'sha256:new-proxy')

            mig_true_idx = next(i for i, st in enumerate(recorded_states) if st.get('migrations_applied') is True)
            self.assertEqual(recorded_states[mig_true_idx - 1]['state'], 'activating')
            self.assertFalse(recorded_states[mig_true_idx - 1]['migrations_applied'])
            self.assertEqual(recorded_states[mig_true_idx - 1]['pre_update_dump'], 'pre-update.sql.gz')

            stop_idx = next(i for i, cmd in enumerate(executed_commands) if 'stop' in cmd)
            web_up_idx = next(i for i, cmd in enumerate(executed_commands) if cmd[-2:] == ['180', 'web'])
            migrate_idx = next(i for i, cmd in enumerate(executed_commands) if cmd[-2:] == ['migrate', '--force'])
            rest_up_idx = next(i for i, cmd in enumerate(executed_commands) if 'worker' in cmd and 'up' in cmd)
            self.assertLess(stop_idx, web_up_idx)
            self.assertLess(web_up_idx, migrate_idx)
            self.assertLess(migrate_idx, rest_up_idx)

    def test_abort_before_activating_during_migration_restarts_and_deletes_dump(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            updater = self.updater(root, enabled=True)
            (root / 'compose.json').write_text(json.dumps({'services': {r: {'image': 'old'} for r in ('web', 'worker', 'scheduler')}}))

            def fake_execute(args, **kwargs):
                if args[-2:] == ['-r', update.MIGRATIONS_MAP_PROBE]:
                    return CURRENT_PROBE if 'exec' in args else ADDED_PROBE
                return b''

            def fake_dump(path):
                with gzip.open(path, 'wb') as gz:
                    gz.write(b'-- MariaDB dump\n-- Dump completed\n')
                (root / 'update-preferences/preferences.json').write_text('{"automatic":false}')

            with patch.object(update, 'execute', side_effect=fake_execute), patch.object(update, 'load_image', return_value='sha256:new'), patch.object(updater, 'command', side_effect=[{'fence': 9}, {'backup': 'b1'}, {}]), patch.object(updater, 'dump_database', side_effect=fake_dump), patch.object(updater, 'restart') as restart:
                updater.check(root, V2_MANIFEST)
            restart.assert_called_once()
            self.assertFalse((root / 'pre-update.sql.gz').exists())
            self.assertEqual(updater.state['state'], 'disabled')

    def test_rollback_after_migration_restores_verified_dump_and_holds_on_corrupt_dump(self):
        for corrupt_dump in (False, True):
            with self.subTest(corrupt_dump=corrupt_dump), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                updater = self.updater(root, enabled=True)
                initial = {'services': {r: {'image': 'old'} for r in ('web', 'worker', 'scheduler', 'observation-agent', 'proxy')}}
                (root / 'compose.json').write_text(json.dumps(initial))
                sql_payload = b'-- MariaDB dump\nINSERT INTO t VALUES (1);\n-- Dump completed\n'

                def fake_execute(args, **kwargs):
                    if args[-2:] == ['-r', update.MIGRATIONS_MAP_PROBE]:
                        return CURRENT_PROBE if 'exec' in args else ADDED_PROBE
                    if args[-2:] == ['migrate', '--force']:
                        raise subprocess.CalledProcessError(1, args)
                    return b''

                def fake_dump(path):
                    with gzip.open(path, 'wb') as gz:
                        gz.write(b'corrupted-no-footer' if corrupt_dump else sql_payload)

                restored_bytes = []

                class FakeStdin(io.BytesIO):
                    def close(self):
                        restored_bytes.append(self.getvalue())
                        super().close()

                class FakeProc:
                    def __init__(self, *args, **kwargs):
                        self.stdin = FakeStdin()
                        self.returncode = 0

                    def poll(self):
                        return self.returncode

                    def wait(self, timeout=None):
                        return 0

                with patch.object(update, 'execute', side_effect=fake_execute), patch.object(update, 'load_image', return_value='sha256:new'), patch.object(updater, 'command', side_effect=[{'fence': 9}, {'backup': 'b1'}, {}]), patch.object(updater, 'dump_database', side_effect=fake_dump), patch.object(update.subprocess, 'Popen', side_effect=FakeProc) as popen_mock, patch.object(updater, 'health') as health_mock:
                    updater.check(root, V2_MANIFEST)

                if corrupt_dump:
                    self.assertEqual(updater.state['state'], 'recovery_required')
                    self.assertEqual(updater.state['error'], 'rollback_failed_maintenance_held')
                    self.assertTrue((root / 'pre-update.sql.gz').exists())
                    popen_mock.assert_not_called()
                else:
                    self.assertEqual(updater.state['state'], 'rolled_back')
                    self.assertEqual(restored_bytes, [sql_payload])
                    self.assertFalse((root / 'pre-update.sql.gz').exists())
                    health_mock.assert_called_once_with(updater.state['version'], updater.state.get('source_sha'))
                    self.assertEqual(json.loads((root / 'compose.json').read_text()), initial)
