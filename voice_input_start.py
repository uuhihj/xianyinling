"""等托盘真正可见再关闭启动窗口；启动后监视进程随即退出。"""
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback

ROOT = Path(__file__).resolve().parent


def worker(report):
    def send(message):
        staging = report.with_suffix('.writing')
        try:
            staging.write_text(message, encoding='utf8')
            staging.replace(report)
        except FileNotFoundError:  # 启动窗口已关闭，应用仍可使用
            pass

    def ready(failed):
        text = '启动成功！请在右下角或 ^ 中找绿色圆点。'
        if failed:
            text += ' 快捷键未能注册，请右键绿点 → 设置：' + ', '.join(failed)
        send(text)

    try:
        import voice_input
        if voice_input.main(ready) is False:
            send('衔音令已在运行或加载中。请查看右下角 ^ 中的绿色圆点。')
    except BaseException:
        send('ERROR\n' + traceback.format_exc())
        return 1
    return 0


def start():
    with tempfile.TemporaryDirectory(prefix='voice-start-') as tmp:
        report = Path(tmp) / 'startup.txt'
        exe = Path(sys.executable).with_name('pythonw.exe')
        process = subprocess.Popen([str(exe), '-E', '-B', '-X', 'utf8', str(Path(__file__).resolve()),
                                    '--worker', str(report)], cwd=ROOT, close_fds=True)
        deadline = time.monotonic() + 120
        while not report.exists() and process.poll() is None:
            if time.monotonic() >= deadline:
                raise RuntimeError('加载超过两分钟，进程仍在运行。请先检查托盘和可用内存。')
            time.sleep(.15)
        if not report.exists():
            raise RuntimeError(f'程序提前退出（代码 {process.returncode}），请重新安装并检查 VC++ 运行库。')
        message = report.read_text(encoding='utf8')
        if message.startswith('ERROR\n'):
            raise RuntimeError(message[6:])
        return message


if __name__ == '__main__':
    if sys.argv[1:2] == ['--worker']:
        sys.exit(worker(Path(sys.argv[2])))
    try:
        message = start()
        if '--quiet' not in sys.argv:
            print(message)
    except Exception as error:
        sys.exit(f'启动失败：{error}\n请重新运行首次安装，并保留此窗口的错误信息。')
