"""Windows 下载、安装和启动入口的黑盒回归。"""
import hashlib
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class SetupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent, prefix='中文 安装 ')
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    @unittest.skipUnless(sys.platform == 'win32', 'Windows')
    def test_launcher_never_falls_back_to_unrelated_global_python(self):
        for filename in ('voice_input_launcher.bat', 'voice_input_launcher.vbs'):
            with self.subTest(filename=filename):
                shutil.copy2(ROOT / filename, self.work)
                command = (['cmd', '/d', '/c'] if filename.endswith('bat') else ['cscript', '//nologo'])
                result = subprocess.run(command + [filename, '--check'], cwd=self.work,
                                        capture_output=True, timeout=10)
                self.assertNotEqual(result.returncode, 0, 'uninstalled must not run global Python')
                self.assertIn(b'install.bat', result.stdout + result.stderr)

    def test_worker_reports_missing_import_before_tray(self):
        starter = ROOT / 'voice_input_start.py'
        self.assertTrue(starter.is_file(), 'Need startup observer for silent import failures')
        shutil.copy2(starter, self.work)
        (self.work / 'voice_input.py').write_text('import missing_for_setup_test', encoding='ascii')
        result = subprocess.run([sys.executable, '-B', '-X', 'utf8', starter.name],
                                cwd=self.work, capture_output=True, timeout=15)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'missing_for_setup_test', result.stdout + result.stderr)

    def test_launcher_distinguishes_tray_from_duplicate(self):
        starter = ROOT / 'voice_input_start.py'
        self.assertTrue(starter.is_file())
        shutil.copy2(starter, self.work)
        for body, expected in [('ready([])', '启动成功'), ('return False', '已在运行')]:
            (self.work / 'voice_input.py').write_text(f'def main(ready): {body}', encoding='ascii')
            result = subprocess.run([sys.executable, '-B', '-X', 'utf8', starter.name],
                                    cwd=self.work, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(expected, result.stdout.decode('utf8'))

    def download(self, data, status, start=0):
        import voice_input_setup as setup
        response = BytesIO(data)
        response.status = status
        response.headers = {'Content-Range': f'bytes {start}-5/6'}
        with patch('urllib.request.urlopen', return_value=response) as op:
            setup.download(self.work / 'model.bin', 6, hashlib.sha256(b'abcdef').hexdigest())
            return op.call_args.args[0]

    def test_resume_only_appends_confirmed_range(self):
        (self.work / 'model.bin.part').write_bytes(b'abc')
        req = self.download(b'def', 206, 3)
        self.assertEqual(req.get_header('Range'), 'bytes=3-')
        self.assertEqual((self.work / 'model.bin').read_bytes(), b'abcdef')

    def test_full_response_replaces_partial(self):
        (self.work / 'model.bin.part').write_bytes(b'xyz')
        self.download(b'abcdef', 200)
        self.assertEqual((self.work / 'model.bin').read_bytes(), b'abcdef')

    def test_corrupt_transfer_is_not_published(self):
        with self.assertRaises(ValueError):
            self.download(b'abcxyz', 200)
        self.assertFalse((self.work / 'model.bin').exists())
        self.download(b'abcdef', 200)
        self.assertEqual((self.work / 'model.bin').read_bytes(), b'abcdef')

    def test_bad_range_cannot_damage_partial(self):
        part = self.work / 'model.bin.part'
        part.write_bytes(b'abc')
        with self.assertRaises(ValueError):
            self.download(b'def', 206, 2)
        self.assertEqual(part.read_bytes(), b'abc')

    def test_existing_nonstandard_weights_are_protected(self):
        path = self.work / 'model.bin'
        path.write_bytes(b'my-own-model')
        with self.assertRaises(FileExistsError):
            self.download(b'abcdef', 200)
        self.assertEqual(path.read_bytes(), b'my-own-model')
