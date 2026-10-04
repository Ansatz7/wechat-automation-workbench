"""入口接线与隐私测试；全部使用假桌面与假时钟。"""

from contextlib import contextmanager, redirect_stderr, redirect_stdout
from functools import partial
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import post_moments_linux as entry
from linux_exec import lock, moments_flow, report, retry
from linux_exec.driver import FakeClock
from linux_exec.fake_driver import FakeDriver
from linux_exec.fake_screens import CANARY


class EntryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runs = self.root / "runs"
        self.runs.mkdir()
        self.image = self.root / "虚构图片_金丝雀.png"
        self.image.write_bytes(b"fake")
        self.text = "虚构正文_金丝雀"
        self.tag = "虚构标签_金丝雀"
        self.argv = ["--text", self.text, "--media", str(self.image), "--publish"]
        self.clock = FakeClock(7)
        self.driver = FakeDriver(self.clock)
        self.lock_path = self.root / "desktop.lock"
        self.real_lock = lock.desktop_lock
        self.factory = lambda clock: self.driver

    def invoke(self, argv=None, factory=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(report, "runs_dir", return_value=self.runs), \
             patch.object(lock, "desktop_lock", side_effect=lambda **kw: self.real_lock(self.lock_path, **kw)), \
             patch.object(report, "prune_runs", wraps=report.prune_runs) as prune, \
             redirect_stdout(stdout), redirect_stderr(stderr):
            code = entry.main(self.argv if argv is None else argv,
                              driver_factory=factory or self.factory, clock=self.clock)
        prune.assert_called_once_with(self.runs, keep=200)
        return code, stdout.getvalue(), stderr.getvalue()

    def failure(self, expected, **kwargs):
        code, stdout, stderr = self.invoke(**kwargs)
        self.assertEqual(code, expected)
        self.assertEqual(stdout, "")
        self.assertRegex(stderr.splitlines()[-1], r"^.+·.+·.+（报告：linux_exec/data/runs/.+\.report\.json）$")
        payload = json.loads(next(self.runs.glob("*.report.json")).read_text())
        self.assertEqual(payload["exit_code"], expected)
        combined = stderr + "".join(p.read_text() for p in self.runs.iterdir())
        for canary in (self.text, self.image.name, str(self.image), self.tag, CANARY):
            self.assertNotIn(canary, combined)
        self.assertFalse(Path(payload["journal"]).is_absolute())
        return payload

    def test_success_and_all_partial_wiring(self):
        with patch.object(retry, "run_with_retries", wraps=retry.run_with_retries) as run, \
             patch.object(moments_flow, "run_attempt", wraps=moments_flow.run_attempt) as attempt, \
             patch.object(retry, "cleanup_own_windows", wraps=retry.cleanup_own_windows) as cleanup:
            code, stdout, stderr = self.invoke()
        self.assertEqual((code, stderr), (0, ""))
        result = json.loads(stdout.splitlines()[-1])
        self.assertTrue(all(result[k] is True for k in (
            "published", "text_matches", "image_count_matches", "visibility_matches")))
        self.assertEqual(self.driver.published_count, 1)
        self.assertFalse(list(self.runs.glob("*.report.json")))
        kw = run.call_args.kwargs
        self.assertIsInstance(kw["run_attempt"], partial)
        self.assertIsInstance(kw["cleanup"], partial)
        self.assertEqual(kw["started_at"], 7)
        self.assertEqual(attempt.call_count, 2)  # 默认首次会话过期，清理后恢复。
        cleanup.assert_called_once_with(self.driver, self.clock)
        journal = next(self.runs.glob("*.journal.jsonl")).read_text()
        self.assertIn('"about_to_click"', journal)
        for canary in (self.text, self.image.name, self.tag, CANARY):
            self.assertNotIn(canary, journal)

    def test_lock_is_held_through_retry_and_released(self):
        original = retry.run_with_retries

        def under_lock(*args, **kwargs):
            with self.assertRaises(lock.LockBusy):
                with self.real_lock(self.lock_path, wait=0, clock=self.clock):
                    self.fail("重试期间不得释放锁")
            return original(*args, **kwargs)

        with patch.object(retry, "run_with_retries", side_effect=under_lock):
            self.assertEqual(self.invoke()[0], 0)
        with self.real_lock(self.lock_path, wait=0, clock=self.clock):
            pass

    def test_driver_close_is_called_on_success_and_on_failure(self):
        for argv, expected in ((None, 0), (["--unknown"], 2)):
            with self.subTest(expected=expected):
                driver = FakeDriver(self.clock)
                driver.close = lambda: closed.append(1)
                closed = []
                self.invoke(argv=argv, factory=lambda clock: driver)
                self.assertEqual(closed, [1] if expected == 0 else [])
        self.driver.close = lambda: (_ for _ in ()).throw(RuntimeError("boom"))
        self.assertEqual(self.invoke()[0], 0)  # 关闭失败不影响结果

    def test_preview_keeps_editor(self):
        code, stdout, stderr = self.invoke(argv=self.argv[:-1])
        self.assertEqual((code, stderr), (0, ""))
        self.assertFalse(json.loads(stdout)["published"])
        self.assertTrue(self.driver.editor_open)

    def test_usage_error_never_constructs_driver(self):
        def forbidden(clock):
            self.fail("参数错误不应创建驱动")
        payload = self.failure(2, argv=["--unknown", self.text], factory=forbidden)
        self.assertEqual(payload["outcome"], "bad_arguments")
        self.assertEqual(payload["step"], report.Step.PRECHECK)
        self.assertEqual(payload["attempts"], [])

    def test_busy_lock_waits_twenty_seconds(self):
        with self.real_lock(self.lock_path, clock=self.clock, script_name="fake_owner.py"):
            payload = self.failure(10)
        self.assertEqual(self.clock.now(), 27)
        self.assertEqual(payload["step"], report.Step.LOCK)
        self.assertEqual(payload["attempts"], [])
        self.assertEqual(self.driver.calls, [])

    def test_busy_lock_stderr_line_has_no_duplicate_prefix(self):
        with self.real_lock(self.lock_path, clock=self.clock, script_name="fake_owner.py"):
            code, stdout, stderr = self.invoke()
        self.assertEqual((code, stdout), (10, ""))
        line = stderr.splitlines()[-1]
        self.assertTrue(line.startswith("起始状态错误·取锁·微信正被进程"))
        self.assertEqual(line.count("起始状态错误"), 1)

    def test_no_driver_call_while_writing_report_after_publish_click(self):
        self.driver.editor_stays_open_after_publish(300)
        before = []

        original = report.write_report

        def spy(directory, rep):
            before.append(len(self.driver.calls))
            return original(directory, rep)

        with patch.object(report, "write_report", side_effect=spy):
            payload = self.failure(30)
        self.assertTrue(payload["publish_clicked"])
        self.assertEqual(payload["windows"], [])
        # 写报告和打印那句话期间驱动调用数不再增加。
        self.assertEqual(before[0], len(self.driver.calls))

    def test_start_state_no_retry(self):
        self.driver = FakeDriver(self.clock, session_expired=False)
        self.driver.open_screen("editor")
        payload = self.failure(10)
        self.assertEqual(len(payload["attempts"]), 1)
        self.assertTrue(self.driver.editor_open)

    def test_before_publish_failure_private_counts(self):
        self.driver.picker_rows(0)
        payload = self.failure(20, argv=self.argv + ["--visibility", "exclude", "--target", "tag:" + self.tag])
        self.assertEqual(payload["inputs"], dict(image_count=1, visibility="exclude",
                                               target_count=1, text_length=len(self.text)))
        self.assertEqual(payload["step"], payload["attempts"][-1]["step"])
        self.assertFalse(payload["publish_clicked"])
        self.assertFalse(self.driver.editor_open)

    def test_after_publish_no_cleanup(self):
        self.driver.editor_stays_open_after_publish(100)
        with patch.object(retry, "cleanup_own_windows", wraps=retry.cleanup_own_windows) as cleanup:
            payload = self.failure(30)
        self.assertTrue(payload["publish_clicked"])
        self.assertEqual(payload["attempts"][-1]["cleanup"], "skipped")
        self.assertEqual(cleanup.call_count, 1)  # 仅首次会话过期时清理。
        self.assertEqual(self.driver.published_count, 1)

    def test_unexpected_before_and_after_intent(self):
        for clicked in (False, True):
            with self.subTest(clicked=clicked):
                for path in self.runs.iterdir():
                    path.unlink()
                def unexpected(driver, clock, journal, **kwargs):
                    if clicked:
                        journal.about_to_click()
                    raise RuntimeError(self.text + str(self.image) + self.tag + CANARY)
                with patch.object(retry, "run_with_retries", side_effect=unexpected):
                    self.failure(30 if clicked else 20)

    def test_factory_exception_and_window_list_failure(self):
        self.driver.list_windows = lambda: (_ for _ in ()).throw(RuntimeError(self.text))
        with patch.object(retry, "run_with_retries", side_effect=RuntimeError(self.text)):
            self.assertEqual(self.failure(20)["windows"], [])
        for path in self.runs.iterdir():
            path.unlink()
        def broken(clock):
            raise RuntimeError(self.text)
        self.failure(20, factory=broken)

    def test_log_unavailable_is_one(self):
        with patch.object(report, "Journal", side_effect=OSError(self.text)):
            code, stdout, stderr = self.invoke()
        self.assertEqual((code, stdout), (1, ""))
        self.assertEqual(stderr.strip(), "执行层日志未能打开")
        self.assertFalse(list(self.runs.iterdir()))

    def test_report_write_failure_still_formats_error(self):
        with patch.object(report, "write_report", side_effect=OSError(self.text)):
            code, stdout, stderr = self.invoke(argv=[])
        self.assertEqual((code, stdout), (2, ""))
        self.assertIn("（报告：", stderr.splitlines()[-1])
        self.assertNotIn(self.text, stderr)

    def test_lock_time_is_in_attempt_budget(self):
        @contextmanager
        def delayed(**kwargs):
            self.assertEqual(kwargs, dict(wait=20, clock=self.clock,
                                         script_name="post_moments_linux.py"))
            self.clock.advance(20)
            yield
        with patch.object(self, "real_lock", side_effect=lambda path, **kw: delayed(**kw)), \
             patch.object(retry, "run_with_retries", wraps=retry.run_with_retries) as run:
            self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(run.call_args.kwargs["started_at"], 7)
        self.assertGreaterEqual(self.clock.now(), 27)

    def test_default_factory_is_cua_plus_atspi(self):
        with patch.object(entry, "AtspiReader") as atspi, patch.object(entry, "CuaDriver") as cua:
            self.assertIs(entry.default_driver_factory(self.clock), cua.return_value)
        atspi.assert_called_once_with()
        cua.assert_called_once_with(self.clock, atspi=atspi.return_value)

    def test_panel_selects_linux_script(self):
        from moments_panel import server
        self.assertEqual(server.POST_SCRIPT, server.PROJECT_ROOT / "post_moments_linux.py")

    def test_direct_subprocess_argument_error(self):
        completed = subprocess.run([sys.executable, str(Path(entry.__file__).resolve()),
                                    "--unknown", self.text],
                                   cwd=Path(entry.__file__).resolve().parent,
                                   capture_output=True, text=True, timeout=10)
        self.assertEqual((completed.returncode, completed.stdout), (2, ""))
        self.assertRegex(completed.stderr.splitlines()[-1], r"^参数错误·预检·.+（报告：.+）$")
        self.assertNotIn(self.text, completed.stderr)


if __name__ == "__main__":
    unittest.main()
