import unittest
from types import SimpleNamespace as Segment
from unittest.mock import Mock

from voice_input_recognition import transcribe_options, render_segments


class RecognitionTests(unittest.TestCase):
    def test_long_only(self):
        self.assertNotIn('word_timestamps', transcribe_options({}, 29.99))
        opts = transcribe_options({'language':'zh', 'hotwords':'x'*301}, 30)
        self.assertNotIn('temperature', transcribe_options({}, 29.99))
        self.assertEqual(opts['temperature'], 0.0)
        self.assertTrue(opts['word_timestamps'])
        self.assertFalse(opts['condition_on_previous_text'])
        self.assertEqual(opts['hallucination_silence_threshold'], 2.0)
        self.assertEqual(len(opts['hotwords']), 300)
        self.assertEqual(opts['language'], 'zh')

    def test_only_weak_isolated_tail(self):
        first = Segment(text='请调整转场。', end=32.0, start=0.)
        tail = Segment(text='谢谢观看', start=34.5, end=36, avg_logprob=-1.5, no_speech_prob=0.85)
        def run():
            return render_segments(iter([first, tail]), 37, str.strip, Mock())
        self.assertEqual(run(), first.text)
        tail.start = 32.1
        self.assertTrue(run().endswith(tail.text))
        tail.start = 34.5
        tail.no_speech_prob, tail.avg_logprob = 0.01, -0.10
        self.assertTrue(run().endswith(tail.text))

    def test_no_speech(self):
        self.assertEqual(render_segments(iter([]), 34, str.strip, Mock()), '')
