"""识别参数和句尾证据。输入为 16 kHz、单声道的内存音频。"""
import time

from voice_input_clean import clean_transcription


def transcribe_options(config, duration):
    lang = str(config.get('language') or 'auto').strip().lower()
    options = dict(beam_size=5, vad_filter=True,
                   language=None if lang in ('', 'auto', 'none') else lang)
    hotwords = str(config.get('hotwords') or '').strip()
    if hotwords:
        options['hotwords'] = hotwords[:300]
    if duration >= 30:
        options.update(condition_on_previous_text=False, word_timestamps=True,
                       hallucination_silence_threshold=2.0, temperature=0.0)
    return options


def render_segments(segments, duration, convert, logger):
    items = [s for s in segments if s.text.strip()]
    suspect = ''
    if duration >= 30 and len(items) >= 2:
        last = items[-1]
        if (last.start - items[-2].end >= 2 and
                (last.avg_logprob < -1.0 or last.no_speech_prob > 0.6)):
            suspect = convert(last.text.strip())
    text = convert(' '.join(s.text.strip() for s in items))
    return clean_transcription(text, logger, duration=duration, suspect_tail=suspect)


def recognize(engine, audio, duration, config, convert, logger):
    options = transcribe_options(config, duration)
    try:
        segments, info = engine.transcribe(audio, **options)
    except TypeError as exc:
        if 'unexpected keyword argument' not in str(exc):
            raise
        logger.warning('Older recognizer: retrying basic options')
        segments, info = engine.transcribe(audio, language=options['language'],
                                           beam_size=5, vad_filter=True)
    return render_segments(segments, duration, lambda s: convert(s, info.language), logger)


class DeviceSession:
    """在串行识别线程中试恢复，成功出结果才替换 CPU 实例。"""
    def __init__(self, load, device, compute, notify, logger, clock=time.monotonic):
        self.load, self.notify, self.log = load, notify, logger
        self.clock, self.retry_at = clock, None
        self.device, self.compute = device, compute
        try:
            self.engine = load(device, compute)
        except Exception as error:
            if device == 'cpu' and compute == 'int8':
                raise
            self._fallback(error)

    def _fallback(self, error):
        self.log.warning('Device fallback: %s', type(error).__name__)
        retry = self.device == 'cuda'
        self.engine = self.load('cpu', 'int8')
        self.device = 'cpu'
        if retry:
            self.retry_at = self.clock() + 60
        self.notify('已切换到 CPU，识别可能变慢')

    def run(self, infer):
        if self.retry_at is not None and self.clock() >= self.retry_at:
            candidate = None
            try:
                candidate = self.load('cuda', self.compute)
                output = infer(candidate)
            except Exception as error:
                self.log.warning('GPU retry deferred: %s', type(error).__name__)
                self.retry_at = self.clock() + 60
                candidate = None
            else:
                self.engine, self.device, self.retry_at = candidate, 'cuda', None
                self.notify('显卡识别已恢复')
                return output
        try:
            return infer(self.engine)
        except Exception as error:
            if self.device != 'cuda':
                raise
            self._fallback(error)
        return infer(self.engine)
