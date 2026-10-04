"""集成补丁：清理判据统一、单张图写法、空树起始状态、标签行收窄。"""

from pathlib import Path
import tempfile
import unittest

from linux_exec import moments_flow as flow
from linux_exec import retry, visibility
from linux_exec.cli import Args
from linux_exec.driver import Element, FakeClock, Rect, Selector
from linux_exec.fake_driver import FakeDriver
from linux_exec.report import (FailedBeforePublish, Journal, PlacementFailed,
                               StartStateError,
                               TagAmbiguous, TagNotFound)


class FlowPatchTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.driver = FakeDriver(self.clock, session_expired=False)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.journal = Journal(Path(self.temp.name) / "j.jsonl", self.clock)
        self.addCleanup(self.journal.close)

    def run_flow(self, media):
        args = Args("虚构正文", media, "public", [])
        return flow.run_attempt(self.driver, self.clock, self.journal, args, 0)

    def test_single_image_is_written_without_quotes_and_counts_one(self):
        result = self.run_flow([Path("/fake/image 1.png")])
        self.assertTrue(result["image_count_matches"])

    def test_single_image_readback_with_quotes_also_counts_one(self):
        self.driver.pitfalls["basename_readback"] = True
        result = self.run_flow([Path("/fake/a.png")])
        self.assertTrue(result["image_count_matches"])

    def test_single_image_full_path_readback_counts_one(self):
        self.driver.pitfalls["basename_readback"] = False
        result = self.run_flow([Path("/fake/a.png")])
        self.assertTrue(result["image_count_matches"])

    def test_single_image_empty_readback_fails_before_opening(self):
        self.driver.set_dialog_readback_count(0)
        with self.assertRaises(FailedBeforePublish):
            self.run_flow([Path("/fake/a.png")])

    def test_unreadable_moments_window_is_a_start_state_error(self):
        window = self.driver.open_screen("moments")
        self.driver.set_elements(window, [])
        with self.assertRaises(StartStateError):
            self.run_flow([Path("/fake/a.png")])


class MomentsHeightTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.driver = FakeDriver(self.clock, session_expired=False)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.journal = Journal(Path(self.temp.name) / "j.jsonl", self.clock)
        self.addCleanup(self.journal.close)
        self.args = Args("虚构正文", [Path("/fake/a.png")], "public", [])

    def moments(self):
        return next(w for w in self.driver.list_windows() if w.title == "朋友圈")

    def test_short_moments_window_is_resized_before_the_editor(self):
        self.assertLess(self.driver.open_screen("moments").bounds.h, flow.MIN_MOMENTS_HEIGHT)
        flow.run_attempt(self.driver, self.clock, self.journal, self.args, 0)
        self.assertGreaterEqual(self.moments().bounds.h, flow.MIN_MOMENTS_HEIGHT)

    def test_tall_enough_window_is_left_alone(self):
        window = self.driver.open_screen("moments")
        self.driver.set_window_frame(window, window.bounds.x, window.bounds.y,
                                     window.bounds.w, 900)
        before = [c for c in self.driver.calls if c[0] == "set_window_frame"]
        flow.run_attempt(self.driver, self.clock, self.journal, self.args, 0)
        frames = [c for c in self.driver.calls if c[0] == "set_window_frame"]
        # 只剩选择文件窗口那一次搬位，没有再拉高朋友圈窗口。
        self.assertEqual(len(frames) - len(before), 1)

    def test_window_that_cannot_grow_is_a_placement_failure(self):
        self.driver.open_screen("moments")
        with patch_set_frame(self.driver, Rect(740, 971, 440, 560)):
            with self.assertRaises(PlacementFailed):
                flow.run_attempt(self.driver, self.clock, self.journal, self.args, 0)


def patch_set_frame(driver, rect):
    from unittest.mock import patch
    return patch.object(driver, "set_window_frame", return_value=rect)


class CleanupSignatureTests(unittest.TestCase):
    def test_empty_feed_does_not_make_cleanup_fail(self):
        clock = FakeClock()
        driver = FakeDriver(clock, session_expired=False)
        window = driver.open_screen("moments")
        driver.set_elements(window, [
            Element("push button", "发表", "", 5, Rect(900, 990, 40, 28), True, None)])
        self.assertEqual(retry.cleanup_own_windows(driver, clock), "ok")


class VisibilityOcclusionTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.driver = FakeDriver(self.clock, session_expired=False)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.journal = Journal(Path(self.temp.name) / "j.jsonl", self.clock)
        self.addCleanup(self.journal.close)

    def test_occluded_click_raises_window_once_then_retries(self):
        window = self.driver.open_screen("editor")
        self.driver.fail(Selector(role="push button", depth=10), times=1)
        visibility.set_visibility(self.driver, self.clock, self.journal, window,
                                  "private", None)
        self.assertEqual(self.driver.visibility, "私密")
        self.assertEqual([c[0] for c in self.driver.calls].count("raise_window"), 1)

    def test_occlusion_on_the_dialog_click_is_also_handled(self):
        window = self.driver.open_screen("editor")
        self.driver.fail(Selector(role="radio button", name="私密"), times=1)
        visibility.set_visibility(self.driver, self.clock, self.journal, window,
                                  "private", None)
        self.assertEqual(self.driver.visibility, "私密")
        self.assertEqual([c[0] for c in self.driver.calls].count("raise_window"), 1)


class _Row:
    def __init__(self, name):
        self.name = name


class _StubDriver:
    def __init__(self, names):
        self.names = names

    def find_all(self, window, selector):
        return [_Row(n) for n in self.names
                if (n.startswith(selector.name) if selector.name_match == "prefix"
                    else n == selector.name)]


class PickTagRowTests(unittest.TestCase):
    def test_single_row_uses_prefix_selector(self):
        picked = visibility.pick_tag_row(_StubDriver([" 标签 4人、成员"]), None, "标签")
        self.assertEqual(picked.name, " 标签")

    def test_longer_tag_sharing_the_prefix_is_narrowed_by_trailing_space(self):
        picked = visibility.pick_tag_row(
            _StubDriver([" 标签 4人、成员", " 标签2 1人、别人"]), None, "标签")
        self.assertEqual(picked.name, " 标签 ")

    def test_no_row_is_tag_not_found(self):
        with self.assertRaises(TagNotFound):
            visibility.pick_tag_row(_StubDriver([" 别的 1人"]), None, "标签")

    def test_still_ambiguous_after_narrowing(self):
        with self.assertRaises(TagAmbiguous):
            visibility.pick_tag_row(
                _StubDriver([" 标签 4人", " 标签 2人"]), None, "标签")

    def test_two_rows_none_exact_is_ambiguous(self):
        with self.assertRaises(TagAmbiguous):
            visibility.pick_tag_row(_StubDriver([" 标签1 4人", " 标签2 2人"]), None, "标签")


if __name__ == "__main__":
    unittest.main()
