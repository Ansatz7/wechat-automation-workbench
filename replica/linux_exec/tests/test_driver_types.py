"""驱动值类型和等待契约，不访问桌面。"""

from dataclasses import FrozenInstanceError, fields
import unittest
from unittest.mock import patch

from linux_exec.driver import (
    Rect, WindowInfo, Selector, Element, DriverError, Occluded, ElementNotFound,
    AmbiguousElement, ActionRejected, DriverTimeout, DriverUnavailable,
    FakeClock, SystemClock, wait_until, windows_intersect, find_windows,
)


class DriverTypesTests(unittest.TestCase):
    def test_values_are_equal_and_frozen(self):
        rect = Rect(1, 2, 3, 4)
        values = [rect, WindowInfo(1, "w", "假窗口", "fake", rect, True, 0),
                  Selector(role="button", depth=(2, 4)),
                  Element("button", "虚构", "", 2, rect, True, None)]
        for value in values:
            with self.subTest(value=type(value).__name__):
                same = type(value)(**{f.name: getattr(value, f.name) for f in fields(value)})
                self.assertEqual(value, same)
                with self.assertRaises(FrozenInstanceError):
                    setattr(value, fields(value)[0].name, None)
        self.assertFalse(any("handle" in f.name for f in fields(Element)))
        self.assertEqual(Selector().name_match, "exact")
        Selector(name_match="prefix", depth=0)
        for kwargs in ({"name_match": "invalid"}, {"depth": (-1, 2)},
                       {"depth": (3, 2)}, {"depth": [1, 2]}):
            with self.assertRaises(ValueError):
                Selector(**kwargs)

    def test_errors_do_not_expose_text(self):
        secret = "金丝雀控件文字"
        selector = Selector(name=secret, description=secret)
        window = WindowInfo(1, "w", secret, "fake", Rect(0, 0, 1, 1), True, 0)
        for cls in (DriverError, Occluded, ElementNotFound, AmbiguousElement,
                    ActionRejected, DriverTimeout, DriverUnavailable):
            error = cls(secret, selector=selector, window=window, matches=3)
            self.assertNotIn(secret, str(error))
            self.assertNotIn(secret, repr(error))
            self.assertIs(error.selector, selector)
            self.assertIs(error.window, window)
            self.assertEqual(error.matches, 3)

    def test_wait_uses_fake_time_and_returns_value(self):
        clock = FakeClock(10)
        result = object()
        with patch("time.sleep", side_effect=AssertionError("不得真睡眠")):
            self.assertIs(wait_until(lambda: result if clock.now() >= 10.5 else None,
                                     1, clock), result)
        self.assertEqual(clock.now(), 10.5)
        clock.advance(1)
        self.assertEqual(clock.now(), 11.5)

    def test_timeout_deadline_and_zero_budget(self):
        clock = FakeClock()
        with self.assertRaises(DriverTimeout):
            wait_until(lambda: False, 0.6, clock)
        self.assertAlmostEqual(clock.now(), 0.6)
        self.assertEqual(wait_until(lambda: "立即成立", 0, clock), "立即成立")
        with self.assertRaises(DriverTimeout):
            wait_until(lambda: False, 0, clock)
        with self.assertRaises(ValueError):
            wait_until(lambda: False, 1, clock, interval=0)
        with self.assertRaises(ValueError):
            clock.advance(-1)

    def test_system_clock(self):
        with patch("time.monotonic", return_value=42), patch("time.sleep") as sleep:
            clock = SystemClock()
            self.assertEqual(clock.now(), 42)
            clock.sleep(0.5)
            sleep.assert_called_once_with(0.5)

    def test_intersection_and_window_filters(self):
        rect = Rect(-10, 0, 10, 10)
        self.assertTrue(windows_intersect(rect, Rect(-1, 1, 3, 3)))
        self.assertFalse(windows_intersect(rect, Rect(0, 0, 3, 3)))
        self.assertFalse(windows_intersect(rect, Rect(-5, 10, 3, 3)))
        self.assertFalse(windows_intersect(rect, Rect(-5, 0, 0, 3)))
        windows = [WindowInfo(1, "a", "假窗口", "fake", rect, True, 0),
                   WindowInfo(2, "b", "别的窗口", "other", Rect(0, 0, 2, 2), False, 1)]
        class Stub:
            def list_windows(self):
                return windows
        self.assertEqual(find_windows(Stub()), windows)
        self.assertEqual(find_windows(Stub(), title="假窗口", app_name="fake", size=(10, 10)), windows[:1])
        self.assertEqual(find_windows(Stub(), size=(99, 99)), [])
        # 同一个弹窗在不同机器上大小可以差 1 像素（实测确认窗 330×199 与 330×198），容差 2。
        self.assertEqual(find_windows(Stub(), size=(11, 9)), windows[:1])
        self.assertEqual(find_windows(Stub(), size=(12, 8)), windows[:1])
        self.assertEqual(find_windows(Stub(), size=(13, 10)), [])
        self.assertEqual(find_windows(Stub(), size=(10, 7)), [])


if __name__ == "__main__":
    unittest.main()
