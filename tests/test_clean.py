import unittest
from unittest.mock import Mock

from voice_input_clean import clean_transcription


class CleanTests(unittest.TestCase):
    def test_real_dictation(self):
        for text in ('请在视频结尾写上谢谢观看', '这段字幕由我自己做',
                     '请不吝点赞', '这份讲稿最后一句是订阅我的频道',
                     '谢谢观看', '请在这里写上请不吝点赞订阅转发打赏支持明镜与点点栏目',
                     '今天不用调色。', '我说谢谢观看的时候请切画面', '', '  '):
            with self.subTest(text=text):
                self.assertEqual(clean_transcription(text), text)

    def test_strong_template_after_long_sentence(self):
        tail = '请不吝点赞 订阅 转发 打赏支持明镜与点点栏目'
        self.assertEqual(clean_transcription('就这几个镜头。' + tail, duration=36), '就这几个镜头。')
        self.assertEqual(clean_transcription('就这几个镜头。' + tail, duration=8), '就这几个镜头。' + tail)

    def test_weak_template_requires_acoustic_evidence(self):
        text = '转场再慢一点。谢谢观看'
        self.assertEqual(clean_transcription(text, duration=45), text)
        self.assertEqual(clean_transcription(text, duration=45, suspect_tail='谢谢观看'), '转场再慢一点。')
        self.assertEqual(clean_transcription('请在片尾写上谢谢观看', duration=45,
                                             suspect_tail='谢谢观看'), '请在片尾写上谢谢观看')

    def test_log_contains_no_spoken_words(self):
        log = Mock()
        clean_transcription('这里结束。字幕由小张提供', log, duration=35, suspect_tail='字幕由小张提供')
        self.assertNotIn('小张', str(log.mock_calls))
