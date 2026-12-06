"""Reject PHPUnit skips that wait for an application class already in the tree."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = re.compile(
    r"if\s*\(\s*!\s*class_exists\(\s*(['\"])(?P<class>(?:\\.|[^\\'\"])+)\1\s*\)\s*\)\s*\{\s*\$this->markTestSkipped\(",
    re.S,
)


def stale_class_skips(root):
    findings = []
    tests = root / 'tests'
    if not tests.is_dir():
        return findings
    for path in sorted(tests.rglob('*.php')):
        text = path.read_text(errors='replace')
        for match in SKIP.finditer(text):
            name = match.group('class')
            if not name.startswith('App\\'):
                continue
            relative = Path('app', *name.removeprefix('App\\').split('\\')).with_suffix('.php')
            if not (root / relative).is_file():
                continue
            line = text[:match.start()].count('\n') + 1
            findings.append(
                f'{path.relative_to(root)}:{line}: markTestSkipped waits for {name}, '
                f'which is already {relative}. Delete the class_exists skip so the test runs.'
            )
    return findings


class StalePhpSkipTests(unittest.TestCase):
    def test_skips_do_not_wait_for_classes_already_in_the_tree(self):
        findings = stale_class_skips(ROOT)
        self.assertEqual(findings, [], '\n'.join(findings))


if __name__ == '__main__':
    unittest.main()
