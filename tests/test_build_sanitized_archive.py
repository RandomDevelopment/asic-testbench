from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools/import/build-sanitized-archive.py"
SPEC = importlib.util.spec_from_file_location("build_sanitized_archive", SCRIPT)
assert SPEC and SPEC.loader
SANITIZER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SANITIZER)


class SanitizerTests(unittest.TestCase):
    def test_manifest_uses_current_sanitizer_version(self) -> None:
        manifest = json.loads(
            (ROOT / "previous-work/SANITIZATION-MANIFEST.json").read_text()
        )
        self.assertEqual(manifest["sanitizer_version"], SANITIZER.SANITIZER_VERSION)

    def test_does_not_match_pw_inside_name(self) -> None:
        sanitized, counts = SANITIZER.sanitize_text('stepwise="admin"')
        self.assertEqual(sanitized, 'stepwise="admin"\n')
        self.assertFalse(counts)

    def test_redacts_short_pw_names(self) -> None:
        for source in ('json={"pw": "admin"}', 'DEFAULT_PW="admin"'):
            with self.subTest(source=source):
                sanitized, counts = SANITIZER.sanitize_text(source)
                self.assertNotIn("admin", sanitized)
                self.assertIn("<REDACTED_SECRET>", sanitized)
                self.assertEqual(counts["secret_assignment"], 1)


if __name__ == "__main__":
    unittest.main()
