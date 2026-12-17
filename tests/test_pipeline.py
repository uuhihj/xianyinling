import threading
import unittest
from unittest.mock import Mock
from voice_input_pipeline import SerialJobs, Recording, output_guarded


class PipelineTests(unittest.TestCase):
    def test_order_after_failure(self):
        seen, started, release = [], threading.Event(), threading.Event()
        on_error = Mock()
        jobs = SerialJobs(on_error)
        def slow():
            started.set()
            release.wait(2)
            seen.append('A')
        jobs.submit(slow)
        self.assertTrue(started.wait(1))
        jobs.submit(lambda: 1 / 0)
        jobs.submit(seen.append, 'B')
        self.assertEqual(seen, [])
        release.set()
        jobs.wait()
        self.assertEqual(seen, ['A', 'B'])
        on_error.assert_called_once()
        self.assertFalse(jobs.busy())

    def test_late_frames_go_nowhere(self):
        first, second = Recording(10), Recording(20)
        first.capture([1], 1, None, None)
        chunks = first.stop()
        first.capture([9], 1, None, None)
        second.capture([2], 1, None, None)
        self.assertEqual(chunks, [[1]])
        self.assertEqual(second.stop(), [[2]])

    def test_guard(self):
        for target, now, enabled, expected in [(5, 5, True, True), (5, 7, True, False),
                (0, 7, True, False), (7, 0, True, False), (5, 7, False, True)]:
            with self.subTest(target=target, now=now, enabled=enabled):
                kb = Mock()
                kb.is_pressed.return_value = False
                self.assertEqual(output_guarded('测试', target, enabled, lambda: now, kb, lambda _: None), expected)
                self.assertEqual(kb.write.called, expected)

    def test_focus_changed_during_key_release(self):
        kb = Mock()
        kb.is_pressed.side_effect = [True, False, False]
        current = [1]
        ok = output_guarded('测试', 1, True, lambda: current[0], kb, lambda _: current.__setitem__(0, 2))
        self.assertFalse(ok)
        kb.write.assert_not_called()

    def test_modifiers_held_never_force_type(self):
        kb = Mock()
        kb.is_pressed.return_value = True
        self.assertFalse(output_guarded('测试', 1, True, lambda: 1, kb, lambda _: None))
        kb.write.assert_not_called()
