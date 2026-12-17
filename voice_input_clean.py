"""只清理长语音中有依据的片尾模板；无法判断时保留原文。"""
import re


_SEP = r"[\s,，。、!！?？.…~～]*"
_SIGNATURE = _SEP.join(('请不吝', '点赞', '订阅', '转发', '打赏', '支持', '明镜', '与', '点点', '栏目'))
_WEAK = (
    r"(?:中文字幕|字幕)志愿者\s*[\u4e00-\u9fff]{2,4}",
    r"由\s*Amara\.org\s*社群提供的字幕",
    r"字幕由\s*[\u4e00-\u9fffA-Za-z0-9]{1,12}\s*(?:提供|制作)",
    r"优优独播剧场", r"(?:谢谢|感谢)\s*(?:观看|收看|观赏)", r"订阅\s*我的\s*频道",
    r"点赞\s*[,，、]?\s*收藏\s*[,，、]?\s*(?:加|和)?\s*关注",
)
_TAIL = re.compile('(?:(?P<signature>' + _SIGNATURE + ')|' + '|'.join(_WEAK) + ')' + _SEP + r'\Z')
_QUOTE = re.compile(r'(?:写|说|加|打|留|读|念|台词|文案|结尾|最后一句|改成|换成|内容是|引用|比如|例子|包括|叫做|输入|字幕|翻译|输出|原话|是)[^。！？]{0,10}$')


def strip_tail_hallucination(text, *, duration=0.0, suspect_tail=''):
    if not text or duration < 30:
        return text, ''
    current = text
    for _ in range(5):
        match = _TAIL.search(current)
        if not match:
            break
        prefix = current[:match.start()].rstrip()
        if not prefix or _QUOTE.search(prefix.rstrip('。，、！？!?:：…“「『\" ')):
            break
        if not match.group('signature') and match.group().strip() != suspect_tail.strip():
            break
        current = prefix
        suspect_tail = ''
    return current, text[len(current):]


def clean_transcription(text, logger=None, *, duration=0.0, suspect_tail=''):
    try:
        kept, removed = strip_tail_hallucination(text, duration=duration, suspect_tail=suspect_tail)
        if removed and logger:
            logger.info('Filtered tail chars=%d', len(removed))
        return kept
    except Exception:
        return text
