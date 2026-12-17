import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import voice_input_config as config


class StorageTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / 'test.json'
        changed = patch.object(config, 'CONFIG_PATH', str(self.path))
        changed.start()
        self.addCleanup(changed.stop)

    def test_preserve_unknown_keys(self):
        old = {'audio': {'max_seconds': 90}, 'custom': 7}
        merged = config.merge_settings(old, {'audio': {'input_device': 2}})
        self.assertEqual(merged['audio']['max_seconds'], 90)
        self.assertEqual(merged['custom'], 7)
        self.assertNotIn('input_device', old['audio'])

    def test_failure_preserves_file(self):
        self.path.write_text('{"original":1}', encoding='utf-8')
        with patch.object(config.os, 'replace', side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                config.save_config({'original': 2})
        self.assertEqual(json.loads(self.path.read_text()), {'original': 1})
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_history(self):
        store = config.History(self.path)
        store.append('private', 2, enabled=False)
        self.assertFalse(self.path.exists())
        for n in range(3):
            store.append(str(n), 1, enabled=True, limit=2)
        self.assertEqual([json.loads(x)['text'] for x in self.path.read_text().splitlines()], ['1','2'])
        store.clear()
        self.assertFalse(self.path.read_bytes())
        store.clear()

    def test_old_general_defaults(self):
        config.save_config({'general': {'save_history': False}})
        current = config.load_config()['general']
        self.assertFalse(current['save_history'])
        self.assertTrue(current['protect_window'])
