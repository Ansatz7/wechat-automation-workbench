import unittest
from dataclasses import replace

from linux_exec.driver import (ActionRejected, AmbiguousElement, DriverUnavailable,
                               FakeClock, Occluded, Rect, Selector, wait_until,
                               windows_intersect)
from linux_exec.fake_driver import FakeDriver
from linux_exec.fake_screens import CANARY


class TestFakeDriver(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.fake = FakeDriver(self.clock, session_expired=False)
        self.main = self.fake.list_windows()[0]

    def window(self, title):
        return next(w for w in self.fake.list_windows() if w.title == title)

    def settle(self):
        self.clock.sleep(self.fake.transition_delay)
        self.fake.list_windows()

    def click(self, window, name, depth=None, role=None):
        result = self.fake.click(window, Selector(name=name, depth=depth, role=role))
        self.assertIsNone(result)
        self.settle()

    def editor(self, count=1):
        self.click(self.main, "朋友圈")
        moments = self.window("朋友圈")
        self.click(moments, "发表", 5)
        dialog = self.window("选择文件")
        text = " ".join(f'"/虚构目录/假图{n}.png"' for n in range(count))
        value = self.fake.set_text(dialog, Selector(name="文件名称："), text)
        self.assertEqual(value, " ".join(f'"假图{n}.png"' for n in range(count)))
        self.click(dialog, "打开")
        self.assertTrue(self.fake.editor_open)
        return moments

    def visibility_dialog(self, moments):
        self.fake.click(moments, Selector(role="push button", depth=10))
        self.settle()
        return self.window("wechat")

    def picker(self, moments):
        dialog = self.visibility_dialog(moments)
        self.click(dialog, "不给谁看")
        return dialog, self.window("微信不给谁看")

    def test_session_expires_once_then_recovers(self):
        fake = FakeDriver(self.clock)
        with self.assertRaises(DriverUnavailable) as caught:
            fake.list_windows()
        self.assertEqual(str(caught.exception), "驱动不可用")
        windows = fake.list_windows()
        self.assertEqual(len(windows), 1)
        self.assertIsInstance(windows[0].window_id, str)

    def test_transitions_only_after_clock_advances(self):
        self.fake.click(self.main, Selector(name="朋友圈"))
        self.assertEqual(len(self.fake.list_windows()), 1)
        self.clock.advance(0.49)
        self.assertEqual(len(self.fake.list_windows()), 1)
        self.clock.advance(0.01)
        self.assertEqual(len(self.fake.list_windows()), 2)

    def test_preview_one_three_nine_images_and_text(self):
        for count in (1, 3, 9):
            with self.subTest(count=count):
                self.setUp()
                moments = self.editor(count)
                selector = Selector(role="text", depth=13)
                text = "虚构正文\n👨‍👩‍👧\t末行 "
                self.assertEqual(self.fake.set_text(moments, selector, text), text)
                self.assertEqual(self.fake.find(moments, selector).value, text)
                self.assertEqual(self.fake.image_count, count)
                self.assertEqual(self.fake.published_count, 0)
                self.assertEqual(self.fake.find_all(moments, Selector(depth=12)), [])
                self.assertTrue(self.fake.editor_open)

    def test_duplicate_publish_and_depth_range(self):
        moments = self.editor()
        with self.assertRaises(AmbiguousElement):
            self.fake.click(moments, Selector(name="发表"))
        self.assertEqual(len(self.fake.find_all(moments, Selector(name="发表", depth=(5, 8)))), 2)
        self.assertEqual(self.fake.find(moments, Selector(name="发表", depth=8)).depth, 8)
        self.assertEqual(self.fake.published_count, 0)

    def test_far_dialog_and_frame_offset_readback(self):
        self.click(self.main, "朋友圈")
        self.click(self.window("朋友圈"), "发表", 5)
        dialog = self.window("选择文件")
        self.assertFalse(windows_intersect(dialog.bounds, self.main.bounds))
        bounds = self.fake.set_window_frame(dialog, 520, 711, 608, 415)
        self.assertEqual(bounds, Rect(520, 749, 608, 415))
        self.assertTrue(windows_intersect(bounds, self.main.bounds))
        field = self.fake.find(dialog, Selector(name="文件名称："))
        self.assertEqual(field.frame.y, bounds.y + 320)

    def test_missing_file_readback_count(self):
        dialog = self.fake.open_screen("file_dialog")
        self.fake.set_dialog_readback_count(2)
        selector = Selector(name="文件名称：")
        value = self.fake.set_text(dialog, selector, '"/虚构/a.png" "/虚构/b.png" "/虚构/c.png"')
        self.assertEqual(value, '"a.png" "b.png"')
        self.assertEqual(self.fake.find(dialog, selector).value, value)
        self.assertFalse(self.fake.editor_open)

    def test_private_public_and_new_popup_ids(self):
        moments = self.editor()
        ids = []
        for choice in ("私密", "公开"):
            dialog = self.visibility_dialog(moments)
            ids.append(dialog.window_id)
            self.click(dialog, choice)
            self.click(dialog, "确定")
            row = self.fake.find(moments, Selector(role="push button", depth=10))
            self.assertEqual(row.name, "谁可以看  ")
            self.assertEqual(row.description, choice)
            with self.assertRaises(DriverUnavailable):
                self.fake.find_all(dialog, Selector())
        self.assertNotEqual(*ids)

    def test_picker_select_and_final_label(self):
        moments = self.editor()
        dialog, picker = self.picker(moments)
        tag = "虚构排除标签_金丝雀"
        self.assertEqual(self.fake.set_text(picker, Selector(name="搜索"), tag), tag)
        selector = Selector(role="check box", name=" " + tag, name_match="prefix")
        self.assertEqual(len(self.fake.find_all(picker, selector)), 1)
        self.click(picker, " " + tag + " 1人、虚构成员")
        self.click(picker, "完成")
        self.assertIsNone(self.fake.tag)  # 完成并不提交编辑页。
        self.click(dialog, "确定")
        row = self.fake.find(moments, Selector(role="push button", depth=10))
        self.assertEqual(row.name, f"不给谁看 - 标签: {tag} ")
        self.assertEqual(row.description, "")
        self.assertIsNone(self.fake.find(moments, Selector(name="谁可以看", name_match="prefix")))

    def test_cancelled_picker_mode_does_not_change_committed_label(self):
        moments = self.editor()
        dialog, picker = self.picker(moments)
        row = self.fake.find(picker, Selector(role="check box"))
        self.click(picker, row.name)
        self.click(picker, "完成")
        self.click(dialog, "确定")
        selector = Selector(role="push button", depth=10)
        committed = self.fake.find(moments, selector).name
        dialog = self.visibility_dialog(moments)
        self.click(dialog, "谁可以看")
        self.click(self.window("微信谁可以看"), "取消")
        self.click(dialog, "取消")
        self.assertEqual(self.fake.find(moments, selector).name, committed)

    def test_long_text_moves_visibility_but_not_final_buttons(self):
        moments = self.editor()
        publish = self.fake.find(moments, Selector(name="发表", depth=8)).frame
        self.fake.set_text(moments, Selector(role="text", depth=13), "虚" * 2000)
        row = self.fake.find(moments, Selector(role="push button", depth=10))
        self.assertGreater(row.frame.y, moments.bounds.y + moments.bounds.h)
        self.assertEqual(self.fake.find(moments, Selector(name="发表", depth=8)).frame, publish)

    def test_picker_zero_one_multiple_rows(self):
        moments = self.editor()
        _, picker = self.picker(moments)
        self.fake.set_text(picker, Selector(name="搜索"), "虚构搜索")
        for count in (0, 1, 3):
            self.fake.picker_rows(count)
            rows = self.fake.find_all(picker, Selector(role="check box", name=" 虚构搜索", name_match="prefix"))
            self.assertEqual(len(rows), count)

    def test_row_double_click_deselects(self):
        moments = self.editor()
        dialog, picker = self.picker(moments)
        row = self.fake.find(picker, Selector(role="check box"))
        self.click(picker, row.name)
        self.click(picker, row.name)
        self.click(picker, "完成")
        self.click(dialog, "确定")
        self.assertIsNone(self.fake.tag)

    def test_no_effect_row_and_missing_popup(self):
        moments = self.editor()
        self.fake.click_has_no_effect(Selector(role="push button", depth=10))
        self.fake.click(moments, Selector(role="push button", depth=10))
        self.settle()
        self.assertFalse(any(w.title == "wechat" for w in self.fake.list_windows()))
        self.setUp()
        moments = self.editor()
        dialog, picker = self.picker(moments)
        self.fake.click_has_no_effect(Selector(role="check box"))
        row = self.fake.find(picker, Selector(role="check box"))
        self.click(picker, row.name)
        self.click(picker, "完成")
        self.click(dialog, "确定")
        self.assertIsNone(self.fake.tag)

    def test_picker_cancel_and_visibility_escape(self):
        moments = self.editor()
        dialog, picker = self.picker(moments)
        row = self.fake.find(picker, Selector(role="check box"))
        self.click(picker, row.name)
        self.click(picker, "取消")
        self.fake.press_key(dialog, "Escape")
        self.settle()
        self.assertEqual(self.fake.visibility, "公开")
        self.assertIsNone(self.fake.tag)

    def test_selected_tag_persists_when_picker_reopens(self):
        moments = self.editor()
        dialog, picker = self.picker(moments)
        row = self.fake.find(picker, Selector(role="check box"))
        self.click(picker, row.name)
        self.click(picker, "完成")
        self.click(dialog, "不给谁看")
        picker = self.window("微信不给谁看")
        self.click(picker, row.name)  # 再次点取消已经保留的选择。
        self.click(picker, "完成")
        self.click(dialog, "确定")
        self.assertIsNone(self.fake.tag)

    def test_cleanup_keep_then_discard(self):
        moments = self.editor()
        self.click(moments, "取消", 8)
        confirm = self.window("wechat")
        self.click(confirm, "保留")
        self.assertTrue(self.fake.editor_open)
        self.click(moments, "取消", 8)
        self.click(self.window("wechat"), "不保留")
        self.assertFalse(self.fake.editor_open)
        self.assertIsNone(self.fake.find(moments, Selector(role="text", depth=13)))
        self.assertIsNotNone(self.fake.find(moments, Selector(role="list item", depth=7)))

    def test_publish_success_and_delayed_disappearance(self):
        moments = self.editor()
        self.fake.editor_stays_open_after_publish(60)
        self.fake.click(moments, Selector(name="发表", depth=8))
        self.clock.sleep(45)
        self.fake.list_windows()
        self.assertTrue(self.fake.editor_open)
        self.clock.sleep(15)
        self.fake.list_windows()
        self.assertFalse(self.fake.editor_open)
        self.assertEqual(self.fake.published_count, 1)
        self.fake.remove_window(moments)  # 真实环境里只有一个朋友圈窗口；留着旧的会压住新开的那个
        moments = self.editor()
        self.fake.editor_stays_open_after_publish(0.5)
        self.fake.click(moments, Selector(name="发表", depth=8))
        wait_until(lambda: not self.fake.find(moments, Selector(role="text", depth=13)), 2, self.clock)
        self.assertEqual(self.fake.published_count, 2)

    def test_occluded_prevents_input_until_raise(self):
        selector = Selector(name="朋友圈")
        self.fake.fail(selector, times=1, error=Occluded)
        for _ in range(2):
            with self.assertRaises(Occluded):
                self.fake.click(self.main, selector)
        self.settle()
        self.assertEqual(len(self.fake.list_windows()), 1)
        self.assertIsNone(self.fake.raise_window(self.main))
        self.click(self.main, "朋友圈")
        self.assertEqual(len(self.fake.list_windows()), 2)

    def test_can_occlude_any_window(self):
        moments = self.editor()
        for window in (self.main, moments, self.fake.open_screen("file_dialog"),
                       self.fake.open_screen("visibility"), self.fake.open_screen("confirm"),
                       self.fake.open_screen("picker")):
            self.fake.occlude(window)
            with self.assertRaises(Occluded):
                self.fake.press_key(window, "Shift")
            self.fake.raise_window(window)
            self.assertIsNone(self.fake.press_key(window, "Shift"))

    def test_nth_failure_is_deterministic(self):
        selector = Selector(name="朋友圈")
        self.fake.fail(selector, times=2, error=ActionRejected, nth=2, operation="find")
        self.assertIsNotNone(self.fake.find(self.main, selector))
        for _ in range(2):
            with self.assertRaises(ActionRejected):
                self.fake.find(self.main, selector)
        self.assertIsNotNone(self.fake.find(self.main, selector))

    def test_failure_selector_matches_more_specific_action(self):
        self.fake.fail(Selector(name="朋友圈"), error=ActionRejected)
        with self.assertRaises(ActionRejected):
            self.fake.click(self.main, Selector(role="push button", name="朋友圈", depth=5))
        self.click(self.main, "朋友圈", 5)

    def test_text_mismatch_override_and_guard_tree_override(self):
        moments = self.editor()
        selector = Selector(role="text", depth=13)
        self.fake.set_text_readback(selector, "虚构不符")
        self.assertEqual(self.fake.set_text(moments, selector, "虚构正文"), "虚构不符")
        publish = self.fake.find(moments, Selector(name="发表", depth=8))
        tree = self.fake.find_all(moments, Selector())
        tree.append(replace(publish, frame=Rect(0, 0, 20, 20)))
        self.fake.set_elements(moments, tree)
        with self.assertRaises(AmbiguousElement):
            self.fake.click(moments, Selector(name="发表", depth=8))
        self.assertEqual(self.fake.published_count, 0)

    def test_dynamic_canary_and_no_input_in_call_history(self):
        moments = self.editor()
        self.assertEqual(self.fake.find(moments, Selector(role="list item", depth=7)).name, CANARY)
        self.fake.set_text(moments, Selector(role="text", depth=13), "正文输入金丝雀")
        self.assertNotIn("正文输入金丝雀", repr(self.fake.calls))
        self.assertNotIn("虚构目录", repr(self.fake.calls))

    def test_pitfalls_can_be_disabled_independently(self):
        for pitfall in self.fake.pitfalls:
            fake = FakeDriver(self.clock, **{pitfall: False})
            self.assertFalse(fake.pitfalls[pitfall])
            self.assertTrue(all(value for key, value in fake.pitfalls.items() if key != pitfall))
        fake = FakeDriver(self.clock, session_expired=False, delayed_changes=False,
                          duplicate_publish=False, frame_offset=False,
                          basename_readback=False, far_dialog=False, dynamic_ids=False)
        main = fake.list_windows()[0]
        fake.click(main, Selector(name="朋友圈"))
        moments = next(w for w in fake.list_windows() if w.title == "朋友圈")
        fake.click(moments, Selector(name="发表"))
        dialog = next(w for w in fake.list_windows() if w.title == "选择文件")
        self.assertTrue(windows_intersect(main.bounds, dialog.bounds))
        self.assertEqual(fake.set_text(dialog, Selector(name="文件名称："), "/虚构/a.png"), "/虚构/a.png")
        self.assertEqual(fake.set_window_frame(dialog, 0, 0, 608, 415), Rect(0, 0, 608, 415))
        fake.click(dialog, Selector(name="打开"))
        self.assertEqual(len(fake.find_all(moments, Selector(name="发表"))), 1)


if __name__ == "__main__":
    unittest.main()
