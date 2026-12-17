import tempfile
import unittest
from pathlib import Path

from voice_input_check import check_model


class InstallTests(unittest.TestCase):
    def test_missing_or_incomplete_weights(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temp:
            folder = Path(temp)
            with self.assertRaises(FileNotFoundError):
                check_model(folder)
            for name in ('config.json', 'tokenizer.json', 'vocabulary.json'):
                (folder / name).write_text('{}', encoding='utf-8')
            (folder / 'model.bin').write_bytes(b'incomplete')
            with self.assertRaises(ValueError):
                check_model(folder)
