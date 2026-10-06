"""可见范围流程只用假驱动与假时钟。"""

from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest

from linux_exec.driver import (AmbiguousElement, DriverTimeout, ElementNotFound,
                               FakeClock, Selector)
from linux_exec.fake_driver import FakeDriver
from linux_exec.fake_screens import CANARY
from linux_exec.report import (FailedBeforePublish, Journal, Report, Step,
                               TagAmbiguous, TagNotFound, UsageError, write_report)
from linux_exec.visibility import set_visibility


class PickerNamesDriver(FakeDriver):
    """保留假状态机，只替换搜索后各行的虚构名字。"""
    row_names = []

    def _elements(self, window):
        elements = super()._elements(window)
        if self._screens[window.window_id] == "picker" and self.search:
            names = iter(self.row_names)
            elements = [replace(e, name=next(names)) if e.role == "check box" else e
                        for e in elements]
        return elements


class VisibilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.clock = FakeClock()
        self.journal = Journal(Path(self.temp.name) / "steps.jsonl", self.clock)
        self.addCleanup(self.journal.close)
        self.driver = FakeDriver(self.clock, session_expired=False)
        self.window = self.driver.open_screen("editor")

    def run_visibility(self, mode="exclude", target=CANARY):
        return set_visibility(self.driver, self.clock, self.journal, self.window, mode, target)

    def clicks(self):
        return [call[2] for call in self.driver.calls if call[0] == "click"]

    def events(self):
        return [json.loads(line) for line in self.journal.path.read_text().splitlines()]

    def test_already_public_or_private_does_not_click(self):
        for mode, value in (("public", "公开"), ("private", "私密")):
            with self.subTest(mode=mode):
                self.driver.visibility = value
                self.run_visibility(mode, None)
                self.assertEqual(self.clicks(), [])

    def test_switch_both_directions(self):
        for mode, value in (("private", "私密"), ("public", "公开")):
            self.run_visibility(mode, None)
            row = self.driver.find(self.window, Selector(role="push button", depth=10))
            self.assertEqual(row.description, value)
        self.assertGreater(self.clock.now(), 0)
        self.assertEqual(self.driver.published_count, 0)

    def test_switch_from_tag_uses_depth_not_label(self):
        self.driver.visibility = "不给谁看"
        self.driver.tag = CANARY
        self.run_visibility("private", None)
        self.assertEqual(self.driver.visibility, "私密")
        self.assertIsNone(self.driver.tag)

    def test_wrong_public_private_readback_fails(self):
        self.driver.click_has_no_effect(Selector(role="radio button", name="私密"))
        with self.assertRaises(FailedBeforePublish):
            self.run_visibility("private", None)

    def test_exclude_exact_final_label(self):
        self.run_visibility()
        row = self.driver.find(self.window, Selector(role="push button", depth=10))
        self.assertEqual(row.name.strip(), "不给谁看 - 标签: " + CANARY)
        self.assertEqual(row.description, "")
        self.assertEqual(sum(s.role == "check box" for s in self.clicks()), 1)
        operations = [c[0] for c in self.driver.calls]
        self.assertIn("set_text", operations)
        self.assertEqual(self.driver.published_count, 0)
        events = self.events()
        self.assertEqual(len(events), 16)
        for start, end in zip(events[::2], events[1::2]):
            self.assertEqual(start["event"], "step_start")
            self.assertEqual(end["event"], "step_end")
            self.assertEqual(end["step"], Step.SET_VISIBILITY.value)
            self.assertTrue(end["ok"])
        self.assertNotIn(CANARY, self.journal.path.read_text())

    def test_zero_rows_is_deterministic_not_found(self):
        self.driver.picker_rows(0)
        with self.assertRaises(TagNotFound) as caught:
            self.run_visibility()
        self.assertTrue(caught.exception.deterministic)
        self.assertEqual(caught.exception.selector.name, " " + CANARY)
        self.assertNotIn(CANARY, str(caught.exception))
        self.assertFalse(self.events()[-1]["ok"])
        self.assertEqual(self.events()[-1]["error_kind"], "TagNotFound")

    def test_multiple_prefix_matches_are_ambiguous_not_exact_names(self):
        self.driver.picker_rows(2)
        with self.assertRaises(TagAmbiguous) as caught:
            self.run_visibility()
        self.assertTrue(caught.exception.deterministic)
        self.assertEqual(caught.exception.matches, 2)
        self.assertNotIn(CANARY, str(caught.exception))
        self.assertFalse(any(s.role == "check box" for s in self.clicks()))

    def custom_rows(self, names):
        self.driver = PickerNamesDriver(self.clock, session_expired=False)
        self.driver.row_names = names
        self.driver.picker_rows(len(names))
        self.window = self.driver.open_screen("editor")

    def test_multiple_rows_one_prefix_match_selects_correct_row(self):
        self.custom_rows([" 其他虚构标签 1人", " " + CANARY + " 2人", " 别的虚构标签 3人"])
        self.run_visibility()
        selected = [s for s in self.clicks() if s.role == "check box"]
        self.assertEqual(selected, [Selector(role="check box", name=" " + CANARY,
                                             name_match="prefix")])
        self.assertEqual(self.driver.tag, CANARY)

    def test_rows_without_prefix_are_not_found(self):
        self.custom_rows([" 其他虚构标签", "无前置空格" + CANARY])
        with self.assertRaises(TagNotFound):
            self.run_visibility()

    def test_click_has_no_effect_fails_final_check(self):
        self.driver.click_has_no_effect(Selector(role="check box"))
        with self.assertRaises(FailedBeforePublish) as caught:
            self.run_visibility()
        self.assertNotIn(CANARY, str(caught.exception))

    def test_label_is_not_a_substring_check(self):
        original = self.driver._elements

        def changed_label(window):
            return [replace(e, name=e.name + "额外文字")
                    if e.depth == 10 and self.driver.tag else e
                    for e in original(window)]

        self.driver._elements = changed_label
        with self.assertRaises(FailedBeforePublish):
            self.run_visibility()

    def test_search_readback_must_match(self):
        self.driver.set_text_readback(Selector(role="text", name="搜索"), "虚构错误读回")
        with self.assertRaises(FailedBeforePublish):
            self.run_visibility()
        self.assertFalse(any(s.role == "check box" for s in self.clicks()))

    def test_dialog_absent_times_out_without_real_sleep(self):
        self.driver.click_has_no_effect(Selector(role="push button", depth=10))
        with self.assertRaises(DriverTimeout):
            self.run_visibility("private", None)
        self.assertEqual(self.clock.now(), 10)
        self.assertEqual(self.events()[-1]["error_kind"], "DriverTimeout")

    def test_picker_and_dialog_close_are_awaited(self):
        for name in ("完成", "确定"):
            with self.subTest(name=name):
                self.driver = FakeDriver(self.clock, session_expired=False)
                self.window = self.driver.open_screen("editor")
                self.driver.click_has_no_effect(Selector(role="push button", name=name))
                with self.assertRaises(DriverTimeout):
                    self.run_visibility()

    def test_window_title_and_size_not_id(self):
        self.driver.open_screen("confirm")  # 同标题，尺寸不同，不应误认。
        self.driver.raise_window(self.window)  # 否则它压在朋友圈窗口上，点击会悄悄无效（实测的坑）
        self.run_visibility()
        self.run_visibility("private", None)
        self.run_visibility()
        self.assertEqual(self.driver.tag, CANARY)

    def test_duplicate_dialog_rejected(self):
        self.driver.open_screen("visibility")
        self.driver.open_screen("visibility")
        with self.assertRaises(AmbiguousElement):
            self.run_visibility("private", None)

    def test_missing_editor_row(self):
        self.driver.set_elements(self.window, [])
        with self.assertRaises(ElementNotFound):
            self.run_visibility()

    def test_invalid_parameters_do_not_act(self):
        for mode, target in (("include", CANARY), ("exclude", None), ("public", CANARY)):
            with self.assertRaises(UsageError):
                self.run_visibility(mode, target)
        self.assertEqual(self.driver.calls, [])

    def test_error_report_and_journal_hide_canary(self):
        self.driver.picker_rows(0)
        with self.assertRaises(TagNotFound) as caught:
            self.run_visibility()
        report = write_report(self.temp.name, Report(run_id="20261005-1",
                              step=Step.SET_VISIBILITY, error=caught.exception))
        self.assertNotIn(CANARY, report.read_text())
        self.assertNotIn(CANARY, self.journal.path.read_text())


if __name__ == "__main__":
    unittest.main()
