"""流程测试只用虚构输入、假驱动和假时钟，不操作桌面。"""

from dataclasses import replace
import json
from pathlib import Path
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import patch

from linux_exec.cli import Args
from linux_exec.driver import (DriverTimeout, DriverUnavailable, FakeClock,
                               Occluded, Rect, Selector)
from linux_exec.fake_driver import FakeDriver
from linux_exec import moments_flow as flow
from linux_exec.report import (FailedBeforePublish, Journal, PlacementFailed,
                               StartStateError, Step, UncertainAfterPublish)


class MomentsFlowTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.driver = FakeDriver(self.clock, session_expired=False)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.log = Path(self.temp.name) / "attempt.jsonl"
        self.journal = Journal(self.log, self.clock)
        self.addCleanup(self.journal.close)
        self.args = Args("虚构正文\n🙂\t末行\n", [Path("/fake/image 1.png")], "public", [])
        self.visibility_calls = []
        self.visibility_hook = None
        stub = ModuleType("linux_exec.visibility")
        stub.set_visibility = self.set_visibility
        self.module_patch = patch.dict(sys.modules, {"linux_exec.visibility": stub})
        self.module_patch.start()
        self.addCleanup(self.module_patch.stop)

    def set_visibility(self, driver, clock, journal, window, mode, target):
        self.visibility_calls.append((window, mode, target))
        driver.visibility = {"public": "公开", "private": "私密", "exclude": "不给谁看"}[mode]
        driver.tag = target
        if self.visibility_hook:
            self.visibility_hook(window)

    def run_flow(self, started_at=0):
        return flow.run_attempt(self.driver, self.clock, self.journal, self.args, started_at)

    def clicks(self, selector):
        return [call for call in self.driver.calls if call[0] == "click" and call[2] == selector]

    def assert_no_publish(self):
        self.assertFalse(self.clicks(flow.PUBLISH))
        self.assertFalse(self.journal.publish_clicked)

    def assert_only_reads_after_publish(self):
        index = next(i for i, call in enumerate(self.driver.calls)
                     if call[0] == "click" and call[2] == flow.PUBLISH)
        self.assertTrue(all(call[0] in ("list_windows", "find", "find_all")
                            for call in self.driver.calls[index + 1:]))

    def test_success_with_one_three_nine_images(self):
        for count in (1, 3, 9):
            with self.subTest(count=count):
                self.driver = FakeDriver(self.clock, session_expired=False)
                self.args.media = [Path(f"/fake/image {n}.png") for n in range(count)]
                self.args.publish = True
                result = self.run_flow(self.clock.now())
                self.assertEqual(result, dict(published=True, text_matches=True,
                                             image_count_matches=True, visibility_matches=True))
                self.assertEqual(self.driver.published_count, 1)
                self.assertEqual(self.driver.image_count, 0)
                self.assert_only_reads_after_publish()

    def test_preview_leaves_editor_and_does_not_publish(self):
        result = self.run_flow()
        self.assertFalse(result["published"])
        self.assertTrue(self.driver.editor_open)
        self.assert_no_publish()
        events = [json.loads(line) for line in self.log.read_text().splitlines()]
        starts = [event["step"] for event in events if event["event"] == "step_start"]
        ends = [event["step"] for event in events if event["event"] == "step_end"]
        self.assertEqual(starts.count(Step.PLACE_WINDOW.value), 3)  # 朋友圈放置、拉高、选图框放置
        self.assertEqual(sorted(starts), sorted(ends))
        for step in (Step.FIND_MAIN_WINDOW, Step.CHECK_RESIDUAL_WINDOWS, Step.OPEN_MOMENTS,
                     Step.CHECK_EDITOR, Step.SELECT_IMAGES, Step.WRITE_TEXT,
                     Step.SET_VISIBILITY, Step.VERIFY):
            self.assertIn(step.value, starts)
        self.assertNotIn(Step.PUBLISH.value, starts)

    def test_missing_main(self):
        main = self.driver.list_windows()[0]
        self.driver.remove_window(main)
        with self.assertRaises(StartStateError):
            self.run_flow()
        self.assert_no_publish()

    def test_multiple_main(self):
        self.driver.open_screen("main")
        with self.assertRaises(StartStateError):
            self.run_flow()
        self.assert_no_publish()

    def test_offscreen_or_invalid_process_main_is_not_candidate(self):
        for field in ({"is_on_screen": False}, {"pid": 0}, {"app_name": "other"}):
            with self.subTest(field=field):
                self.driver = FakeDriver(self.clock, session_expired=False)
                main = self.driver.list_windows()[0]
                self.driver._windows[main.window_id] = replace(main, **field)
                with self.assertRaises(StartStateError):
                    self.run_flow()
                self.assert_no_publish()

    def test_residual_windows_all_fail_without_cleanup(self):
        for screen in ("file_dialog", "visibility", "confirm", "picker"):
            with self.subTest(screen=screen):
                self.driver = FakeDriver(self.clock, session_expired=False)
                self.driver.open_screen(screen)
                with self.assertRaises(StartStateError):
                    self.run_flow()
                self.assertFalse(any(c[0] in ("click", "press_key", "set_text", "set_window_frame")
                                     for c in self.driver.calls))

    def test_other_process_windows_are_ignored(self):
        other = self.driver.open_screen("visibility")
        self.driver._windows[other.window_id] = replace(other, pid=9999)
        self.assertFalse(self.run_flow()["published"])

    def test_existing_moments_is_reused(self):
        moments = self.driver.open_screen("moments")
        self.run_flow()
        self.assertEqual(self.visibility_calls[0][0].window_id, moments.window_id)
        self.assertFalse(self.clicks(Selector(role="push button", name="朋友圈", depth=5)))

    def test_multiple_moments_is_start_error(self):
        self.driver.open_screen("moments")
        self.driver.open_screen("moments")
        with self.assertRaises(StartStateError):
            self.run_flow()

    def test_existing_editor_always_fails_including_changed_visibility(self):
        for publish, mode in ((False, "公开"), (True, "不给谁看")):
            with self.subTest(publish=publish):
                self.driver = FakeDriver(self.clock, session_expired=False)
                self.driver.open_screen("editor")
                self.driver.visibility = mode
                self.driver.tag = "虚构标签" if publish else None
                self.args.publish = publish
                self.args.require_empty_editor = False
                with self.assertRaises(StartStateError):
                    self.run_flow()
                self.assertFalse(any(c[0] == "set_text" for c in self.driver.calls))
                self.assert_no_publish()

    def test_short_image_readback_never_opens_dialog(self):
        self.args.media = [Path(f"/fake/{n}.png") for n in range(3)]
        self.driver.set_dialog_readback_count(2)
        with self.assertRaises(FailedBeforePublish):
            self.run_flow()
        self.assertFalse(self.clicks(Selector(role="push button", name="打开", depth=2)))
        self.assertFalse(self.driver.editor_open)
        self.assert_no_publish()
        self.assertEqual(sum(c[0] == "set_text" for c in self.driver.calls), 1)

    def test_text_readback_must_be_exact(self):
        self.driver.set_text_readback(flow.TEXT, self.args.text.rstrip())
        with self.assertRaises(FailedBeforePublish):
            self.run_flow()
        self.assert_no_publish()
        # 先设可见范围再写正文（长正文会把可见范围行推到屏幕外），所以此时已经设过。
        self.assertEqual(len(self.visibility_calls), 1)

    def test_visibility_modes_and_target_interface(self):
        for mode in ("public", "private", "exclude"):
            with self.subTest(mode=mode):
                self.driver = FakeDriver(self.clock, session_expired=False)
                self.args.visibility = mode
                self.args.targets = [("tag", "虚构标签")] if mode == "exclude" else []
                self.assertTrue(self.run_flow()["visibility_matches"])
                self.assertEqual(self.visibility_calls[-1][1:],
                                 (mode, "虚构标签" if mode == "exclude" else None))

    def test_wrong_visibility_rejects(self):
        self.args.visibility = "private"
        self.visibility_hook = lambda window: setattr(self.driver, "visibility", "公开")
        with self.assertRaises(FailedBeforePublish):
            self.run_flow()
        self.assert_no_publish()

    def test_guard_duplicate_publish_rejects(self):
        def duplicate(window):
            elements = self.driver.find_all(window, Selector())
            button = next(e for e in elements if e.name == "发表" and e.depth == 8)
            self.driver.set_elements(window, elements + [button])
        self.visibility_hook = duplicate
        self.args.publish = True
        with self.assertRaises(FailedBeforePublish):
            self.run_flow()
        self.assert_no_publish()

    def test_guard_bad_geometry_rejects(self):
        for geometry in (Rect(0, 0, 112, 30), None, "above", "overlap", "outside"):
            with self.subTest(geometry=geometry):
                self.driver = FakeDriver(self.clock, session_expired=False)
                def corrupt(window):
                    elements = self.driver.find_all(window, Selector())
                    for n, e in enumerate(elements):
                        if e.name == "发表" and e.depth == 8:
                            bounds = e.frame
                            if geometry == "above":
                                bounds = replace(bounds, y=bounds.y - 1)
                            elif geometry == "overlap":
                                bounds = replace(bounds, x=window.bounds.x + 230)
                            elif geometry == "outside":
                                bounds = replace(bounds, x=window.bounds.x + window.bounds.w)
                            else:
                                bounds = geometry
                            elements[n] = replace(e, frame=bounds)
                    self.driver.set_elements(window, elements)
                self.visibility_hook = corrupt
                self.args.publish = True
                with self.assertRaises(FailedBeforePublish):
                    self.run_flow()
                self.assert_no_publish()

    def test_guard_missing_editor_controls_rejects(self):
        for selector in (flow.TEXT, flow.VISIBILITY, flow.CANCEL, flow.PUBLISH):
            with self.subTest(selector=selector):
                window = self.driver.open_screen("editor")
                elements = self.driver.find_all(window, Selector())
                elements = [e for e in elements if not self.driver._matches(e, selector)]
                self.driver.set_elements(window, elements)
                with self.assertRaises(FailedBeforePublish):
                    flow._guard(self.driver, window)
                self.assert_no_publish()
                self.driver.remove_window(window)

    def test_long_text_visibility_row_can_be_outside_window(self):
        self.args.text = "虚" * 2000
        self.args.publish = True
        self.assertTrue(self.run_flow()["published"])

    def test_about_to_click_is_durable_before_click(self):
        original = self.driver.click
        def click(window, selector):
            if selector == flow.PUBLISH:
                events = [json.loads(line)["event"] for line in self.log.read_text().splitlines()]
                self.assertEqual(events[-1], "about_to_click")
                self.assertTrue(self.journal.publish_clicked)
                self.assertNotIn("click_returned", events)
            return original(window, selector)
        self.args.publish = True
        with patch.object(self.driver, "click", side_effect=click):
            self.assertTrue(self.run_flow()["published"])
        events = [json.loads(line)["event"] for line in self.log.read_text().splitlines()]
        self.assertLess(events.index("about_to_click"), events.index("click_returned"))

    def test_publish_editor_disappears_success_and_then_no_calls(self):
        self.args.publish = True
        self.driver.editor_stays_open_after_publish(0)
        self.assertTrue(self.run_flow()["published"])
        count = len(self.driver.calls)
        self.clock.advance(100)
        self.assertEqual(len(self.driver.calls), count)
        self.assert_only_reads_after_publish()

    def test_publish_waits_45_seconds_then_never_calls_driver(self):
        self.args.publish = True
        self.driver.editor_stays_open_after_publish(100)
        with self.assertRaises(UncertainAfterPublish):
            self.run_flow()
        events = [json.loads(line) for line in self.log.read_text().splitlines()]
        returned = next(e["time"] for e in events if e["event"] == "click_returned")
        self.assertEqual(self.clock.now() - returned, 45)
        count = len(self.driver.calls)
        self.clock.advance(100)
        self.assertEqual(len(self.driver.calls), count)
        self.assert_only_reads_after_publish()
        self.assertEqual(events[-1]["error_kind"], "UncertainAfterPublish")

    def test_startup_170_seconds_caps_confirmation(self):
        self.clock.advance(150)
        self.driver.editor_stays_open_after_publish(100)
        self.args.publish = True
        with self.assertRaises(UncertainAfterPublish):
            self.run_flow(started_at=0)
        self.assertEqual(self.clock.now(), 170)
        self.assert_only_reads_after_publish()

    def test_click_error_stops_without_confirmation_or_writes(self):
        self.args.publish = True
        self.driver.fail(flow.PUBLISH, error=DriverUnavailable)
        with self.assertRaises(UncertainAfterPublish):
            self.run_flow()
        self.assertEqual(self.driver.calls[-1][0:3:2], ("click", flow.PUBLISH))
        self.assertTrue(self.journal.publish_clicked)
        self.assert_only_reads_after_publish()

    def test_publish_occlusion_does_not_raise_or_retry_after_intent(self):
        self.args.publish = True
        self.driver.fail(flow.PUBLISH, error=Occluded)
        with self.assertRaises(UncertainAfterPublish):
            self.run_flow()
        self.assertEqual(len(self.clicks(flow.PUBLISH)), 1)
        self.assertFalse(any(c[0] == "raise_window" for c in self.driver.calls))
        self.assert_only_reads_after_publish()

    def test_editor_absent_without_list_toolbar_is_not_success(self):
        self.args.publish = True
        original = self.driver.click
        def click(window, selector):
            original(window, selector)
            if selector == flow.PUBLISH:
                self.driver.set_elements(window, [])
        with patch.object(self.driver, "click", side_effect=click):
            with self.assertRaises(UncertainAfterPublish):
                self.run_flow()
        self.assert_only_reads_after_publish()

    def test_verification_rechecks_text_after_writing(self):
        self.args.publish = True
        original = self.driver.set_text

        def alter(window, selector, text):
            value = original(window, selector, text)
            if selector == flow.TEXT:
                self.driver.text = "虚构改写"  # 写入后被外部改写，读回仍是对的
            return value

        with patch.object(self.driver, "set_text", side_effect=alter):
            with self.assertRaises(FailedBeforePublish):
                self.run_flow()
        self.assert_no_publish()

    def test_visibility_is_set_before_text_is_written(self):
        order = []
        original = self.driver.set_text
        self.visibility_hook = lambda window: order.append("visibility")

        def spy(window, selector, text):
            if selector == flow.TEXT:
                order.append("text")
            return original(window, selector, text)

        with patch.object(self.driver, "set_text", side_effect=spy):
            self.run_flow()
        self.assertEqual(order, ["visibility", "text"])

    def test_confirmation_driver_failure_stops_immediately(self):
        self.args.publish = True
        original = self.driver.click
        def click(window, selector):
            original(window, selector)
            if selector == flow.PUBLISH:
                self.driver.fail(operation="list_windows", error=DriverUnavailable)
        with patch.object(self.driver, "click", side_effect=click):
            with self.assertRaises(UncertainAfterPublish):
                self.run_flow()
        self.assertEqual(self.driver.calls[-1][0], "list_windows")
        self.assert_only_reads_after_publish()

    def test_pre_publish_occlusion_raises_once_and_retries(self):
        self.driver.fail(flow.TOOLBAR, error=Occluded)
        self.assertFalse(self.run_flow()["published"])
        self.assertEqual(sum(c[0] == "raise_window" for c in self.driver.calls), 1)

    def test_main_window_over_moments_window_is_handled_before_first_click(self):
        # surface 实测：主窗口压在朋友圈窗口上，驱动不报遮挡，点顶栏相机悄悄无效，流程在选图超时。
        main = next(w for w in self.driver.list_windows() if w.title == "微信")
        self.driver.open_screen("moments")
        self.driver.raise_window(main)
        before = len(self.driver.calls)  # 不算上面搭场景的那次提窗
        self.assertEqual(self.run_flow(), dict(published=False, text_matches=True,
                                              image_count_matches=True, visibility_matches=True))
        calls = [c[0] if c[0] != "click" else ("click", c[2]) for c in self.driver.calls[before:]]
        self.assertEqual(calls.count("raise_window"), 1)
        self.assertLess(calls.index("raise_window"), calls.index(("click", flow.TOOLBAR)))

    def test_no_raise_when_moments_window_is_already_in_front(self):
        self.run_flow()
        self.assertFalse(any(c[0] == "raise_window" for c in self.driver.calls))

    def test_placement_accepts_titlebar_offset(self):
        self.run_flow()
        frames = [c for c in self.driver.calls if c[0] == "set_window_frame"]
        self.assertEqual(len(frames), 2)  # 朋友圈窗口拉高一次，选图框搬一次；朋友圈与主窗口已相交不用搬位。

    def test_placement_still_nonintersecting_rejects(self):
        with patch.object(self.driver, "set_window_frame", return_value=Rect(5000, 5000, 608, 415)):
            with self.assertRaises(PlacementFailed):
                self.run_flow()
        self.assert_no_publish()

    def test_window_appearance_timeouts_use_fake_clock(self):
        for selector, timeout in ((Selector(role="push button", name="朋友圈", depth=5), 8),
                                  (flow.TOOLBAR, 8),
                                  (Selector(role="push button", name="打开", depth=2), 12)):
            with self.subTest(selector=selector):
                self.clock = FakeClock()
                self.driver = FakeDriver(self.clock, session_expired=False)
                self.driver.click_has_no_effect(selector)
                with self.assertRaises(DriverTimeout):
                    self.run_flow()
                self.assertGreaterEqual(self.clock.now(), timeout)
                self.assertLess(self.clock.now(), timeout + 2)
                self.assert_no_publish()


if __name__ == "__main__":
    unittest.main()
