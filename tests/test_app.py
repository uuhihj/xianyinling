import importlib
import logging
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from voice_input_config import DEFAULT_CONFIG, History, merge_settings
from voice_input_pipeline import Recording, SerialJobs


@unittest.skipUnless(sys.platform == 'win32', 'Windows desktop')
class AppTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cfg = merge_settings(DEFAULT_CONFIG, {'general': {'save_history': False}})
        with patch('voice_input_config.load_config', return_value=self.cfg), \
                patch('tempfile.gettempdir', return_value=str(self.root)), \
                patch('logging.basicConfig'):
            self.app = importlib.import_module('voice_input')
        app = self.app
        self.addCleanup(sys.modules.pop, 'voice_input', None)
        self.addCleanup(app._log_handler.close)
        logger = logging.Logger('voice_input')
        logger.addHandler(app._log_handler)
        app.log = logger
        app._history = History(self.root / 'history.jsonl')
        app._foreground = Mock(return_value=22)
        app.keyboard = Mock()
        app.keyboard.is_pressed.return_value = False
        app._toast_async = Mock()
        app._transcribe_with_fallback = Mock(return_value='私密测试用句XYZ')
        self.errors = Mock()
        app._jobs = SerialJobs(self.errors)

    def test_guard_and_retype(self):
        app = self.app
        app._active = Recording(11)
        app.recording = True
        app._active.capture(app.np.zeros((32000, 1), dtype='float32'), 32000, None, None)
        app.stop_recording_and_transcribe()
        app._jobs.wait()
        self.errors.assert_not_called()
        audio, seconds = app._transcribe_with_fallback.call_args.args
        self.assertEqual((audio.shape, seconds), ((32000,), 2))
        app.keyboard.write.assert_not_called()
        self.assertFalse(app._history.path.exists())
        app._retype_last()
        app._jobs.wait()
        app.keyboard.write.assert_called_once_with('私密测试用句XYZ')
        self.assertNotIn('私密测试用句XYZ', Path(app.LOG_FILE).read_text(encoding='utf-8'))
        app._clear_history()
        self.assertFalse(app._last_text)

    def test_failure_does_not_change_config(self):
        app = self.app
        with patch.object(app, 'save_config', side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                app.on_settings_saved({'general': {'save_history': True}})
        self.assertFalse(app._config['general']['save_history'])
