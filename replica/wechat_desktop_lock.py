"""朋友圈和消息工作台共用的跨进程桌面锁。"""
from contextlib import contextmanager
from pathlib import Path
import msvcrt


@contextmanager
def desktop_lock():
    path = Path(__file__).parent / '.wechat-desktop.lock'
    with path.open('a+b') as handle:
        handle.seek(0)
        if not handle.read(1):
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError('微信正在被另一个工作台操作，请稍后重试') from exc
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
