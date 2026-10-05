"""9 张图时「谁可以看」一行被挤到操作条下方：先滚动卡片再点（实测行为的假驱动版）。"""

from pathlib import Path
import tempfile
import unittest

from linux_exec import moments_flow as flow
from linux_exec import visibility
from linux_exec.cli import Args
from linux_exec.driver import ActionRejected, FakeClock, Selector
from linux_exec.fake_driver import FakeDriver
from linux_exec.report import Journal, PlacementFailed


class ScrollRevealTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.driver = FakeDriver(self.clock, session_expired=False)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.journal = Journal(Path(self.temp.name) / "j.jsonl", self.clock)
        self.addCleanup(self.journal.close)

    def media(self, n):
        return [Path(f"/fake/{i}.png") for i in range(n)]

    def run_flow(self, n, visibility="private"):
        args = Args("虚构正文", self.media(n), visibility, [])
        return flow.run_attempt(self.driver, self.clock, self.journal, args, 0)

    def scrolls(self):
        return [c for c in self.driver.calls if c[0] == "scroll"]

    def test_nine_images_scroll_before_clicking_row(self):
        result = self.run_flow(9)
        self.assertTrue(result["visibility_matches"])
        self.assertTrue(self.scrolls())

    def test_one_image_needs_no_scroll(self):
        result = self.run_flow(1)
        self.assertTrue(result["visibility_matches"])
        self.assertEqual(self.scrolls(), [])

    def test_scroll_rejects_bad_direction(self):
        self.driver.open_screen("moments")
        window = self.driver.list_windows()[-1]
        with self.assertRaises(ActionRejected):
            self.driver.scroll(window, Selector(role="push button", name="发表", depth=5),
                               "sideways", 1)

    def test_scroll_that_never_reveals_row_is_placement_failure(self):
        original = self.driver.scroll
        self.driver.scroll = lambda *a, **k: None  # 滚动无效
        with self.assertRaises(PlacementFailed):
            self.run_flow(9)
        self.driver.scroll = original


if __name__ == "__main__":
    unittest.main()
