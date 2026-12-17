"""每次按键使用独立录音缓冲；只有一个消费者能识别和上屏。"""
from queue import Queue
from threading import Event, Lock, Thread


class Recording:
    def __init__(self, window):
        self.window = window
        self.closed = Event()
        self._lock = Lock()
        self._chunks = []

    def capture(self, data, frames, timing, status):
        with self._lock:
            if not self.closed.is_set():
                self._chunks.append(data.copy())

    def stop(self):
        with self._lock:
            self.closed.set()
            chunks, self._chunks = self._chunks, []
            return chunks


class SerialJobs:
    def __init__(self, on_error, on_idle=None):
        self._jobs = Queue()
        self._error = on_error
        self._idle = on_idle
        Thread(target=self._run, name='voice-output', daemon=True).start()

    def submit(self, callback, *args):
        self._jobs.put((callback, args))

    def wait(self):
        self._jobs.join()

    def busy(self):
        with self._jobs.mutex:
            return bool(self._jobs.unfinished_tasks)

    def _run(self):
        while True:
            callback, args = self._jobs.get()
            try:
                callback(*args)
            except Exception as exc:
                self._error(exc)
            finally:
                del callback, args
                self._jobs.task_done()
            if self._idle and not self.busy():
                try:
                    self._idle()
                except Exception as exc:
                    self._error(exc)


def output_guarded(text, target, protect, foreground, keyboard, pause):
    for _ in range(50):
        if not keyboard.is_pressed('alt') and not keyboard.is_pressed('ctrl'):
            break
        pause(0.02)
    else:
        return False
    pause(0.1)
    if protect and (not target or foreground() != target):
        return False
    keyboard.write(text)
    return True
