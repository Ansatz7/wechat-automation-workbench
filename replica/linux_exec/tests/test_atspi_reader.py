"""只用注入的 AT-SPI 桩，不连接无障碍总线或真实微信。"""

import builtins
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from linux_exec.atspi_reader import AtspiReader
from linux_exec.driver import (ActionRejected, AmbiguousElement,
                               DriverUnavailable, ElementNotFound, Rect, Selector)


CANARY = "虚构金丝雀不得出现在错误里"
POPUP = Rect(100, 200, 410, 485)
PICKER = Rect(120, 220, 770, 610)


class Node:
    def __init__(self, role="filler", name="", children=(), frame=None,
                 description="", enabled=True, value=None, editable=False):
        self.role = role
        self.name = name
        self.children = list(children)
        self.frame = frame
        self.description = description
        self.enabled = enabled
        self.value = value
        self.editable = editable
        self.writes = []
        self.transform = lambda text: text
        self.write_ok = True

    def get_name(self):
        return self.name

    def get_role_name(self):
        return self.role

    def get_description(self):
        return self.description

    def get_child_count(self):
        return len(self.children)

    def get_child_at_index(self, index):
        return self.children[index]

    def get_component_iface(self):
        return self if self.frame is not None else None

    def get_extents(self, coords):
        assert coords == StubAtspi.CoordType.SCREEN
        return SimpleNamespace(x=self.frame.x, y=self.frame.y,
                               width=self.frame.w, height=self.frame.h)

    def get_state_set(self):
        return self

    def contains(self, state):
        assert state == StubAtspi.StateType.ENABLED
        return self.enabled

    def get_text_iface(self):
        return self if self.value is not None else None

    def get_text(self):
        # 与真实绑定一致：Accessible.get_text() 不带参数，误用会像真实环境一样报错。
        raise TypeError("Atspi.Accessible.get_text() takes exactly 1 argument (3 given)")

    def get_editable_text_iface(self):
        return self if self.editable else None


class _Text:
    @staticmethod
    def get_text(node, start, end):
        assert (start, end) == (0, -1)
        return node.value


class _EditableText:
    @staticmethod
    def set_text_contents(node, text):
        node.writes.append(text)
        if node.write_ok:
            node.value = node.transform(text)
        return node.write_ok


class StubAtspi:
    CoordType = SimpleNamespace(SCREEN=1)
    StateType = SimpleNamespace(ENABLED=2)
    Text = _Text
    EditableText = _EditableText

    def __init__(self, apps):
        self.desktop = Node(children=apps)

    def get_desktop(self, index):
        assert index == 0
        return self.desktop


def reader_for(*windows):
    return AtspiReader(StubAtspi([Node(name="WeChAt", children=windows)]))


def popup():
    radios = [Node("radio button", name,
                   frame=Rect(157, 302 + n * 62, 296, 62),
                   description="虚构说明")
              for n, name in enumerate(("公开", "私密", "谁可以看", "不给谁看"))]
    buttons = [Node("button", "确定", frame=Rect(189, 598, 112, 30)),
               Node("button", "取消", frame=Rect(309, 598, 112, 30))]
    return Node(children=[Node(children=radios + buttons)], frame=POPUP)


def picker(row_count=1):
    search = Node("text", "搜索", value="", editable=True,
                  frame=Rect(195, 304, 240, 22))
    rows = [Node("check box", f" 虚构标签{n} 2人、虚构成员",
                 frame=Rect(145, 337 + n * 58, 320, 58))
            for n in range(row_count)]
    listing = Node("list", "虚构列表", children=rows,
                   frame=Rect(145, 337, 320, 468))
    root = Node(frame=PICKER, children=[
        Node(children=[search]), listing,
        Node("button", "完成", frame=Rect(541, 751, 112, 30)),
        Node("button", "取消", frame=Rect(677, 751, 112, 30)),
    ])
    return root, search, listing


class AtspiReaderTests(unittest.TestCase):
    def test_popup_normalizes_roles_and_has_stable_window_relative_depth(self):
        reader = reader_for(popup())
        elements = reader.read(POPUP)
        self.assertEqual(elements, reader.read(POPUP))
        self.assertEqual(elements[0].depth, 0)
        self.assertEqual(elements[0].role, "filler")
        radios = [e for e in elements if e.role == "radio button"]
        self.assertEqual([e.name for e in radios],
                         ["公开", "私密", "谁可以看", "不给谁看"])
        self.assertTrue(all(e.depth == 2 for e in radios))
        self.assertTrue(all(e.description == "虚构说明" for e in radios))
        self.assertTrue(all(e.enabled for e in radios))
        self.assertEqual(radios[0].frame, Rect(157, 302, 296, 62))
        self.assertEqual([e.name for e in elements if e.role == "push button"],
                         ["确定", "取消"])
        self.assertFalse(any(e.role == "button" for e in elements))

    def test_matches_geometry_not_title_or_role_and_ignores_other_apps(self):
        target = popup()
        wrong_position = Node(name=CANARY, frame=Rect(101, 200, 410, 485))
        wrong_size = Node(name=CANARY, frame=Rect(100, 200, 411, 485))
        other_app = Node(name="other", children=[Node(name=CANARY, frame=POPUP)])
        api = StubAtspi([other_app, Node(name="WECHAT", children=[
            wrong_position, wrong_size, target])])
        elements = AtspiReader(api).read(POPUP)
        self.assertNotIn(CANARY, [e.name for e in elements])
        self.assertEqual(elements[0].frame, POPUP)

    def test_missing_and_duplicate_windows_fail_closed(self):
        for reader, error in ((reader_for(popup()), ElementNotFound),
                              (reader_for(popup(), popup()), AmbiguousElement)):
            bounds = Rect(0, 0, 1, 1) if error is ElementNotFound else POPUP
            with self.assertRaises(error) as caught:
                reader.read(bounds)
            self.assertNotIn(CANARY, str(caught.exception))

    def test_picker_tree_and_rows_preserve_names(self):
        root, _, _ = picker()
        root.children.append(Node("label", "虚构标题", enabled=False))
        reader = reader_for(root)
        elements = reader.read(PICKER)
        search = next(e for e in elements if e.name == "搜索")
        self.assertEqual((search.role, search.depth, search.value), ("text", 2, ""))
        self.assertEqual([e.name for e in elements if e.role == "push button"],
                         ["完成", "取消"])
        label = next(e for e in elements if e.role == "label")
        self.assertFalse(label.enabled)
        self.assertIsNone(label.frame)
        self.assertIsNone(label.value)
        rows = reader.list_rows(PICKER, Selector(role="list"))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].role, "check box")
        self.assertTrue(rows[0].name.startswith(" 虚构标签0"))
        self.assertEqual(rows[0].depth, 2)

    def test_zero_and_multiple_rows_and_no_neighboring_rows(self):
        for count in (0, 3):
            with self.subTest(count=count):
                root, _, _ = picker(count)
                root.children.append(Node("list", "其他列表", children=[
                    Node("check box", CANARY)]))
                reader = reader_for(root)
                rows = reader.list_rows(PICKER, Selector(role="list", name="虚构列表"))
                self.assertEqual(len(rows), count)
                self.assertNotIn(CANARY, [e.name for e in rows])

    def test_set_text_reads_back_actual_value_and_can_clear(self):
        root, search, _ = picker()
        reader = reader_for(root)
        selector = Selector(role="text", name="搜索", depth=(1, 3))
        search.transform = lambda text: text + "读回后缀" if text else text
        self.assertEqual(reader.set_text(PICKER, selector, "虚构中文"),
                         "虚构中文读回后缀")
        self.assertEqual(reader.set_text(PICKER, selector, ""), "")
        self.assertEqual(search.writes, ["虚构中文", ""])
        self.assertEqual(next(e for e in reader.read(PICKER)
                              if e.name == "搜索").value, "")

    def test_selectors_exact_prefix_description_and_depth(self):
        root, search, _ = picker()
        search.name = "搜索测试"
        search.description = "虚构搜索说明"
        reader = reader_for(root)
        selector = Selector(role="text", name="搜索", name_match="prefix",
                            description="虚构搜索说明", depth=2)
        self.assertEqual(reader.set_text(PICKER, selector, "新值"), "新值")
        for wrong in (Selector(name="搜索"), Selector(depth=3),
                      Selector(description=CANARY)):
            with self.assertRaises(ElementNotFound):
                reader.set_text(PICKER, wrong, CANARY)
        self.assertEqual(search.writes, ["新值"])

    def test_missing_and_ambiguous_selectors_do_not_write_or_leak(self):
        root, search, listing = picker()
        second = Node("text", "搜索", value="", editable=True)
        root.children.append(second)
        reader = reader_for(root)
        cases = [(lambda: reader.set_text(PICKER, Selector(name=CANARY), CANARY),
                  ElementNotFound),
                 (lambda: reader.set_text(PICKER, Selector(name="搜索"), CANARY),
                  AmbiguousElement),
                 (lambda: reader.list_rows(PICKER, Selector(name=CANARY)),
                  ElementNotFound)]
        root.children.append(Node("list", listing.name))
        cases.append((lambda: reader.list_rows(PICKER, Selector(role="list")),
                      AmbiguousElement))
        for call, error in cases:
            with self.assertRaises(error) as caught:
                call()
            self.assertNotIn(CANARY, str(caught.exception))
        self.assertEqual(search.writes, [])
        self.assertEqual(second.writes, [])

    def test_rejected_write_has_fixed_message(self):
        for change in ("disabled", "no_editable", "false_result", "no_readback"):
            with self.subTest(change=change):
                root, search, _ = picker()
                if change == "disabled":
                    search.enabled = False
                elif change == "no_editable":
                    search.editable = False
                elif change == "false_result":
                    search.write_ok = False
                else:
                    search.transform = lambda text: None
                with self.assertRaises(ActionRejected) as caught:
                    reader_for(root).set_text(PICKER, Selector(name="搜索"), CANARY)
                self.assertNotIn(CANARY, str(caught.exception))

    def test_backend_failure_does_not_leak_exception(self):
        root, _, _ = picker()
        reader = reader_for(root)
        with patch.object(root, "get_name", side_effect=RuntimeError(CANARY)):
            for call in (lambda: reader.read(PICKER),
                         lambda: reader.set_text(PICKER, Selector(name=CANARY), CANARY),
                         lambda: reader.list_rows(PICKER, Selector(name=CANARY))):
                with self.assertRaises(DriverUnavailable) as caught:
                    call()
                self.assertEqual(str(caught.exception), "驱动不可用")
                self.assertTrue(caught.exception.__suppress_context__)

    def test_missing_gi_import_is_safe_and_methods_fail_only_when_called(self):
        original_import = builtins.__import__

        def no_gi(name, *args, **kwargs):
            if name == "gi" or name.startswith("gi."):
                raise ImportError(CANARY)
            return original_import(name, *args, **kwargs)

        path = Path(__file__).resolve().parents[1] / "atspi_reader.py"
        spec = importlib.util.spec_from_file_location("linux_exec._missing_gi", path)
        module = importlib.util.module_from_spec(spec)
        with patch("builtins.__import__", side_effect=no_gi):
            spec.loader.exec_module(module)
        reader = module.AtspiReader()
        for call in (lambda: reader.read(PICKER),
                     lambda: reader.set_text(PICKER, Selector(name=CANARY), CANARY),
                     lambda: reader.list_rows(PICKER, Selector(name=CANARY))):
            with self.assertRaises(DriverUnavailable) as caught:
                call()
            self.assertNotIn(CANARY, str(caught.exception))
        self.assertTrue(module.AtspiReader(StubAtspi([
            Node(name="wechat", children=[popup()])])).read(POPUP))


if __name__ == "__main__":
    unittest.main()
