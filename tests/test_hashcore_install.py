import hashlib
import importlib.util
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

spec = importlib.util.spec_from_file_location('hashcore_install', Path(__file__).resolve().parents[1] / 'scripts/appliance/install-hashcore.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class HashcoreInstallTest(unittest.TestCase):
    def test_verified_archive_installs_only_cli_and_rejects_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'vendor.zip'
            with zipfile.ZipFile(archive, 'w') as package:
                package.writestr('lib/toolkit_cli', b'vendor cli')
                package.writestr('../unexpected', b'ignored')
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            target = root / 'bin/hashcore-toolkit-cli'
            with patch.object(installer, 'SHA256', digest):
                installer.install(archive, target)
                self.assertEqual(target.read_bytes(), b'vendor cli')
                self.assertEqual(target.stat().st_mode & 0o777, 0o755)
                archive.write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'checksum'):
                    installer.install(archive, target)
                self.assertEqual(target.read_bytes(), b'vendor cli')

    def test_download_retries_and_skips_verified_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'vendor.zip'
            with zipfile.ZipFile(archive, 'w') as package:
                package.writestr('lib/toolkit_cli', b'vendor cli')
            raw = archive.read_bytes()
            target = root / 'bin/cli'
            with patch.object(installer, 'SHA256', hashlib.sha256(raw).hexdigest()), \
                    patch.object(installer, 'CLI_SHA256', hashlib.sha256(b'vendor cli').hexdigest()), \
                    patch.object(installer.urllib.request, 'urlopen', side_effect=[OSError('offline'), io.BytesIO(raw)]) as download:
                with self.assertRaises(OSError):
                    installer.ensure_installed(target)
                self.assertFalse(target.exists())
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

            with patch.object(installer, 'SHA256', digest), patch.object(installer.zipfile, 'ZipFile', side_effect=change_source):
                installer.install(archive, root / 'cli')
            self.assertEqual((root / 'cli').read_bytes(), b'verified')


if __name__ == '__main__':
    unittest.main()
