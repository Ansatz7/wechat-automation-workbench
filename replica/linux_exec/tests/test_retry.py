"""重试与清理只使用假驱动、假时钟和虚构界面。"""

from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from linux_exec.driver import FakeClock, Occluded, Selector
from linux_exec.fake_driver import FakeDriver
from linux_exec.report import (ExitCode, FailedBeforePublish, Journal, Report,
                               StartStateError, Step, TagAmbiguous, TagNotFound,
                               UncertainAfterPublish, UsageError, write_report)
from linux_exec.retry import cleanup_own_windows, run_with_retries


class RetryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.clock = FakeClock()
        self.driver = FakeDriver(self.clock, session_expired=False)
        self.journal = Journal(Path(self.temp.name) / "journal.jsonl", self.clock)
        self.addCleanup(self.journal.close)

    def run_retry(self, attempt, cleanup=None, started_at=0):
        self.cleanup = cleanup or Mock(return_value="ok")
        return run_with_retries(self.driver, self.clock, self.journal,
                                attempt, self.cleanup, started_at)

    def events(self):
        return [json.loads(line) for line in self.journal.path.read_text().splitlines()]

    def test_failure_is_attributed_to_the_failed_step_not_a_finished_nested_one(self):
        journal = self.journal

        def attempt():
            journal.step_start(Step.SELECT_IMAGES)
            journal.step_start(Step.PLACE_WINDOW)
            journal.step_end(Step.PLACE_WINDOW, True)
            journal.step_end(Step.SELECT_IMAGES, False, FailedBeforePublish)
            raise FailedBeforePublish()
        result = self.run_retry(attempt)
        self.assertEqual(result.attempts[0]["step"], Step.SELECT_IMAGES)

    def test_first_failure_second_success(self):
        attempt = Mock(side_effect=[FailedBeforePublish(), {"published": False}])
        result = self.run_retry(attempt)
        self.assertEqual(result.exit_code, ExitCode.OK)
        self.assertEqual(result.result, {"published": False})
        self.assertEqual(len(result.attempts), 2)
        self.cleanup.assert_called_once_with()
        self.assertEqual(self.clock.now(), 3)
        self.assertEqual([e["n"] for e in self.events() if e["event"] == "attempt_start"], [1, 2])
        self.assertEqual(len([e for e in self.events() if e["event"] == "cleanup"]), 2)

    def test_three_failures(self):
        attempt = Mock(side_effect=Occluded())
        result = self.run_retry(attempt)
        self.assertEqual(attempt.call_count, 3)
        self.assertEqual(self.cleanup.call_count, 3)
        self.assertEqual(len(result.attempts), 3)
        self.assertEqual(result.exit_code, ExitCode.FAILED_BEFORE_PUBLISH)
        self.assertFalse(result.budget_exhausted)
        self.assertLess(self.clock.now(), 180)

    def test_cleanup_failed_stops(self):
        for cleanup in (Mock(return_value="failed"), Mock(side_effect=Occluded())):
            attempt = Mock(side_effect=FailedBeforePublish())
            result = self.run_retry(attempt, cleanup)
            self.assertEqual(attempt.call_count, 1)
            self.assertEqual(result.attempts[0]["cleanup"], "failed")
            self.assertEqual(result.exit_code, ExitCode.FAILED_BEFORE_PUBLISH)

    def test_budget_counts_from_program_start(self):
        self.clock.advance(101)
        attempt = Mock()
        result = self.run_retry(attempt)
        attempt.assert_not_called()
        self.cleanup.assert_not_called()
        self.assertTrue(result.budget_exhausted)
        self.assertEqual(result.exit_code, ExitCode.FAILED_BEFORE_PUBLISH)
        self.assertEqual(result.attempts[0]["cleanup"], "预算耗尽")

    def test_no_new_attempt_when_pause_would_leave_less_than_fifty(self):
        def attempt():
            self.clock.advance(100)
            raise FailedBeforePublish()
        result = self.run_retry(Mock(side_effect=attempt))
        self.assertTrue(result.budget_exhausted)
        self.cleanup.assert_called_once_with()
        self.assertEqual(self.clock.now(), 100)

    def test_exactly_fifty_seconds_starts_attempt(self):
        self.clock.advance(100)
        attempt = Mock(return_value={})
        self.assertEqual(self.run_retry(attempt).exit_code, ExitCode.OK)
        attempt.assert_called_once_with()

    def test_deterministic_errors_cleanup_without_retry(self):
        for error in (TagNotFound(), TagAmbiguous()):
            attempt = Mock(side_effect=error)
            result = self.run_retry(attempt)
            self.assertEqual(attempt.call_count, 1)
            self.cleanup.assert_called_once_with()
            self.assertIs(result.error, error)
            self.assertEqual(result.exit_code, ExitCode.FAILED_BEFORE_PUBLISH)

    def test_bad_start_and_args_no_cleanup(self):
        for error in (StartStateError(), UsageError()):
            attempt = Mock(side_effect=error)
            result = self.run_retry(attempt)
            self.assertEqual(attempt.call_count, 1)
            self.cleanup.assert_not_called()
            self.assertEqual(result.exit_code, error.exit_code)
            self.assertEqual(self.driver.calls, [])

    def test_after_publish_zero_driver_calls_and_cleanup(self):
        for index, error in enumerate((UncertainAfterPublish(), Occluded(), StartStateError())):
            self.journal.close()
            self.journal = Journal(Path(self.temp.name) / f"publish-{index}.jsonl", self.clock)
            self.addCleanup(self.journal.close)
            def attempt():
                self.journal.about_to_click()
                raise error
            callback = Mock(side_effect=attempt)
            result = self.run_retry(callback)
            self.assertEqual(result.exit_code, ExitCode.UNCERTAIN_AFTER_PUBLISH)
            self.cleanup.assert_not_called()
            self.assertEqual(callback.call_count, 1)
            self.assertEqual(self.driver.calls, [])

    def test_uncertain_exception_without_intent(self):
        result = self.run_retry(Mock(side_effect=UncertainAfterPublish()))
        self.assertEqual(result.exit_code, ExitCode.UNCERTAIN_AFTER_PUBLISH)
        self.cleanup.assert_not_called()

    def test_error_step_then_journal_step(self):
        def attempt():
            self.journal.step_start(Step.SELECT_IMAGES)
            raise TagNotFound()
        result = self.run_retry(attempt)
        self.assertEqual(result.attempts[0]["step"], Step.SELECT_IMAGES)
        error = TagNotFound()
        error.step = Step.SET_VISIBILITY
        result = self.run_retry(Mock(side_effect=error))
        self.assertEqual(result.attempts[0]["step"], Step.SET_VISIBILITY)

    def test_unknown_attempt_step_serializes_as_null(self):
        result = self.run_retry(Mock(side_effect=TagNotFound()))
        self.assertIsNone(result.attempts[0]["step"])
        report = Report(run_id="20261005T120000-1", attempts=result.attempts,
                        error=result.error, exit_code=result.exit_code)
        path = write_report(self.temp.name, report)
        payload = json.loads(path.read_text())
        self.assertIsNone(payload["attempts"][0]["step"])

    def test_cleanup_can_run_past_150_but_not_170(self):
        self.clock.advance(99)
        self.driver.open_screen("editor")
        self.driver.click_has_no_effect(Selector(name="取消"))
        def attempt():
            self.clock.advance(64)
            raise FailedBeforePublish()
        result = self.run_retry(Mock(side_effect=attempt),
                                lambda: cleanup_own_windows(self.driver, self.clock))
        self.assertEqual(self.clock.now(), 170)
        self.assertEqual(result.attempts[0]["cleanup"], "failed")
        self.assertLess(self.clock.now(), 180)

    def test_cleanup_after_150_is_still_required(self):
        self.clock.advance(99)
        self.driver.open_screen("editor")
        def attempt():
            self.clock.advance(52)
            raise FailedBeforePublish()
        cleanup = Mock(side_effect=lambda: cleanup_own_windows(self.driver, self.clock))
        result = self.run_retry(Mock(side_effect=attempt), cleanup)
        cleanup.assert_called_once_with()
        self.assertFalse(self.driver.editor_open)
        self.assertTrue(result.budget_exhausted)
        self.assertLess(self.clock.now(), 170)

    def test_cleanup_scope_deadline_resets(self):
        self.clock.advance(99)
        def attempt():
            self.clock.advance(71)
            raise FailedBeforePublish()
        result = self.run_retry(attempt)
        self.cleanup.assert_not_called()
        self.assertEqual(result.attempts[0]["cleanup"], "failed")
        self.assertEqual(cleanup_own_windows(self.driver, self.clock), "ok")


class CleanupTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.driver = FakeDriver(self.clock, session_expired=False)

    def test_nested_windows_cleaned_in_order(self):
        self.driver.open_screen("editor")
        self.driver.open_screen("file_dialog")
        self.driver.open_screen("visibility")
        self.driver.open_screen("picker")
        self.assertEqual(cleanup_own_windows(self.driver, self.clock), "ok")
        self.assertFalse(self.driver.editor_open)
        self.assertEqual([w.title for w in self.driver.list_windows()], ["微信", "朋友圈"])
        inputs = [c for c in self.driver.calls if c[0] in ("click", "press_key")]
        self.assertEqual([c[0] for c in inputs], ["click", "press_key", "click", "click", "click"])
        self.assertEqual([c[2].name for c in inputs if c[2]], ["取消", "取消", "取消", "不保留"])
        self.assertLess(self.clock.now(), 180)

    def test_existing_confirmation(self):
        self.driver.open_screen("editor")
        self.driver.open_screen("confirm")
        self.assertEqual(cleanup_own_windows(self.driver, self.clock), "ok")
        self.assertFalse(self.driver.editor_open)
        self.assertEqual(len([c for c in self.driver.calls if c[0] == "click"]), 1)

    def test_confirmation_one_pixel_smaller_is_still_cleaned(self):
        # surface 实测：确认窗是 330×198，开发机上是 330×199；写死大小会留下确认窗，清理失败。
        self.driver.open_screen("editor")
        confirm = self.driver.open_screen("confirm")
        bounds = replace(confirm.bounds, h=confirm.bounds.h - 1)
        self.driver._windows[confirm.window_id] = replace(confirm, bounds=bounds)
        self.assertEqual(cleanup_own_windows(self.driver, self.clock), "ok")
        self.assertFalse(self.driver.editor_open)
        self.assertEqual([w.title for w in self.driver.list_windows()], ["微信", "朋友圈"])

    def test_occluded_action_raises_once_and_retries(self):
        window = self.driver.open_screen("editor")
        self.driver.occlude(window)
        self.assertEqual(cleanup_own_windows(self.driver, self.clock), "ok")
        self.assertEqual(len([c for c in self.driver.calls if c[0] == "raise_window"]), 1)
        self.assertEqual(len([c for c in self.driver.calls if c[0] == "click"]), 3)

    def test_second_occlusion_fails(self):
        self.driver.open_screen("editor")
        self.driver.fail(Selector(name="取消"), times=2)
        self.assertEqual(cleanup_own_windows(self.driver, self.clock), "failed")
        self.assertEqual(len([c for c in self.driver.calls if c[0] == "raise_window"]), 1)

    def test_no_effect_timeout_is_eight_seconds(self):
        self.driver.open_screen("file_dialog")
        self.driver.click_has_no_effect(Selector(name="取消"))
        self.assertEqual(cleanup_own_windows(self.driver, self.clock), "failed")
        self.assertEqual(self.clock.now(), 8)

    def test_missing_main_is_safe_failure(self):
        self.driver.remove_window(self.driver.list_windows()[0])
        self.assertEqual(cleanup_own_windows(self.driver, self.clock), "failed")
        self.assertFalse(any(c[0] in ("click", "press_key") for c in self.driver.calls))

    def test_duplicate_picker_is_safe_failure(self):
        self.driver.open_screen("picker")
        self.driver.open_screen("picker")
        self.assertEqual(cleanup_own_windows(self.driver, self.clock), "failed")
        self.assertFalse(any(c[0] == "click" for c in self.driver.calls))

    def test_unknown_window_not_closed(self):
        self.driver.open_screen("visibility")
        # 相同标题但未知大小不属于可以清理的弹窗。
        window = next(w for w in self.driver.list_windows() if w.title == "wechat")
        self.driver.set_window_frame(window, 0, 0, 500, 500)
        self.assertEqual(cleanup_own_windows(self.driver, self.clock), "failed")
        self.assertFalse(any(c[0] in ("click", "press_key") for c in self.driver.calls))

    def test_missing_list_is_not_success(self):
        window = self.driver.open_screen("moments")
        self.driver.set_elements(window, [])
        self.assertEqual(cleanup_own_windows(self.driver, self.clock), "failed")
        self.assertEqual(self.clock.now(), 8)

    def test_occlusion_does_not_add_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            with Journal(Path(directory) / "journal.jsonl", self.clock) as journal:
                def attempt():
                    self.driver.occlude(self.driver.open_screen("editor"))
                    raise TagNotFound()
                result = run_with_retries(self.driver, self.clock, journal, attempt,
                                          lambda: cleanup_own_windows(self.driver, self.clock), 0)
                self.assertEqual(len(result.attempts), 1)
                self.assertEqual(result.attempts[0]["cleanup"], "ok")
                self.assertEqual(len([c for c in self.driver.calls if c[0] == "raise_window"]), 1)


if __name__ == "__main__":
    unittest.main()
