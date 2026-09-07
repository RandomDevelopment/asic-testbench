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

    def test_generated_archive_passes_current_validator(self) -> None:
        roots = (
            ROOT / "previous-work/scripts/full-sanitized",
            ROOT / "previous-work/skills/history/full-sanitized",
        )
        self.assertEqual(SANITIZER.validate_output(roots), [])

    def test_generated_archive_preserves_token_regex(self) -> None:
        path = (
            ROOT
            / "previous-work/scripts/full-sanitized/openclaw-vm111/workspace-scripts/miner_scan.sh"
        )
        self.assertIn("grep -oP '\"token\":\"[^\"]+'", path.read_text())

    def test_does_not_match_pw_inside_name(self) -> None:
        for source in ('stepwise="admin"', 'groupw="public"', '{"groupw": "public"}'):
            with self.subTest(source=source):
                sanitized, counts = SANITIZER.sanitize_text(source)
                self.assertEqual(sanitized, source + "\n")
                self.assertFalse(counts)

    def test_redacts_short_pw_names(self) -> None:
        for source in ('json={"pw": "admin"}', 'DEFAULT_PW="admin"'):
            with self.subTest(source=source):
                sanitized, counts = SANITIZER.sanitize_text(source)
                self.assertNotIn("admin", sanitized)
                self.assertIn("<REDACTED_SECRET>", sanitized)
                self.assertEqual(counts["secret_assignment"], 1)

    def test_redacts_complete_value_with_escaped_quote(self) -> None:
        source = json.dumps({"pw": 'prefix"LEAKED_SUFFIX'})
        sanitized, counts = SANITIZER.sanitize_text(source)
        self.assertEqual(json.loads(sanitized), {"pw": "<REDACTED_SECRET>"})
        self.assertNotIn("LEAKED_SUFFIX", sanitized)
        self.assertEqual(counts["secret_assignment"], 1)

    def test_redacts_complete_identity_with_escaped_quote(self) -> None:
        source = 'serial="prefix\\"LEAKED_SUFFIX"'
        sanitized, counts = SANITIZER.sanitize_text(source)
        self.assertEqual(sanitized, 'serial="<REDACTED_IDENTITY>"\n')
        self.assertNotIn("LEAKED_SUFFIX", sanitized)
        self.assertEqual(counts["identity_assignment"], 1)

    def test_redacts_complete_shell_concatenated_secret(self) -> None:
        sanitized, counts = SANITIZER.sanitize_text("pw='prefix'\\''LEAKED_SUFFIX'")
        self.assertEqual(sanitized, "pw='<REDACTED_SECRET>'\n")
        self.assertEqual(counts["secret_assignment"], 1)

    def test_redacts_complete_shell_concatenated_identity(self) -> None:
        sanitized, counts = SANITIZER.sanitize_text("serial='prefix'\\''LEAKED_SUFFIX'")
        self.assertEqual(sanitized, "serial='<REDACTED_IDENTITY>'\n")
        self.assertEqual(counts["identity_assignment"], 1)

    def test_does_not_redact_quoted_regex_fragment(self) -> None:
        source = "grep -oP '\"token\":\"[^\"]+'"
        sanitized, counts = SANITIZER.sanitize_text(source)
        self.assertEqual(sanitized, source + "\n")
        self.assertFalse(counts)

    def test_redacts_argparse_password_default(self) -> None:
        source = 'parser.add_argument("--password", default="admin")'
        sanitized, counts = SANITIZER.sanitize_text(source)
        self.assertEqual(
            sanitized,
            'parser.add_argument("--password", default="<REDACTED_SECRET>")\n',
        )
        self.assertEqual(counts["cli_secret"], 1)


if __name__ == "__main__":
    unittest.main()
