"""可注入时钟的微信状态机，仅用于测试，不访问桌面或业务文件。

FakeDriver(clock, **pitfalls) 默认第一次调用抛 DriverUnavailable，之后恢复。
可分别关闭 session_expired/duplicate_publish/far_dialog/frame_offset/
basename_readback/dynamic_ids/delayed_changes/thumbnails_hidden。
fail(selector=None, times=1, error=Occluded, operation='click', nth=1) 注入故障；
selector=None 匹配该操作的所有控件。occlude(window) 持续到 raise_window。
set_dialog_readback_count(n)、editor_stays_open_after_publish(seconds)、
picker_rows(n)、click_has_no_effect(selector) 是常用流程故障。
open_screen/remove_window/set_elements 可构造起始异常或破坏发表守卫；
set_text_readback(selector, value) 可构造正文校验失败。
windows/elements 始终返回数据快照；calls 只记录操作、窗口 id 和选择器，不记录输入。
"""

from dataclasses import replace
import re

from .driver import (ActionRejected, AmbiguousElement, DriverUnavailable,
                     ElementNotFound, Occluded, Rect, WindowInfo, windows_intersect)
from . import fake_screens


class FakeDriver:
    def __init__(self, clock, **pitfalls):
        self.clock = clock
        self.pitfalls = dict.fromkeys(("session_expired", "duplicate_publish",
                                     "far_dialog", "frame_offset", "basename_readback",
                                     "dynamic_ids", "delayed_changes", "thumbnails_hidden",
                                     "clip_row", "same_app_overlap_swallows_clicks"), True)
        if set(pitfalls) - self.pitfalls.keys():
            raise ValueError("假驱动开关无效")
        self.pitfalls.update(pitfalls)
        self.transition_delay = 0.5
        self.calls = []
        self._expired = self.pitfalls["session_expired"]
        self._windows = {}
        self._screens = {}
        self._overrides = {}
        self._next_id = 0
        self._pending = []
        self._failures = []
        self._occluded = set()
        self._no_effect = []
        self._text_readbacks = []
        self._readback_count = None
        self._publish_delay = None
        self._row_count = 1
        self.editor_open = False
        self.text = ""
        self.file_text = ""
        self.image_count = 0
        self.visibility = "公开"
        self.tag = None
        self.search = ""
        self.tab = "标签"
        self.picker_mode = "不给谁看"
        self._choice = "公开"
        self._selected_tag = None
        self._picker_saved_tag = None
        self.published_count = 0
        self.scroll_offset = 0
        self.open_screen("main")

    def open_screen(self, screen):
        """直接构造测试前置条件；editor 是朋友圈窗口内的页面。"""
        if screen == "editor":
            self.editor_open = True
            self.image_count = max(1, self.image_count)
            screen = "moments"
        title, bounds = fake_screens.WINDOWS[screen]
        if screen == "picker":
            title = "微信" + self.picker_mode
        if screen == "file_dialog" and not self.pitfalls["far_dialog"]:
            main = next((w for k, w in self._windows.items()
                         if self._screens[k] == "main"), None)
            if main:
                bounds = replace(bounds, x=main.bounds.x, y=main.bounds.y)
        self._next_id += 1
        window_id = str(self._next_id) if self.pitfalls["dynamic_ids"] else screen
        window = WindowInfo(4242, window_id, title, "wechat", bounds, True, self._next_id)
        self._windows[window_id] = window
        self._screens[window_id] = screen
        return window

    def remove_window(self, window):
        self._windows.pop(window.window_id, None)
        self._screens.pop(window.window_id, None)
        self._overrides.pop(window.window_id, None)
        self._occluded.discard(window.window_id)

    def set_elements(self, window, elements):
        """覆盖某窗口的树，用于缺控件、同名和几何守卫测试。"""
        self._overrides[window.window_id] = list(elements)

    def fail(self, selector=None, times=1, error=Occluded, *, operation="click", nth=1):
        if times < 0 or nth < 1:
            raise ValueError("故障次数无效")
        self._failures.append(dict(selector=selector, remaining=times, error=error,
                                   operation=operation, skip=nth - 1))

    def occlude(self, window):
        self._occluded.add(window.window_id)

    def set_dialog_readback_count(self, n):
        if n is not None and n < 0:
            raise ValueError("文件计数无效")
        self._readback_count = n

    def editor_stays_open_after_publish(self, seconds):
        if seconds < 0:
            raise ValueError("等待时间无效")
        self._publish_delay = seconds

    def picker_rows(self, n):
        if n < 0:
            raise ValueError("列表行数无效")
        self._row_count = n

    def click_has_no_effect(self, selector):
        self._no_effect.append(selector)

    def set_text_readback(self, selector, value):
        self._text_readbacks.append((selector, value))

    def _sync(self):
        while self._pending and self._pending[0][0] <= self.clock.now():
            _, effect = self._pending.pop(0)
            effect()

    def _later(self, effect, seconds=None):
        delay = (self.transition_delay if self.pitfalls["delayed_changes"] else 0)
        self._pending.append((self.clock.now() + (delay if seconds is None else seconds), effect))
        self._pending.sort(key=lambda item: item[0])
        self._sync()

    def _before(self, operation, window=None, selector=None, *, input_action=False):
        self._sync()
        self.calls.append((operation, window.window_id if window else None, selector))
        if self._expired:
            self._expired = False
            raise DriverUnavailable()
        if window and window.window_id not in self._windows:
            raise DriverUnavailable(window=window)
        if input_action and window.window_id in self._occluded:
            raise Occluded(window=window, selector=selector)
        for fault in self._failures:
            if fault["operation"] != operation or not fault["remaining"]:
                continue
            target = fault["selector"]
            if target is not None and target != selector:
                # 故障选择器可比流程实际使用的选择器更宽（如只写名称）。
                if (window is None or selector is None
                        or not any(self._matches(e, target) for e in self._all(window, selector))):
                    continue
            if fault["skip"]:
                fault["skip"] -= 1
                continue
            fault["remaining"] -= 1
            error = fault["error"]
            if error is Occluded and window:
                self._occluded.add(window.window_id)
            raise error(window=window, selector=selector)

    @staticmethod
    def _matches(element, selector):
        if selector.role is not None and element.role != selector.role:
            return False
        if selector.name is not None:
            if selector.name_match == "prefix":
                if not element.name.startswith(selector.name):
                    return False
            elif element.name != selector.name:
                return False
        if selector.description is not None and element.description != selector.description:
            return False
        if selector.depth is not None:
            lo, hi = ((selector.depth, selector.depth) if isinstance(selector.depth, int)
                      else selector.depth)
            if not lo <= element.depth <= hi:
                return False
        return True

    def _elements(self, window):
        key = window.window_id
        if key in self._overrides:
            return list(self._overrides[key])
        return fake_screens.elements(
            self._screens[key], self._windows[key].bounds, editor=self.editor_open,
            text=self.text, file_text=self.file_text, visibility=self.visibility,
            tag=self.tag, search=self.search, rows=self._row_count, tab=self.tab,
            picker_mode=self.picker_mode, image_count=self.image_count,
            duplicate_publish=self.pitfalls["duplicate_publish"],
            thumbnails_hidden=self.pitfalls["thumbnails_hidden"],
            scroll_offset=self.scroll_offset, clip_row=self.pitfalls["clip_row"])

    def _all(self, window, selector):
        return [e for e in self._elements(window) if self._matches(e, selector)]

    def _unique(self, window, selector, required=True):
        matches = self._all(window, selector)
        if len(matches) > 1:
            raise AmbiguousElement(window=window, selector=selector, matches=len(matches))
        if not matches:
            if required:
                raise ElementNotFound(window=window, selector=selector, matches=0)
            return None
        return matches[0]

    def _covered(self, window, element):
        area = element.frame or self._windows[window.window_id].bounds
        return any(other.pid == window.pid and other.window_id != window.window_id
                   and other.z_index > self._windows[window.window_id].z_index
                   and windows_intersect(other.bounds, area)
                   for other in self._windows.values())

    def list_windows(self):
        self._before("list_windows")
        return list(self._windows.values())

    def find_all(self, window, selector):
        self._before("find_all", window, selector)
        return self._all(window, selector)

    def find(self, window, selector):
        self._before("find", window, selector)
        return self._unique(window, selector, required=False)

    def click(self, window, selector):
        self._before("click", window, selector, input_action=True)
        element = self._unique(window, selector)
        if not element.enabled:
            raise ActionRejected(window=window, selector=selector)
        if any(self._matches(element, s) for s in self._no_effect):
            return None
        if self.pitfalls["same_app_overlap_swallows_clicks"] and self._covered(window, element):
            return None  # 实测（surface）：同一应用的更靠前窗口盖住控件，驱动不报遮挡，点击悄悄无效
        screen = self._screens[window.window_id]
        name = element.name
        if screen == "main" and name == "朋友圈":
            self._later(lambda: self.open_screen("moments"))
        elif screen == "moments":
            if name == "发表" and element.depth == 5:
                self.file_text = ""
                self._later(lambda: self.open_screen("file_dialog"))
            elif name == "发表" and element.depth == 8:
                self.published_count += 1
                self._later(self._discard, self._publish_delay)
            elif name == "取消":
                self._later(lambda: self.open_screen("confirm"))
            elif element.depth == 10:
                bar = next((e for e in self._elements(window)
                            if e.name == "发表" and e.depth == 8), None)
                if bar and element.frame.y + element.frame.h > bar.frame.y:
                    return None  # 行被挤到操作条下方：点了没有任何反应（实测）
                self._choice = self.visibility
                self._selected_tag = self.tag
                self._later(lambda: self.open_screen("visibility"))
        elif screen == "file_dialog":
            if name == "打开" and self.file_text:
                def enter_editor():
                    self.remove_window(window)
                    self.editor_open = True
                    self.scroll_offset = 0
                self._later(enter_editor)
            elif name == "取消":
                self._later(lambda: self.remove_window(window))
        elif screen == "confirm":
            if name == "不保留":
                def discard():
                    self.remove_window(window)
                    self._discard()
                self._later(discard)
            elif name == "保留":
                self._later(lambda: self.remove_window(window))
        elif screen == "visibility":
            if name in ("公开", "私密"):
                self._choice = name
                self._selected_tag = None
            elif name in ("谁可以看", "不给谁看") or (name == "" and element.depth == 4):
                self.picker_mode = (name if name else
                                    "谁可以看" if element.frame.y - window.bounds.y == 243 else "不给谁看")
                self._choice = self.picker_mode
                self.search = ""
                self.tab = "标签"
                self._picker_saved_tag = self._selected_tag
                self._later(lambda: self.open_screen("picker"))
            elif name == "确定":
                def apply():
                    self.visibility = self._choice
                    self.tag = self._selected_tag
                    self.remove_window(window)
                self._later(apply)
            elif name == "取消":
                self._later(lambda: self.remove_window(window))
        elif screen == "picker":
            if element.role == "check box":
                tag = self.search or fake_screens.DEFAULT_TAG
                self._selected_tag = None if self._selected_tag == tag else tag
            elif name == "完成":
                self._later(lambda: self.remove_window(window))
            elif name == "取消":
                self._selected_tag = self._picker_saved_tag
                self._later(lambda: self.remove_window(window))
            elif name in ("标签", "朋友"):
                self.tab = name
        return None

    def _discard(self):
        self.editor_open = False
        self.text = ""
        self.tag = None
        self.visibility = "公开"
        self.image_count = 0

    def set_text(self, window, selector, text):
        self._before("set_text", window, selector, input_action=True)
        element = self._unique(window, selector)
        if not element.enabled or element.role not in ("text", "text field", "entry"):
            raise ActionRejected(window=window, selector=selector)
        value = text
        screen = self._screens[window.window_id]
        if screen == "file_dialog":
            quoted = re.findall(r'"([^\"]*)"', text)
            names = quoted if quoted else ([text] if text else [])
            self.image_count = len(names)
            if self.pitfalls["basename_readback"]:
                names = [name.rsplit("/", 1)[-1] for name in names]
            if self._readback_count is not None:
                names = names[:self._readback_count]
            value = " ".join(f'"{name}"' for name in names) if quoted else (names[0] if names else "")
        for target, readback in self._text_readbacks:
            if self._matches(element, target):
                value = readback
        if screen == "file_dialog":
            self.file_text = value
        elif screen == "picker":
            self.search = value
        elif screen == "moments":
            self.text = value
        if window.window_id in self._overrides:
            self._overrides[window.window_id] = [replace(e, value=value) if e == element else e
                                                for e in self._overrides[window.window_id]]
        return value

    def set_window_frame(self, window, x, y, w, h):
        self._before("set_window_frame", window)
        bounds = Rect(x, y + (38 if self.pitfalls["frame_offset"] else 0), w, h)
        previous = self._windows[window.window_id]
        self._windows[window.window_id] = replace(previous, bounds=bounds)
        if window.window_id in self._overrides:
            dx, dy = bounds.x - previous.bounds.x, bounds.y - previous.bounds.y
            self._overrides[window.window_id] = [
                replace(e, frame=replace(e.frame, x=e.frame.x + dx, y=e.frame.y + dy))
                if e.frame else e for e in self._overrides[window.window_id]]
        return bounds

    def scroll(self, window, selector, direction="down", amount=3):
        self._before("scroll", window, selector, input_action=True)
        self._unique(window, selector)
        if direction not in ("down", "up") or amount < 1:
            raise ActionRejected(window=window, selector=selector)
        step = fake_screens.SCROLL_STEP * amount * (1 if direction == "down" else -1)
        self.scroll_offset = max(0, self.scroll_offset + step)
        return None

    def raise_window(self, window):
        self._before("raise_window", window)
        self._occluded.discard(window.window_id)
        self._next_id += 1
        self._windows[window.window_id] = replace(self._windows[window.window_id], z_index=self._next_id)
        return None

    def press_key(self, window, key):
        self._before("press_key", window, input_action=True)
        if key in ("Escape", "Esc"):
            screen = self._screens[window.window_id]
            if screen == "moments" and self.editor_open:
                self._later(lambda: self.open_screen("confirm"))
            elif screen != "main" and screen != "moments":
                if screen == "picker":
                    self._selected_tag = self._picker_saved_tag
                self._later(lambda: self.remove_window(window))
        return None
