import unittest
from unittest.mock import Mock

from voice_input_recognition import DeviceSession


class DeviceTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.notify = Mock()
        self.load = Mock(side_effect=lambda device, compute: device)

    def start(self, device='cuda'):
        return DeviceSession(self.load, device, 'float16' if device == 'cuda' else 'int8',
                             self.notify, Mock(), clock=lambda: self.now)

    def test_retry_only_after_cooldown(self):
        session = self.start()
        infer = Mock(side_effect=[RuntimeError('gpu'), 'cpu output'])
        self.assertEqual(session.run(infer), 'cpu output')
        self.assertEqual(session.run(str), 'cpu')
        self.assertEqual(self.load.call_count, 2)
        self.now = 61
        self.assertEqual(session.run(str), 'cuda')
        self.assertEqual(session.device, 'cuda')
        self.assertEqual(self.notify.call_count, 2)

    def test_startup_gpu_failure_and_repeated_failure(self):
        self.load.side_effect = [RuntimeError(), 'cpu', RuntimeError(), 'cuda']
        session = self.start()
        self.now = 61
        self.assertEqual(session.run(str), 'cpu')
        self.now = 80
        self.assertEqual(session.run(str), 'cpu')
        self.now = 122
        self.assertEqual(session.run(str), 'cuda')

    def test_failed_gpu_probe_keeps_cpu(self):
        self.load.side_effect = [RuntimeError(), 'cpu', 'cuda']
        session = self.start()
        self.now = 61
        self.assertEqual(session.run(Mock(side_effect=[RuntimeError(), 'ok'])), 'ok')
        self.assertEqual(session.device, 'cpu')
        self.assertEqual(self.load.call_count, 3)

    def test_cpu_only(self):
        session = self.start('cpu')
        self.now = 200
        self.assertEqual(session.run(str), 'cpu')
        self.load.assert_called_once_with('cpu', 'int8')
        with self.assertRaises(RuntimeError):
            session.run(Mock(side_effect=RuntimeError()))
