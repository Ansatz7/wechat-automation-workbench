"""所有失败分类与步骤都走入口，检查持久报告、日志及 stderr 的金丝雀。"""

from dataclasses import replace
import tempfile
import unittest
from unittest.mock import patch

from linux_exec import lock, moments_flow as flow, report
from linux_exec.driver import ActionRejected, DriverUnavailable, Selector
from linux_exec.fake_screens import CANARY
from linux_exec.tests.test_end_to_end import FAULTS, GuardDriver, Scenario


NAME_CANARY = "虚构成员_CANARY_PERSON_禁止输出"


class CanaryDriver(GuardDriver):
    def _elements(self, window):
        elements = super()._elements(window)
        return [replace(e, name=e.name + NAME_CANARY) if e.role == "check box" else e
                for e in elements]


class PrivacyCanaryTests(unittest.TestCase):
    def scenario(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Scenario(temp.name, CanaryDriver)

    def assert_private(self, s, expected):
        self.assertEqual(s.code, expected)
        content = s.stderr + "".join(p.read_text(encoding="utf-8") for p in s.runs.iterdir())
        for secret in (s.text, s.tag, NAME_CANARY, CANARY,
                       *(p.name for p in s.media), *(str(p) for p in s.media)):
            self.assertNotIn(secret, content)
        self.assertEqual(s.stdout, "")
        if expected != 1:
            self.assertEqual(s.payload()["exit_code"], expected)
            self.assertTrue(list(s.runs.glob("*.journal.jsonl")))

    def test_every_step_driver_failure_is_private(self):
        for name, operation, selector, nth in FAULTS:
            with self.subTest(step=name):
                s = self.scenario()
                start = report.Journal.attempt_start
                def arm(journal, n):
                    start(journal, n)
                    s.driver.fail(selector, error=ActionRejected, operation=operation, nth=nth)
                with patch.object(report.Journal, "attempt_start", new=arm):
                    s.invoke()
                self.assert_private(s, 20)

    def test_validation_deterministic_cleanup_budget_and_publish_failures(self):
        cases = ("images", "text", "visibility", "search", "tag_missing", "tag_ambiguous",
                 "cleanup", "budget", "publish_wait", "publish_click", "publish_read")
        for case in cases:
            with self.subTest(case=case):
                s = self.scenario()
                expected = 20
                if case == "images":
                    s.driver.set_dialog_readback_count(0)
                elif case in ("text", "cleanup"):
                    s.driver.set_text_readback(flow.TEXT, "虚构错误读回")
                    if case == "cleanup":
                        s.driver.click_has_no_effect(flow.CANCEL)
                elif case == "search":
                    s.driver.set_text_readback(Selector(name="搜索"), NAME_CANARY)
                elif case == "visibility":
                    s.driver.click_has_no_effect(Selector(role="check box"))
                elif case.startswith("tag_"):
                    s.driver.picker_rows(0 if case == "tag_missing" else 2)
                elif case == "budget":
                    original = s.driver.set_text
                    def slow(window, selector, text):
                        result = original(window, selector, text)
                        if selector == flow.TEXT:
                            s.clock.advance(101)
                            raise ActionRejected()
                        return result
                    s.driver.set_text = slow
                else:
                    expected = 30
                    if case == "publish_wait":
                        s.driver.editor_stays_open_after_publish(100)
                    elif case == "publish_click":
                        s.driver.fail(flow.PUBLISH, error=DriverUnavailable)
                    else:
                        original = s.driver.click
                        def broken_read(window, selector):
                            original(window, selector)
                            if selector == flow.PUBLISH:
                                s.driver.fail(operation="list_windows", error=DriverUnavailable)
                        s.driver.click = broken_read
                s.invoke()
                self.assert_private(s, expected)

    def test_verification_guard_boundary_and_no_effect_timeouts_are_private(self):
        for step in (report.Step.VERIFY, report.Step.PUBLISH):
            with self.subTest(step=step):
                s = self.scenario()
                start = report.Journal.step_start
                def arm(journal, current):
                    start(journal, current)
                    if current == step:
                        s.driver.fail(flow.TEXT, operation="find_all", error=ActionRejected)
                with patch.object(report.Journal, "step_start", new=arm):
                    s.invoke()
                self.assert_private(s, 20)
        for selector in (Selector(name="朋友圈"), flow.TOOLBAR, Selector(name="打开"),
                         flow.VISIBILITY, Selector(name="不给谁看"),
                         Selector(name="完成"), Selector(name="确定")):
            with self.subTest(selector=selector):
                s = self.scenario()
                s.driver.click_has_no_effect(selector)
                s.invoke()
                self.assert_private(s, 20)

    def test_factory_journal_and_report_io_failure_messages_are_private(self):
        for case in ("factory", "fsync", "report", "unexpected_after_intent"):
            with self.subTest(case=case):
                s = self.scenario()
                secret = s.text + str(s.media[0]) + s.tag + NAME_CANARY + CANARY
                if case == "factory":
                    def broken_factory(clock):
                        raise RuntimeError(secret)
                    s.invoke(factory=broken_factory)
                    self.assert_private(s, 20)
                elif case == "fsync":
                    # flock 自己写元数据也会 fsync，只令 Journal 的意图落盘失败。
                    original = report.Journal.about_to_click
                    def broken(journal):
                        with patch.object(report.os, "fsync", side_effect=OSError(secret)):
                            original(journal)
                    with patch.object(report.Journal, "about_to_click", new=broken):
                        s.invoke()
                    self.assert_private(s, 30)
                elif case == "report":
                    s.driver.picker_rows(0)
                    with patch.object(report, "write_report", side_effect=OSError(secret)):
                        s.invoke()
                    self.assertEqual(s.code, 20)
                    combined = s.stderr + "".join(p.read_text() for p in s.runs.iterdir())
                    for canary in (s.text, s.tag, NAME_CANARY, CANARY, s.media[0].name):
                        self.assertNotIn(canary, combined)
                else:
                    end = report.Journal.click_returned
                    def broken(journal):
                        end(journal)
                        raise RuntimeError(secret)
                    with patch.object(report.Journal, "click_returned", new=broken):
                        s.invoke()
                    self.assert_private(s, 30)

    def test_start_and_usage_failures_are_private(self):
        for state in ("missing", "multiple", "file_dialog", "visibility", "confirm", "picker", "editor",
                      "include", "friend", "multiple_targets", "invalid_media", "invalid_text"):
            with self.subTest(state=state):
                s = self.scenario()
                argv = s.argv()
                expected = 10
                if state == "missing":
                    s.driver.remove_window(s.driver.list_windows()[0])
                elif state == "multiple":
                    s.driver.open_screen("main")
                elif state in ("include", "friend", "multiple_targets"):
                    expected = 2
                    extra = {"include": ["--visibility", "include"],
                             "friend": ["--target", "friend:" + NAME_CANARY],
                             "multiple_targets": ["--target", "tag:" + NAME_CANARY]}[state]
                    argv += extra
                elif state.startswith("invalid_"):
                    expected = 2
                    if state == "invalid_media":
                        s.media[0].unlink()
                    else:
                        s.text_file.write_bytes(b"\xff")
                else:
                    s.driver.open_screen(state)
                s.invoke(argv)
                self.assert_private(s, expected)

    def test_busy_lock_and_log_unavailable_are_private(self):
        s = self.scenario()
        with lock.desktop_lock(s.lock_path, clock=s.clock, script_name="fake-owner.py"):
            s.invoke()
        self.assert_private(s, 10)
        s = self.scenario()
        with patch.object(report, "Journal", side_effect=OSError(s.text + NAME_CANARY)):
            s.invoke()
        self.assert_private(s, 1)

    def test_unexpected_exception_and_guard_failures_are_private(self):
        for defect in ("duplicate", "position", "cancel", "text", "visibility", "unexpected"):
            with self.subTest(defect=defect):
                s = self.scenario()
                original = s.driver.click
                def corrupt(window, selector):
                    original(window, selector)
                    if selector.name == "确定":
                        if defect == "unexpected":
                            raise RuntimeError(s.text + str(s.media[0]) + NAME_CANARY + CANARY)
                        s.driver._later(lambda: setattr(s.driver, "defect", defect))
                with patch.object(s.driver, "click", side_effect=corrupt):
                    s.invoke()
                self.assert_private(s, 20)


if __name__ == "__main__":
    unittest.main()
