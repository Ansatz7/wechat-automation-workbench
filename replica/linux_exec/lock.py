"""保护微信唯一编辑页和对话框状态的跨进程桌面锁。"""
import argparse
from contextlib import contextmanager
import fcntl
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time


class LockBusy(RuntimeError):
    """等待截止后仍被其他进程占用，携带锁文件里的占用者信息。"""

    def __init__(self, pid='未知', script='未知', wait=20):
        self.pid = pid
        self.script = script
        self.wait = wait
        super().__init__(
            f'起始状态错误·取锁·微信正被进程 {pid}（{script}）占用，'
            f'等待 {wait:g} 秒仍未释放'
        )


class _SystemClock:
    # 与驱动 Clock 的 now()/sleep() 契约一致，不依赖尚未落地的驱动模块。
    def now(self):
        return time.monotonic()

    def sleep(self, seconds):
        time.sleep(seconds)


def _read_owner(handle):
    try:
        handle.seek(0)
        owner = json.loads(handle.read())
        if not isinstance(owner, dict):
            return '未知', '未知'
        pid = owner.get('pid')
        script = owner.get('script')
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
            pid = '未知'
        if not isinstance(script, str) or not script.strip():
            script = '未知'
        # 保证 stderr 仍是一行；只显示脚本名，不显示路径或参数。
        script = Path(script).name.replace('\n', ' ').replace('\r', ' ')
        return pid, script
    except (OSError, ValueError):
        return '未知', '未知'


@contextmanager
def desktop_lock(path=None, wait=20, clock=None, script_name=None):
    """整个执行过程持锁；退出或异常时释放，等待可注入假时钟。"""
    if not math.isfinite(wait) or wait < 0:
        raise ValueError('等待秒数必须是非负有限数')
    clock = clock if clock is not None else _SystemClock()
    path = Path(path) if path is not None else Path(__file__).resolve().parent.parent / '.wechat-desktop.lock'
    deadline = clock.now() + wait
    # 不能以 w 模式打开：竞争者不得清掉正在持锁者的信息。
    # Python 默认将此文件描述符设为不可继承。
    with path.open('a+', encoding='utf-8') as handle:
        while True:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                remaining = deadline - clock.now()
                if remaining <= 0:
                    pid, script = _read_owner(handle)
                    raise LockBusy(pid, script, wait) from None
                clock.sleep(min(0.5, remaining))
        try:
            owner = {
                'pid': os.getpid(),
                'script': Path(script_name if script_name is not None else sys.argv[0]).name,
                'started': time.time(),
            }
            handle.seek(0)
            handle.truncate()
            json.dump(owner, handle, ensure_ascii=False)
            handle.flush()
            yield
        finally:
            # 不删除锁文件，否则其他进程可能锁在不同的 inode 上。
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def main(argv=None, *, path=None, clock=None):
    parser = argparse.ArgumentParser(description='持有微信桌面锁期间运行命令')
    parser.add_argument('--wait', type=float, default=20)
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command
    if command and command[0] == '--':
        command = command[1:]
    if not command:
        parser.error('请在 -- 后指定命令')
    if not math.isfinite(args.wait) or args.wait < 0:
        parser.error('等待秒数必须是非负有限数')
    try:
        with desktop_lock(path, args.wait, clock, script_name=command[0]):
            result = subprocess.run(command, close_fds=True)
            # shell 退出码表达被信号结束的命令为 128 + 信号号。
            return result.returncode if result.returncode >= 0 else 128 - result.returncode
    except LockBusy as exc:
        print(str(exc), file=sys.stderr)
        return 10


if __name__ == '__main__':
    sys.exit(main())
