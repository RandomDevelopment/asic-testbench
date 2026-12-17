import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import zipfile

spec = importlib.util.spec_from_file_location('hashcore_install', Path(__file__).resolve().parents[1] / 'scripts/appliance/install-hashcore.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class HashcoreInstallTest(unittest.TestCase):
    def test_metadata_rejects_unapproved_host(self):
        record = installer.metadata()
        record['url'] = 'https://example.invalid/' + record['filename']
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'metadata.json'
            path.write_text(json.dumps(record))
            with patch.object(installer, 'METADATA', path), self.assertRaisesRegex(ValueError, 'URL'):
                installer.metadata()

    def test_download_pins_peer_and_rejects_redirect(self):
        record = installer.metadata()
        raw = MagicMock()
        raw.getpeername.return_value = ('203.0.113.8', 443)
        context = MagicMock()
        context.wrap_socket.return_value = raw
        def admitted(_purpose, _host, _port, _addresses, deadline, _command, peer=None):
            return deadline, installer.MAX_ARCHIVE + 131072
        with patch.object(installer, 'public_addresses', return_value=['203.0.113.8']), \
                patch.object(installer, 'admit_destination', side_effect=admitted) as admit, \
                patch.object(installer, 'policy_command', return_value=['php', '/policy']) as policy, \
                patch.object(installer.socket, 'create_connection', return_value=raw) as connect, \
                patch.object(installer.ssl, 'create_default_context', return_value=context), \
                patch.object(installer.http.client, 'HTTPSConnection') as connection, \
                patch.object(installer.http.client, 'HTTPResponse') as incoming:
            response = incoming.return_value.__enter__.return_value
            response.status = 302
            with self.assertRaisesRegex(ValueError, 'rejected'):
                installer.download(record, io.BytesIO())
            connect.assert_called_once_with(('203.0.113.8', 443), timeout=unittest.mock.ANY)
            policy.assert_called_once_with(installer.release_dir, Path('/var/lib/testbench/instance'))
            self.assertEqual(admit.call_count, 2)
            self.assertEqual(admit.call_args.args[-1], ['203.0.113.8', 443])
            context.wrap_socket.assert_called_once_with(raw, server_hostname='hashcore.s3.eu-central-1.amazonaws.com')
            connection.return_value.request.assert_called_once()

    def test_verified_archive_installs_only_cli_and_rejects_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'vendor.zip'
            with zipfile.ZipFile(archive, 'w') as package:
                package.writestr('lib/toolkit_cli', b'vendor cli')
                package.writestr('../unexpected', b'ignored')
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            target = root / 'bin/hashcore-toolkit-cli'
            with patch.object(installer, 'metadata', return_value={**installer.metadata(), 'archive_sha256': digest,
                                                                  'cli_sha256': hashlib.sha256(b'vendor cli').hexdigest()}):
                installer.install(archive, target)
                self.assertEqual(target.read_bytes(), b'vendor cli')
                self.assertEqual(target.stat().st_mode & 0o777, 0o755)
                archive.write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'checksum'):
                    installer.install(archive, target)
                self.assertEqual(target.read_bytes(), b'vendor cli')

    def test_archive_with_wrong_recorded_cli_hash_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'vendor.zip'
            with zipfile.ZipFile(archive, 'w') as package:
                package.writestr('lib/toolkit_cli', b'vendor cli')
            record = {**installer.metadata(), 'archive_sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
                      'cli_sha256': '0' * 64}
            with patch.object(installer, 'metadata', return_value=record), self.assertRaisesRegex(ValueError, 'CLI checksum'):
                installer.install(archive, root / 'cli')
            self.assertFalse((root / 'cli').exists())

    def test_download_retries_and_skips_verified_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'vendor.zip'
            with zipfile.ZipFile(archive, 'w') as package:
                package.writestr('lib/toolkit_cli', b'vendor cli')
            raw = archive.read_bytes()
            target = root / 'bin/cli'
            record = {**installer.metadata(), 'archive_sha256': hashlib.sha256(raw).hexdigest(),
                      'cli_sha256': hashlib.sha256(b'vendor cli').hexdigest()}
            def fetch(_record, output):
                output.write(raw)
            with patch.object(installer, 'metadata', return_value=record), \
                    patch.object(installer, 'download', side_effect=[OSError('offline'), fetch]) as download:
                with self.assertRaises(OSError):
                    installer.ensure_installed(target)
                self.assertFalse(target.exists())
                download.side_effect = fetch
                installer.ensure_installed(target)
                installer.ensure_installed(target)
                self.assertEqual(target.read_bytes(), b'vendor cli')
                self.assertEqual(download.call_count, 2)

    def test_archive_change_after_verification_does_not_change_extracted_binary(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'vendor.zip'
            with zipfile.ZipFile(archive, 'w') as package:
                package.writestr('lib/toolkit_cli', b'verified')
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            original_zipfile = zipfile.ZipFile

            def change_source(snapshot):
                archive.write_bytes(b'replaced')
                return original_zipfile(snapshot)

            with patch.object(installer, 'metadata', return_value={**installer.metadata(), 'archive_sha256': digest,
                                                                  'cli_sha256': hashlib.sha256(b'verified').hexdigest()}), patch.object(installer.zipfile, 'ZipFile', side_effect=change_source):
                installer.install(archive, root / 'cli')
            self.assertEqual((root / 'cli').read_bytes(), b'verified')


if __name__ == '__main__':
    unittest.main()
