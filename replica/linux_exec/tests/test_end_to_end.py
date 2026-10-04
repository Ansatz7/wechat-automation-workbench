"""入口贯穿参数、锁、真实流程、可见范围、清理和报告；只用虚构输入。"""

from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import post_moments_linux as entry
from linux_exec import lock, moments_flow as flow, report, retry
from linux_exec.driver import ActionRejected, DriverUnavailable, FakeClock, Occluded, Selector
from linux_exec.fake_driver import FakeDriver


# 每个可重试步骤的真实驱动边界；不替换流程或清理回调。
FAULTS = (
    ("找主窗口", "list_windows", None, 1),
    ("查残留窗口", "list_windows", None, 2),
    ("开朋友圈窗口", "click", Selector(name="朋友圈"), 1),
    ("查编辑页", "find_all", flow.TEXT, 1),
    ("选图入口", "click", flow.TOOLBAR, 1),
    ("放置窗口", "set_window_frame", None, 1),
    ("写选图框", "set_text", Selector(name="文件名称："), 1),
    ("打开选图", "click", Selector(name="打开"), 1),
    ("写正文", "set_text", flow.TEXT, 1),
    ("读可见范围", "find", flow.VISIBILITY, 1),
    ("开可见范围", "click", flow.VISIBILITY, 1),
    ("选可见范围", "click", Selector(name="不给谁看"), 1),
    ("搜标签", "set_text", Selector(name="搜索"), 1),
    ("点标签", "click", Selector(role="check box"), 1),
    ("完成选人", "click", Selector(name="完成"), 1),
    ("确定范围", "click", Selector(name="确定"), 1),
)


class Scenario:
    """每个场景都有独立临时输入、日志目录和真实 flock 文件。"""
    def __init__(self, root, driver_class=FakeDriver):
        self.root = Path(root)
        self.runs = self.root / "runs"
        self.runs.mkdir()
        self.clock = FakeClock()
        self.driver = driver_class(self.clock, session_expired=False)
        self.text = "虚构正文_CANARY_TEXT_🙂\n第二行"
        self.tag = "虚构标签_CANARY_TAG"
        self.media = []
        for n in range(9):
            path = self.root / f"CANARY_IMAGE_{n}.png"
            path.write_bytes(b"fake")
            self.media.append(path)
        self.text_file = self.root / "fake-text.txt"
        self.text_file.write_text(self.text, encoding="utf-8")
        self.lock_path = self.root / "desktop.lock"
        self.code = self.stdout = self.stderr = None

    def argv(self, count=3, mode="exclude", publish=True):
        argv = ["--text-file", str(self.text_file), "--media",
                *(str(p) for p in self.media[:count]), "--visibility", mode]
        if mode == "exclude":
            argv += ["--target", "tag:" + self.tag]
        if publish:
            argv.append("--publish")
        return argv

    def invoke(self, argv=None, factory=None):
        out, err = io.StringIO(), io.StringIO()
        real_lock = lock.desktop_lock
        with patch.object(report, "runs_dir", return_value=self.runs), \
             patch.object(lock, "desktop_lock", side_effect=lambda **kw: real_lock(self.lock_path, **kw)), \
             redirect_stdout(out), redirect_stderr(err):
            self.code = entry.main(self.argv() if argv is None else argv,
                                   factory if factory is not None else lambda clock: self.driver,
                                   self.clock)
        self.stdout, self.stderr = out.getvalue(), err.getvalue()
        return self.code

    def events(self):
        return [json.loads(line) for p in self.runs.glob("*.journal.jsonl")
                for line in p.read_text().splitlines()]

    def payload(self):
        return json.loads(next(self.runs.glob("*.report.json")).read_text())

    def clicks(self, selector):
        return [c for c in self.driver.calls if c[0] == "click" and c[2] == selector]


class GuardDriver(FakeDriver):
    defect = None

    def _elements(self, window):
        elements = super()._elements(window)
        if not self.editor_open or self._screens[window.window_id] != "moments":
            return elements
        if self.defect == "duplicate":
            elements += [e for e in elements if self._matches(e, flow.PUBLISH)]
        elif self.defect == "position":
            elements = [replace(e, frame=replace(e.frame, y=window.bounds.y))
                        if self._matches(e, flow.PUBLISH) else e for e in elements]
        elif self.defect in ("cancel", "text", "visibility"):
            selector = {"cancel": flow.CANCEL, "text": flow.TEXT,
                        "visibility": flow.VISIBILITY}[self.defect]
            elements = [e for e in elements if not self._matches(e, selector)]
        return elements


class EndToEndTests(unittest.TestCase):
    def scenario(self, driver_class=FakeDriver):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Scenario(temp.name, driver_class)

    def failure(self, s, code=20):
        self.assertEqual(s.code, code)
        self.assertEqual(s.stdout, "")
        self.assertRegex(s.stderr.splitlines()[-1], r"^.+·.+·.+（报告：linux_exec/data/runs/.+\.report\.json）$")
        self.assertEqual(s.payload()["exit_code"], code)
        self.assertLess(s.clock.now(), 180)

    def test_success_matrix_through_entry_and_preview(self):
        for count in (1, 3, 9):
            for mode in ("public", "private", "exclude"):
                for publish in (False, True):
                    with self.subTest(count=count, mode=mode, publish=publish):
                        s = self.scenario()
                        self.assertEqual(s.invoke(s.argv(count, mode, publish)), 0)
                        result = json.loads(s.stdout.splitlines()[-1])
                        self.assertEqual(result, dict(published=publish, text_matches=True,
                                                     image_count_matches=True, visibility_matches=True))
                        self.assertEqual(s.driver.published_count, int(publish))
                        self.assertEqual(s.driver.editor_open, not publish)
                        if not publish:
                            self.assertEqual(s.driver.image_count, count)
                            self.assertEqual(s.driver.text, s.text)
                            self.assertEqual(s.driver.tag, s.tag if mode == "exclude" else None)
                        self.assertEqual(s.stderr, "")
                        self.assertLess(s.clock.now(), 180)

    def test_start_errors_do_not_clear_foreign_start_state(self):
        for state in ("missing", "multiple", "file_dialog", "visibility", "picker", "confirm", "editor"):
            with self.subTest(state=state):
                s = self.scenario()
                if state == "missing":
                    s.driver.remove_window(s.driver.list_windows()[0])
                else:
                    s.driver.open_screen("main" if state == "multiple" else state)
                s.driver.calls.clear()
                s.invoke()
                self.failure(s, 10)
                self.assertEqual(len(s.payload()["attempts"]), 1)
                self.assertFalse(any(c[0] in ("click", "press_key", "set_text") for c in s.driver.calls))

    def test_lock_timeout_is_in_entry_budget(self):
        s = self.scenario()
        with lock.desktop_lock(s.lock_path, clock=s.clock, script_name="fake-owner.py"):
            s.invoke()
        self.failure(s, 10)
        self.assertEqual(s.clock.now(), 20)
        self.assertEqual(s.driver.calls, [])
        self.assertEqual(s.payload()["step"], report.Step.LOCK)

    def test_step_faults_clean_and_succeed_on_second_or_third_attempt(self):
        for name, operation, selector, nth in FAULTS:
            for failures in (1, 2, 3):
                with self.subTest(step=name, failures=failures):
                    s = self.scenario()
                    start = report.Journal.attempt_start
                    def arm(journal, n):
                        start(journal, n)
                        if n <= failures:
                            s.driver.fail(selector, error=ActionRejected,
                                          operation=operation, nth=nth)
                    with patch.object(report.Journal, "attempt_start", new=arm):
                        s.invoke()
                    events = s.events()
                    attempts = [e["n"] for e in events if e["event"] == "attempt_start"]
                    self.assertEqual(attempts, list(range(1, min(failures + 1, 3) + 1)))
                    cleanups = [e["result"] for e in events if e["event"] == "cleanup"]
                    self.assertEqual(cleanups[:failures], ["ok"] * failures)
                    if failures == 3:
                        self.failure(s)
                        self.assertEqual(s.driver.published_count, 0)
                        self.assertFalse(s.driver.editor_open)
                    else:
                        self.assertEqual(s.code, 0)
                        self.assertEqual(s.driver.published_count, 1)
                    self.assertLess(s.clock.now(), 180)

    def test_occlusion_recovers_without_new_attempt(self):
        for selector, operation in ((Selector(name="朋友圈"), "click"),
                                    (flow.TOOLBAR, "click"), (flow.TEXT, "set_text"),
                                    (flow.VISIBILITY, "click"),
                                    (Selector(name="搜索"), "set_text")):
            with self.subTest(selector=selector):
                s = self.scenario()
                s.driver.fail(selector, error=Occluded, operation=operation)
                self.assertEqual(s.invoke(), 0)
                self.assertEqual(sum(e["event"] == "attempt_start" for e in s.events()), 1)
                self.assertEqual(sum(c[0] == "raise_window" for c in s.driver.calls), 1)

    def test_visibility_occlusion_for_all_modes(self):
        for mode in ("public", "private", "exclude"):
            with self.subTest(mode=mode):
                s = self.scenario()
                if mode == "public":
                    # 新草稿初始为私密，公开路径也必须打开弹窗。
                    s.driver.visibility = "私密"
                s.driver.fail(flow.VISIBILITY, error=Occluded)
                self.assertEqual(s.invoke(s.argv(mode=mode)), 0)
                self.assertEqual(sum(e["event"] == "attempt_start" for e in s.events()), 1)
                self.assertEqual(sum(c[0] == "raise_window" for c in s.driver.calls), 1)

    def test_verify_and_pre_intent_guard_faults_retry_real_cleanup(self):
        for step in (report.Step.VERIFY, report.Step.PUBLISH):
            for failures in (1, 2, 3):
                with self.subTest(step=step, failures=failures):
                    s = self.scenario()
                    remaining = failures
                    start = report.Journal.step_start
                    def arm(journal, current):
                        nonlocal remaining
                        start(journal, current)
                        if current == step and remaining:
                            remaining -= 1
                            s.driver.fail(flow.TEXT, operation="find_all", error=ActionRejected)
                    with patch.object(report.Journal, "step_start", new=arm):
                        s.invoke()
                    self.assertEqual(sum(e["event"] == "attempt_start" for e in s.events()),
                                     min(failures + 1, 3))
                    if failures == 3:
                        self.failure(s)
                        self.assertFalse(s.driver.editor_open)
                        self.assertFalse(s.payload()["publish_clicked"])
                    else:
                        self.assertEqual(s.code, 0)
                        self.assertEqual(s.driver.published_count, 1)
                    self.assertEqual([e["result"] for e in s.events()
                                      if e["event"] == "cleanup"][:failures], ["ok"] * failures)

    def test_cleanup_failure_stops_real_flow(self):
        s = self.scenario()
        s.driver.set_text_readback(flow.TEXT, "虚构错误")
        s.driver.click_has_no_effect(flow.CANCEL)
        s.invoke()
        self.failure(s)
        self.assertEqual(len(s.payload()["attempts"]), 1)
        self.assertEqual(s.payload()["attempts"][0]["cleanup"], "failed")
        self.assertEqual(s.driver.published_count, 0)

    def test_budget_prevents_second_attempt_after_slow_driver_failure(self):
        s = self.scenario()
        original = s.driver.set_text
        def slow(window, selector, text):
            value = original(window, selector, text)
            if selector == flow.TEXT:
                s.clock.advance(101)
                raise ActionRejected()
            return value
        with patch.object(s.driver, "set_text", side_effect=slow):
            s.invoke()
        self.failure(s)
        self.assertEqual(len(s.payload()["attempts"]), 1)
        self.assertEqual(s.payload()["attempts"][0]["cleanup"], "预算耗尽")
        self.assertFalse(s.driver.editor_open)

    def test_readback_failures_never_publish(self):
        for defect in ("images", "text", "visibility"):
            with self.subTest(defect=defect):
                s = self.scenario()
                if defect == "images":
                    s.driver.set_dialog_readback_count(2)
                elif defect == "text":
                    s.driver.set_text_readback(flow.TEXT, s.text + "错误")
                else:
                    s.driver.click_has_no_effect(Selector(role="check box"))
                s.invoke()
                self.failure(s)
                self.assertEqual(s.driver.published_count, 0)
                self.assertEqual(s.clicks(flow.PUBLISH), [])
                if defect == "images":
                    self.assertFalse(any(c[0] == "click" and c[2].name == "打开" for c in s.driver.calls))

    def test_final_verification_rechecks_text_and_private_readback(self):
        for defect in ("late_text", "private"):
            with self.subTest(defect=defect):
                s = self.scenario()
                if defect == "private":
                    s.driver.click_has_no_effect(Selector(role="radio button", name="私密"))
                    s.invoke(s.argv(mode="private"))
                else:
                    original = s.driver.set_text
                    def alter(window, selector, text):
                        value = original(window, selector, text)
                        if selector == flow.TEXT:
                            s.driver.text = "虚构外部改写"
                        return value
                    with patch.object(s.driver, "set_text", side_effect=alter):
                        s.invoke()
                self.failure(s)
                self.assertEqual(s.clicks(flow.PUBLISH), [])
                self.assertFalse(s.payload()["publish_clicked"])

    def test_no_effect_window_timeouts_clean_each_attempt(self):
        for selector, mode in ((Selector(name="朋友圈"), "public"),
                               (flow.TOOLBAR, "public"),
                               (Selector(name="打开"), "public"),
                               (flow.VISIBILITY, "private"),
                               (Selector(name="不给谁看"), "exclude"),
                               (Selector(name="完成"), "exclude"),
                               (Selector(name="确定"), "private")):
            with self.subTest(selector=selector):
                s = self.scenario()
                s.driver.click_has_no_effect(selector)
                s.invoke(s.argv(mode=mode))
                self.failure(s)
                self.assertEqual(len(s.payload()["attempts"]), 3)
                self.assertTrue(all(a["cleanup"] == "ok" for a in s.payload()["attempts"]))
                self.assertEqual(s.driver.published_count, 0)
                self.assertFalse(s.driver.editor_open)

    def test_final_guards_refuse_publish_through_entry(self):
        for defect in ("duplicate", "position", "cancel", "text", "visibility"):
            with self.subTest(defect=defect):
                s = self.scenario(GuardDriver)
                # 只在真实可见范围完成后破坏树，避免把守卫故障变成写正文故障。
                original = s.driver.click
                def corrupt(window, selector):
                    original(window, selector)
                    if selector.name == "确定":
                        s.driver._later(lambda: setattr(s.driver, "defect", defect))
                with patch.object(s.driver, "click", side_effect=corrupt):
                    s.invoke()
                self.failure(s)
                self.assertEqual(s.clicks(flow.PUBLISH), [])
                self.assertFalse(s.payload()["publish_clicked"])

    def test_missing_or_ambiguous_tag_cleans_without_retry(self):
        for rows, kind in ((0, "TagNotFound"), (2, "TagAmbiguous")):
            with self.subTest(rows=rows):
                s = self.scenario()
                s.driver.picker_rows(rows)
                s.invoke()
                self.failure(s)
                self.assertEqual(len(s.payload()["attempts"]), 1)
                self.assertEqual(s.payload()["attempts"][0]["error_kind"], kind)
                self.assertEqual(s.payload()["attempts"][0]["cleanup"], "ok")
                self.assertFalse(s.driver.editor_open)

    def test_unsupported_targets_rejected_before_driver(self):
        for extra in (["--visibility", "include"],
                      ["--visibility", "exclude", "--target", "friend:虚构名字"],
                      ["--visibility", "exclude", "--target", "tag:一", "--target", "tag:二"]):
            with self.subTest(extra=extra):
                s = self.scenario()
                s.invoke(s.argv(mode="public") + extra)
                self.failure(s, 2)
                self.assertEqual(s.driver.calls, [])

    def test_publish_intent_fsync_precedes_click_and_success_has_no_writes_after(self):
        s = self.scenario()
        original = s.driver.click
        real_fsync = report.os.fsync
        with patch.object(report.os, "fsync", wraps=real_fsync) as synced:
            def click(window, selector):
                if selector == flow.PUBLISH:
                    self.assertEqual(s.events()[-1]["event"], "about_to_click")
                    log_inode = next(s.runs.glob("*.journal.jsonl")).stat().st_ino
                    self.assertTrue(any(report.os.fstat(call.args[0]).st_ino == log_inode
                                        for call in synced.call_args_list),
                                    "必须 fsync 当前步骤日志，锁文件的 fsync 不算")
                    self.assertFalse(any(e["event"] == "click_returned" for e in s.events()))
                return original(window, selector)
            with patch.object(s.driver, "click", side_effect=click):
                self.assertEqual(s.invoke(), 0)
        index = next(i for i, c in enumerate(s.driver.calls) if c[0] == "click" and c[2] == flow.PUBLISH)
        self.assertTrue(all(c[0] in ("find_all", "list_windows") for c in s.driver.calls[index + 1:]))

    def test_after_45_seconds_no_driver_calls_including_failure_report(self):
        s = self.scenario()
        s.driver.editor_stays_open_after_publish(100)
        ended_calls = []
        original = retry.run_with_retries
        def capture(*args, **kwargs):
            result = original(*args, **kwargs)
            ended_calls.extend(s.driver.calls)
            return result
        with patch.object(retry, "run_with_retries", side_effect=capture):
            s.invoke()
        self.failure(s, 30)
        clicked = next(e["time"] for e in s.events() if e["event"] == "click_returned")
        self.assertEqual(s.clock.now() - clicked, 45)
        self.assertEqual(s.driver.calls, ended_calls)
        self.assertEqual(s.driver.published_count, 1)
        self.assertEqual(s.payload()["attempts"][0]["cleanup"], "skipped")

    def test_after_intent_click_read_errors_and_170_deadline_stop_all_calls(self):
        for case in ("click", "read", "deadline"):
            with self.subTest(case=case):
                s = self.scenario()
                if case == "click":
                    s.driver.fail(flow.PUBLISH, error=DriverUnavailable)
                elif case == "read":
                    original_click = s.driver.click
                    def click(window, selector):
                        original_click(window, selector)
                        if selector == flow.PUBLISH:
                            s.driver.fail(operation="list_windows", error=DriverUnavailable)
                    s.driver.click = click
                else:
                    original_set = s.driver.set_text
                    def slow(window, selector, text):
                        value = original_set(window, selector, text)
                        if selector == flow.TEXT:
                            s.clock.advance(150)
                        return value
                    s.driver.set_text = slow
                    s.driver.editor_stays_open_after_publish(100)
                calls_at_failure = []
                end = report.Journal.step_end
                def capture(journal, step, ok, error_kind=None):
                    end(journal, step, ok, error_kind)
                    if not ok and step in (report.Step.PUBLISH, report.Step.CONFIRM_PUBLISH):
                        calls_at_failure.extend(s.driver.calls)
                with patch.object(report.Journal, "step_end", new=capture):
                    s.invoke()
                self.failure(s, 30)
                self.assertTrue(calls_at_failure)
                self.assertEqual(s.driver.calls, calls_at_failure)
                self.assertEqual(len(s.payload()["attempts"]), 1)
                if case == "deadline":
                    self.assertEqual(s.clock.now(), 170)
                if case == "click":
                    self.assertEqual(s.driver.calls[-1][0:3:2], ("click", flow.PUBLISH))


if __name__ == "__main__":
    unittest.main()
