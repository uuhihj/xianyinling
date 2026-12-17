import tempfile
from pathlib import Path
import unittest
from zipfile import ZipFile


class PackageTests(unittest.TestCase):
    def test_distribution_includes_entrypoints_but_no_user_state(self):
        root = Path(__file__).resolve().parents[1]
        self.assertTrue((root / 'package_windows.py').is_file(), 'Missing clean archive builder')
        from package_windows import build
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            folder = Path(tmp)
            runtime = folder / 'runtime'
            runtime.mkdir()
            for name in ('python.exe', 'pythonw.exe', 'LICENSE.txt', 'python312.dll'):
                (runtime / name).write_bytes(b'test')
            archive = folder / 'test.zip'
            build(runtime, archive)
            with ZipFile(archive) as package:
                files = set(package.namelist())
                self.assertTrue({'01_首次安装.bat','02_启动衔音令.bat','00_先读我.txt',
                                 'app/runtime/python.exe','app/voice_input_setup.py',
                                 'app/voice_input_start.py','app/voice_input.py'} <= files)
                for file in files:
                    self.assertFalse(set(Path(file).parts) & {'history.jsonl','voice_input_config.json',
                                                            '.venv','models','.install-tmp','.git'})
