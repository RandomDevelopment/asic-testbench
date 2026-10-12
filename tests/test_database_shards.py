"""Database sharding retains every method and all of its datasets exactly once."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DatabaseShards(unittest.TestCase):
    def run_selector(self, xml, index, total):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            inventory = directory / 'inventory.xml'
            selection = directory / 'selection.json'
            inventory.write_text(xml)
            result = subprocess.run(['php', str(ROOT / 'scripts/testing/database-shard.php'), str(inventory), str(index), str(total), str(selection)], capture_output=True, text=True)
            return result, json.loads(selection.read_text()) if selection.exists() else None

    def test_partitions_are_complete_disjoint_and_keep_datasets_together(self):
        ids = ['Tests\\Database\\Alpha::test_first', 'Tests\\Database\\Alpha::test_second#0', 'Tests\\Database\\Alpha::test_second#1', 'Tests\\Database\\Beta::test_third']
        xml = '<testSuite xmlns="https://xml.phpunit.de/testSuite"><tests><testClass>'+''.join(f'<testMethod id="{name}"/>' for name in reversed(ids))+'</testClass></tests></testSuite>'
        partitions = []
        for index in (1, 2):
            result, selection = self.run_selector(xml, index, 2)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(result.stdout.startswith('~^'))
            self.assertEqual(selection['discovered'], len(ids))
            partitions.append(selection['selected'])
        self.assertEqual(sorted(partitions[0]+partitions[1]), sorted(ids))
        self.assertFalse(set(partitions[0]) & set(partitions[1]))
        self.assertTrue(any(set(ids[1:3]).issubset(part) for part in partitions))

    def test_invalid_inventory_and_shards_fail_closed(self):
        for xml, index, total in [('<broken>', 1, 2), ('<testSuite/>', 1, 2), ('<testSuite/>', 0, 2), ('<testSuite/>', 1, 3), ('<!DOCTYPE testSuite [<!ENTITY x SYSTEM "file:///etc/passwd">]><testSuite/>', 1, 2)]:
            result, selection = self.run_selector(xml, index, total)
            self.assertNotEqual(result.returncode, 0)
            self.assertIsNone(selection)
            self.assertEqual(result.stdout, '')


if __name__ == '__main__':
    unittest.main()
