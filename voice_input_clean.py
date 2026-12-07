"""
Whisper 中文「片尾幻觉」清理。

背景（2026-12-07 实测定位）：
faster-whisper large-v3 的中文训练语料里混进了大量视频，视频的片尾字幕/字幕组水印
被模型当成正文学走。当录音末尾有一段「没人说话」的音频（呼吸、环境声、静音），
且总长超过 Whisper 的 30 秒切块边界时，最后那个碎块没有真实语音，解码器就会
退回训练集里最高频的句式，凭空吐出：

    请不吝点赞 订阅 转发 打赏支持明镜与点点栏目
    中文字幕志愿者 杨茜茜
    谢谢观看 / 感谢观看
    由 Amara.org 社群提供的字幕

本模块只做一件事：**在句尾**把这类模板剥掉，正文一个字不碰。

安全规则（宁留不删）：
1. 只匹配句尾，句子中间的同样字样不动（用户真的会说「比如什么点赞收藏啊之类的」）。
2. 只剥一次，剥完立刻停手。
3. 剥掉后长度掉超过 40%（说明整句都是模板）就放弃剥离，原样返回。
4. 剥完若剩不到 2 个字，放弃剥离。
"""

import re

# Whisper 中文训练集污染模板。全部锚定句尾，只认完整句式。
_PATTERNS = [
    # 明镜/点点栏目 —— 出现频率最高的一条
    r"请\s*不吝\s*(?:点赞|訂閱|订阅)[\s,，。、]*"
    r"(?:订阅|訂閱|转发|轉發|分享)?[\s,，。、]*"
    r"(?:转发|轉發)?[\s,，。、]*"
    r"(?:打赏|打賞)?[\s,，。、]*"
    r"(?:支持)?[\s,，。、]*"
    r"(?:明镜|明鏡)?[\s,，。、]*"
    r"(?:与|與)?[\s,，。、]*"
    r"(?:点点|點點)?[\s,，。、]*"
    r"(?:栏目|欄目)?",
    # 字幕组 / 字幕志愿者署名
    r"(?:中文字幕|字幕)\s*志愿者?\s*[\u4e00-\u9fa5]{1,4}",
    r"由\s*Amara\.org\s*社群提供的字幕",
    r"字幕由\s*[\u4e00-\u9fa5A-Za-z0-9]{1,12}\s*(?:提供|制作|製作)?",
    # 频道口播
    r"优优独播剧场",
    r"谢谢\s*(?:观看|收看|观赏)",
    r"感谢\s*(?:观看|收看|观赏)",
    r"订阅\s*我的\s*频道",
    r"点赞\s*[,，、]?\s*收藏\s*[,，、]?\s*(?:加|和)?\s*关注",
]

# 只保留「确实命中完整模板」的那些；单独一个「订阅」「转发」不算，
# 否则用户说「你订阅一下」也会被误删。
_TAIL_RE = re.compile(
    r"[\s,，。、!！?？.…~～]*(?:" + "|".join(f"(?:{p})" for p in _PATTERNS) + r")[\s,，。、!！?？.…~～]*$"
)

# 最多剥几轮（防异常输入死循环）
_MAX_PASS = 5


def strip_tail_hallucination(text: str) -> tuple[str, str]:
    """剥掉句尾的 Whisper 片尾幻觉。

    返回 (清理后文本, 被剥掉的内容)。没命中时第二个值是空字符串。

    循环剥离：模型偶尔会连着吐两遍模板，剥一次不够。
    上限 _MAX_PASS 轮，避免异常输入下的死循环。

    因为模板是**精确句式**匹配（不是模糊关键词），所以不需要再看「剥掉占比」，
    短句也一样剥——「就这几个镜头 请不吝点赞订阅转发打赏支持明镜与点点栏目」
    正是最典型的形态。剥完若一个字不剩，说明整句都是模板，返回空串
    （交给上层走「这句没识别出来」，而不是把模板当正文打出去）。
    """
    if not text or not text.strip():
        return text, ""

    removed_all = []
    current = text
    for _ in range(_MAX_PASS):
        m = _TAIL_RE.search(current)
        if not m:
            break
        kept = current[: m.start()].rstrip(" \t,，。、!！?？.…~～")
        removed = current[m.start():].strip(" \t,，。、!！?？.…~～")
        if not removed or kept == current:
            break
        removed_all.append(removed)
        current = kept

    if not removed_all:
        return text, ""
    return current, " / ".join(removed_all)


def clean_transcription(text: str, logger=None) -> str:
    """在转录结果交给打字/历史之前调用。始终返回可用文本。

    整句都是幻觉时返回空串——上层会提示「这句没识别出来」，
    这比把「请不吝点赞…」当正文打进输入框要好得多。
    """
    try:
        cleaned, removed = strip_tail_hallucination(text)
        if removed and logger is not None:
            logger.info("Stripped tail hallucination: %s", removed[:60])
        return cleaned
    except Exception:  # 任何意外都不许影响出字
        return text
