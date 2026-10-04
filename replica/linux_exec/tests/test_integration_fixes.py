"""集成时修的三处：报告错误类名沿继承链、AT-SPI 顶层角色、cua-driver 只带 code 的错误信封。"""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from linux_exec import report
from linux_exec.cli import UnsupportedVisibility
from linux_exec.cua_driver import CuaDriver
from linux_exec.driver import (ActionRejected, DriverError, FakeClock, Occluded,
                               Rect, Selector, WindowInfo)
from linux_exec.tests.test_atspi_reader import (POPUP, Node, StubAtspi, picker,
                                                popup, reader_for)
from linux_exec.tests.test_cua_driver import WINDOW, call, state


class ReportKindTests(unittest.TestCase):
    def test_subclass_maps_to_whitelisted_parent(self):
        self.assertEqual(report._kind(UnsupportedVisibility()), "UsageError")
        self.assertEqual(report._kind(UnsupportedVisibility), "UsageError")
        self.assertEqual(report._kind(report.TagNotFound()), "TagNotFound")
        self.assertEqual(report._kind(Occluded()), "Occluded")

    def test_unknown_exception_is_unexpected(self):
        self.assertEqual(report._kind(ValueError("x")), "UnexpectedError")

        class Custom(Exception):
            pass

        self.assertEqual(report._kind(Custom()), "UnexpectedError")

    def test_unknown_driver_subclass_maps_to_driver_parent(self):
        class Mine(Occluded):
            pass

        self.assertEqual(report._kind(Mine()), "Occluded")

    def test_strings_still_whitelisted(self):
        self.assertEqual(report._kind("Occluded"), "Occluded")
        self.assertEqual(report._kind("随便写的"), "UnexpectedError")
        self.assertIsNone(report._kind(None))


class AttemptStepNoneTests(unittest.TestCase):
    def test_attempt_without_known_step_serializes_as_null(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_id = report.new_run_id()
            rep = report.Report(
                run_id=run_id, started_at=0.0, ended_at=1.0,
                attempts=[{"step": None, "error_kind": "FailedBeforePublish",
                           "cleanup": "ok"}],
                journal=run_id + ".journal.jsonl")
            path = report.write_report(Path(tmp), rep)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIsNone(data["attempts"][0]["step"])


class TopLevelRoleTests(unittest.TestCase):
    def test_filler_popup_and_picker(self):
        root, _, _ = picker()
        self.assertEqual(reader_for(popup()).top_level_role(POPUP), "filler")
        self.assertEqual(reader_for(root).top_level_role(Rect(120, 220, 770, 610)),
                         "filler")

    def test_frame_window(self):
        frame = Node("frame", frame=Rect(0, 0, 880, 640))
        self.assertEqual(reader_for(frame).top_level_role(Rect(0, 0, 880, 640)), "frame")

    def test_missing_or_ambiguous_returns_none(self):
        self.assertIsNone(reader_for(popup()).top_level_role(Rect(1, 2, 3, 4)))
        two = reader_for(popup(), popup())
        self.assertIsNone(two.top_level_role(POPUP))

    def test_unavailable_gi_raises(self):
        from linux_exec.atspi_reader import AtspiReader
        from linux_exec.driver import DriverUnavailable
        with patch("linux_exec.atspi_reader.Atspi", None):
            with self.assertRaises(DriverUnavailable):
                AtspiReader().top_level_role(POPUP)


def run_driver(responses, op):
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "script.json"
        script.write_text(json.dumps({"calls": responses}))
        fake = Path(__file__).with_name("fake_cua_driver.py")
        wrapper = Path(tmp) / "cua-driver"
        wrapper.write_text("#!/bin/sh\nexec python3 %s \"$@\"\n" % fake)
        wrapper.chmod(0o755)
        with patch.dict(os.environ, {"FAKE_CUA_SCRIPT": str(script)}):
            driver = CuaDriver(FakeClock(), session_label="t", executable=str(wrapper))
            return op(driver)


class CodeOnlyEnvelopeTests(unittest.TestCase):
    def test_screenshot_context_missing_is_rejected(self):
        responses = [call("list_windows", {"code": "screenshot_context_missing",
                                           "pid": 7, "window_id": 42})]
        with self.assertRaises(ActionRejected) as caught:
            run_driver(responses, lambda d: d.list_windows())
        self.assertIsInstance(caught.exception, DriverError)

    def test_target_occluded_code_only_raises_occluded(self):
        responses = [call("press_key", {"code": "target_occluded", "pid": 7})]
        with self.assertRaises(Occluded):
            run_driver(responses, lambda d: d.press_key(WINDOW, "Escape"))

    def test_element_bounds_unavailable_is_rejected_not_unavailable(self):
        # 实测：长正文把控件推到屏幕外，cua-driver 退出码 1，信封 effect=none 带 code。
        responses = [call("click", {"code": "element_bounds_unavailable", "effect": "none",
                                    "element_index": 21}, exit_code=1),
                     ]
        sel = Selector(role="text", name="搜索", depth=4)
        responses.insert(0, call("get_window_state", state()["structuredContent"]))
        with self.assertRaises(ActionRejected):
            run_driver(responses, lambda d: d.click(WINDOW, sel))

    def test_code_with_effect_none_is_an_error_even_with_zero_exit(self):
        responses = [call("press_key", {"code": "something_new", "effect": "none"})]
        with self.assertRaises(DriverError):
            run_driver(responses, lambda d: d.press_key(WINDOW, "Escape"))

    def test_success_with_effect_is_not_an_error(self):
        responses = [call("press_key", {"effect": "unverifiable", "code": "x"})]
        self.assertIsNone(run_driver(responses, lambda d: d.press_key(WINDOW, "Escape")))


if __name__ == "__main__":
    unittest.main()
