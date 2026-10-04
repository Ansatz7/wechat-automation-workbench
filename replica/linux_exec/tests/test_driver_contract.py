"""Driver 的通用行为测试；其他实现只需提供 make_contract_fixture。

fixture 返回 driver/window/unique/missing/multiple/text/frame_request。
窗口预先含唯一按钮、同名多个按钮和可写文本；session 应已准备好。
真实驱动只可在用户同意后使用专门测试窗口，不能直接操作微信。
"""

import unittest

from linux_exec.driver import (AmbiguousElement, ElementNotFound, FakeClock,
                               Rect, Selector)
from linux_exec.fake_driver import FakeDriver


class ContractTests:
    def setUp(self):
        fixture = self.make_contract_fixture()
        self.driver = fixture["driver"]
        self.window = fixture["window"]
        self.unique = fixture["unique"]
        self.missing = fixture["missing"]
        self.multiple = fixture["multiple"]
        self.text_selector = fixture["text"]
        self.frame_request = fixture["frame_request"]

    def test_find_zero_one_multiple(self):
        self.assertIsNone(self.driver.find(self.window, self.missing))
        self.assertIsNotNone(self.driver.find(self.window, self.unique))
        with self.assertRaises(AmbiguousElement):
            self.driver.find(self.window, self.multiple)

    def test_find_all(self):
        self.assertEqual(self.driver.find_all(self.window, self.missing), [])
        self.assertEqual(len(self.driver.find_all(self.window, self.unique)), 1)
        self.assertGreater(len(self.driver.find_all(self.window, self.multiple)), 1)

    def test_click_zero_one_multiple(self):
        with self.assertRaises(ElementNotFound):
            self.driver.click(self.window, self.missing)
        with self.assertRaises(AmbiguousElement):
            self.driver.click(self.window, self.multiple)
        self.assertIsNone(self.driver.click(self.window, self.unique))

    def test_set_text_returns_readback(self):
        value = self.driver.set_text(self.window, self.text_selector, "虚构正文\n🙂")
        self.assertIsInstance(value, str)
        self.assertEqual(value, self.driver.find(self.window, self.text_selector).value)

    def test_set_text_requires_unique(self):
        with self.assertRaises(ElementNotFound):
            self.driver.set_text(self.window, self.missing, "虚构文字")
        with self.assertRaises(AmbiguousElement):
            self.driver.set_text(self.window, self.multiple, "虚构文字")

    def test_set_window_frame_returns_readback(self):
        result = self.driver.set_window_frame(self.window, *self.frame_request)
        self.assertIsInstance(result, Rect)
        current = next(w for w in self.driver.list_windows()
                       if w.window_id == self.window.window_id)
        self.assertEqual(result, current.bounds)

    def test_press_key(self):
        self.assertIsNone(self.driver.press_key(self.window, "Shift"))

    def test_error_text_does_not_contain_control_names(self):
        for selector, error in ((self.missing, ElementNotFound),
                                (self.multiple, AmbiguousElement)):
            with self.assertRaises(error) as caught:
                self.driver.click(self.window, selector)
            self.assertEqual(str(caught.exception), error.message)
            if selector.name:
                self.assertNotIn(selector.name, str(caught.exception))


class TestFakeDriverContract(ContractTests, unittest.TestCase):
    def make_contract_fixture(self):
        driver = FakeDriver(FakeClock(), session_expired=False)
        window = driver.open_screen("editor")
        return {"driver": driver, "window": window,
                "unique": Selector(role="push button", name="取消", depth=8),
                "missing": Selector(name="虚构不存在控件_金丝雀"),
                "multiple": Selector(name="发表"),
                "text": Selector(role="text", depth=13),
                "frame_request": (520, 711, 440, 560)}


if __name__ == "__main__":
    unittest.main()
