import os
import sys
import unittest
from unittest.mock import Mock, patch

from voice_input_config import DEFAULT_CONFIG, merge_settings


@unittest.skipUnless(sys.platform == 'win32', 'Windows desktop')
class SettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ['QT_QPA_PLATFORM'] = 'offscreen'
        import voice_input_settings_pyside as ui
        cls.ui = ui
        cls.app = ui.QApplication.instance() or ui.QApplication([])
        assert cls.app.platformName() == 'offscreen'

    def setUp(self):
        self.saved, self.clear = Mock(), Mock()
        self.config = merge_settings(DEFAULT_CONFIG, {'audio': {'max_seconds': 90}, 'extra': True})
        with patch.object(self.ui, 'autostart_is_enabled', return_value=False), \
                patch('sounddevice.query_devices', return_value=[]):
            self.win = self.ui.GlassSettingsWindow(self.config, self.saved, self.clear)
        self.addCleanup(self.win.deleteLater)
        self.win._switch_tab('general')

    def test_clear_cancel_and_confirm(self):
        box = self.ui.QMessageBox
        with patch.object(box, 'question', side_effect=[box.No, box.Yes]) as ask:
            self.win._clear_btn.click()
            self.clear.assert_not_called()
            self.win._clear_btn.click()
            self.clear.assert_called_once()
            self.assertEqual(ask.call_args.args[-1], box.No)

    def test_toggle_and_save(self):
        self.assertTrue(self.win._protect_cb.isChecked())
        self.win._protect_cb.click()
        self.win._history_cb.click()
        with patch.object(self.ui, 'QTimer'):
            self.win._save_settings()
        result = self.saved.call_args.args[0]
        self.assertFalse(result['general']['protect_window'])
        self.assertFalse(result['general']['save_history'])
        self.assertEqual(result['audio']['max_seconds'], 90)
        self.assertTrue(result['extra'])
        self.assertTrue(self.config['general']['protect_window'])

    def test_failed_save(self):
        self.saved.side_effect = PermissionError
        with patch.object(self.ui.QMessageBox, 'warning') as warning, patch.object(self.ui, 'QTimer') as timer:
            self.win._save_settings()
            warning.assert_called_once()
            timer.singleShot.assert_not_called()
