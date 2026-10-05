"""只用临时锁文件和虚构命令，不操作微信，也不真睡眠。"""
from contextlib import redirect_stderr
import fcntl
import io
import json
import os
from pathlib import Path
import selectors
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from linux_exec.lock import LockBusy, desktop_lock, main


class FakeClock:
    def __init__(self):
        self.elapsed = 0
        self.sleeps = []
        self.on_sleep = None

    def now(self):
        return self.elapsed

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.elapsed += seconds
        if self.on_sleep:
            self.on_sleep()


HOLDER = '''
import sys
from linux_exec.lock import desktop_lock
with desktop_lock(sys.argv[1], wait=0, script_name='虚构持锁脚本'):
    print('ready', flush=True)
    sys.stdin.readline()
'''


class DesktopLockTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / '.wechat-desktop.lock'

    def start_holder(self):
        replica = Path(__file__).resolve().parents[2]
        env = dict(os.environ, PYTHONPATH=str(replica))
        process = subprocess.Popen(
            [sys.executable, '-c', HOLDER, str(self.path)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, env=env,
        )
        self.addCleanup(self.stop_holder, process)
        # 通过管道同步，不靠真 sleep；超时只作为防挂死的保护。
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            self.assertTrue(selector.select(timeout=5), '持锁进程未就绪')
        self.assertEqual(process.stdout.readline().strip(), 'ready')
        return process

    @staticmethod
    def stop_holder(process):
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=5)

    def test_acquire_release_reacquire_and_metadata(self):
        with desktop_lock(self.path, wait=0, script_name='/虚构目录/测试脚本'):
            owner = json.loads(self.path.read_text(encoding='utf-8'))
            self.assertEqual(set(owner), {'pid', 'script', 'started'})
            self.assertEqual(owner['pid'], os.getpid())
            self.assertEqual(owner['script'], '测试脚本')
            self.assertIsInstance(owner['started'], (int, float))
            with self.assertRaises(LockBusy):
                with desktop_lock(self.path, wait=0):
                    self.fail('竞争者不应拿到锁')
            self.assertEqual(json.loads(self.path.read_text(encoding='utf-8')), owner)
        with desktop_lock(self.path, wait=0):
            pass

    def test_exception_releases_lock(self):
        with self.assertRaisesRegex(RuntimeError, '虚构异常'):
            with desktop_lock(self.path, wait=0):
                raise RuntimeError('虚构异常')
        with desktop_lock(self.path, wait=0):
            pass

    def test_two_processes_contend_and_show_owner(self):
        process = self.start_holder()
        with self.assertRaises(LockBusy) as caught:
            with desktop_lock(self.path, wait=0):
                self.fail('第二个进程不应拿到锁')
        self.assertEqual(caught.exception.pid, process.pid)
        self.assertEqual(caught.exception.script, '虚构持锁脚本')
        self.assertIn(str(process.pid), str(caught.exception))
        self.assertIn('虚构持锁脚本', str(caught.exception))

    def test_kill_owner_releases_immediately(self):
        process = self.start_holder()
        process.kill()
        process.wait(timeout=5)
        clock = FakeClock()
        with desktop_lock(self.path, wait=0, clock=clock):
            pass
        self.assertEqual(clock.sleeps, [])

    def test_wait_twenty_seconds_on_fake_clock(self):
        clock = FakeClock()
        with desktop_lock(self.path, wait=0, script_name='虚构脚本'):
            with self.assertRaises(LockBusy) as caught:
                with desktop_lock(self.path, clock=clock):
                    self.fail('不应拿到锁')
        self.assertEqual(clock.elapsed, 20)
        self.assertEqual(clock.sleeps, [0.5] * 40)
        self.assertEqual(caught.exception.wait, 20)
        self.assertEqual(str(caught.exception),
                         f'起始状态错误·取锁·微信正被进程 {os.getpid()}（虚构脚本）占用，等待 20 秒仍未释放')

    def test_fractional_wait_does_not_overshoot(self):
        clock = FakeClock()
        with desktop_lock(self.path, wait=0):
            with self.assertRaises(LockBusy):
                with desktop_lock(self.path, wait=0.75, clock=clock):
                    pass
        self.assertEqual(clock.sleeps, [0.5, 0.25])
        self.assertEqual(clock.elapsed, 0.75)

    def test_release_during_wait_allows_retry(self):
        owner = desktop_lock(self.path, wait=0)
        owner.__enter__()
        clock = FakeClock()
        def release():
            owner.__exit__(None, None, None)
            clock.on_sleep = None
        clock.on_sleep = release
        try:
            with desktop_lock(self.path, clock=clock):
                self.assertEqual(clock.elapsed, 0.5)
        finally:
            if clock.on_sleep:
                owner.__exit__(None, None, None)

    def test_unreadable_owner_is_unknown(self):
        for contents in ('', 'broken', '[]', '{"pid": null}', '\udcff'):
            with self.subTest(contents=repr(contents)):
                with self.path.open('wb') as handle:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    handle.write(contents.encode('utf-8', errors='surrogateescape'))
                    handle.flush()
                    with self.assertRaises(LockBusy) as caught:
                        with desktop_lock(self.path, wait=0):
                            pass
                self.assertEqual(caught.exception.pid, '未知')
                self.assertEqual(caught.exception.script, '未知')

    def test_descriptor_is_not_inheritable(self):
        real_flock = fcntl.flock
        descriptors = []
        def record(fd, operation):
            if operation & fcntl.LOCK_EX:
                descriptors.append(os.get_inheritable(fd))
            return real_flock(fd, operation)
        with patch('linux_exec.lock.fcntl.flock', side_effect=record):
            with desktop_lock(self.path, wait=0):
                pass
        self.assertEqual(descriptors, [False])

    def test_main_busy_returns_ten_without_running_command(self):
        error = io.StringIO()
        clock = FakeClock()
        with desktop_lock(self.path, wait=0, script_name='虚构脚本'):
            with patch('linux_exec.lock.subprocess.run') as run:
                with redirect_stderr(error):
                    code = main(['--', '虚构命令'], path=self.path, clock=clock)
                run.assert_not_called()
        self.assertEqual(code, 10)
        self.assertEqual(clock.elapsed, 20)
        self.assertIn('起始状态错误·取锁', error.getvalue())
        self.assertTrue(error.getvalue().endswith('等待 20 秒仍未释放\n'))

    def test_main_holds_lock_while_command_runs(self):
        def command(*args, **kwargs):
            with self.assertRaises(LockBusy):
                with desktop_lock(self.path, wait=0):
                    pass
            return subprocess.CompletedProcess(args[0], 7)
        with patch('linux_exec.lock.subprocess.run', side_effect=command):
            self.assertEqual(main(['--', '虚构命令'], path=self.path), 7)
        with desktop_lock(self.path, wait=0):
            pass

    def test_module_cli_exit_codes_and_default_path(self):
        # 临时放一份模块，真正用 -m 启动但不碰仓库的默认锁文件。
        package = Path(self.temp.name) / 'linux_exec'
        package.mkdir()
        source = Path(__file__).resolve().parents[1] / 'lock.py'
        shutil.copyfile(source, package / 'lock.py')
        for expected in (0, 7):
            result = subprocess.run(
                [sys.executable, '-m', 'linux_exec.lock', '--wait', '0', '--',
                 sys.executable, '-c', f'import sys; sys.exit({expected})'],
                cwd=self.temp.name, capture_output=True, text=True, timeout=5,
            )
            self.assertEqual(result.returncode, expected, result.stderr)
            self.assertTrue(self.path.exists())
        with desktop_lock(self.path, wait=0, script_name='虚构脚本'):
            result = subprocess.run(
                [sys.executable, '-m', 'linux_exec.lock', '--wait', '0', '--',
                 sys.executable, '-c', 'raise AssertionError("不得运行")'],
                cwd=self.temp.name, capture_output=True, text=True, timeout=5,
            )
        self.assertEqual(result.returncode, 10)
        self.assertIn('虚构脚本', result.stderr)
        self.assertTrue(result.stderr.endswith('等待 0 秒仍未释放\n'))

    def test_invalid_wait_is_rejected(self):
        for wait in (-1, float('inf'), float('nan')):
            with self.subTest(wait=wait), self.assertRaises(ValueError):
                with desktop_lock(self.path, wait=wait):
                    pass


if __name__ == '__main__':
    unittest.main()
