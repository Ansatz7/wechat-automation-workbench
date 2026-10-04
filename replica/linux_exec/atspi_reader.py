"""AT-SPI 补盲区：按屏幕几何找微信窗口，只读控件及写入文字，不点击。

公开 API：AtspiReader(atspi_module=None)、read(window_bounds)、
set_text(window_bounds, selector, text)、list_rows(window_bounds, list_selector)。
窗口顶层的深度为 0；每次调用重新取树，不保存无障碍对象句柄。
"""

from .driver import (ActionRejected, AmbiguousElement, DriverError,
                     DriverUnavailable, Element, ElementNotFound, Rect, Selector)

try:
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi
except (ImportError, ValueError):
    Atspi = None


class AtspiReader:
    def __init__(self, atspi_module=None):
        self._atspi = Atspi if atspi_module is None else atspi_module

    def _require_available(self):
        if self._atspi is None:
            raise DriverUnavailable()

    @staticmethod
    def _children(node):
        return [node.get_child_at_index(i)
                for i in range(node.get_child_count())]

    @staticmethod
    def _iface(node, kind):
        # 不支持接口的控件仍然可以读名字、角色和子树。
        try:
            return getattr(node, "get_" + kind + "_iface")()
        except NotImplementedError:
            return None

    def _frame(self, node):
        component = self._iface(node, "component")
        if component is None:
            return None
        bounds = component.get_extents(self._atspi.CoordType.SCREEN)
        return Rect(bounds.x, bounds.y, bounds.width, bounds.height)

    def _window(self, window_bounds):
        desktop = self._atspi.get_desktop(0)
        matches = []
        for app in self._children(desktop):
            if app is None or (app.get_name() or "").casefold() != "wechat":
                continue
            for top in self._children(app):
                if top is not None and self._frame(top) == window_bounds:
                    matches.append(top)
        if not matches:
            raise ElementNotFound()
        if len(matches) != 1:
            raise AmbiguousElement(matches=len(matches))
        return matches[0]

    def _value(self, node):
        # 真实绑定里 Accessible.get_text() 是取接口、不带参数；读文字要用 Atspi.Text 的函数形式。
        if self._iface(node, "text") is None:
            return None
        return self._atspi.Text.get_text(node, 0, -1)

    def _snapshot(self, node, depth):
        role = node.get_role_name()
        return Element(
            role="push button" if role == "button" else role,
            name=node.get_name() or "",
            description=node.get_description() or "",
            depth=depth,
            frame=self._frame(node),
            enabled=node.get_state_set().contains(self._atspi.StateType.ENABLED),
            value=self._value(node),
        )

    def _tree(self, window_bounds):
        # 保留对象只供本次写入；对外只返回契约的数据快照。
        pending = [(self._window(window_bounds), 0)]
        result = []
        while pending:
            node, depth = pending.pop()
            result.append((node, self._snapshot(node, depth)))
            pending.extend((child, depth + 1)
                           for child in reversed(self._children(node))
                           if child is not None)
        return result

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
        if (selector.description is not None
                and element.description != selector.description):
            return False
        depth = selector.depth
        if isinstance(depth, int):
            return element.depth == depth
        if depth is not None:
            return depth[0] <= element.depth <= depth[1]
        return True

    def _unique_index(self, tree, selector):
        matches = [i for i, (_, element) in enumerate(tree)
                   if self._matches(element, selector)]
        if not matches:
            raise ElementNotFound(selector=selector, matches=0)
        if len(matches) != 1:
            raise AmbiguousElement(selector=selector, matches=len(matches))
        return matches[0]

    def top_level_role(self, window_bounds: Rect) -> str | None:
        """范围与窗口完全相同的那个顶层对象的角色名；找不到或不唯一返回 None。

        cua-driver 只读得到顶层角色是 frame 的窗口，弹窗和选人窗口是 filler，
        驱动据此决定改用 AT-SPI（见 ADR 0003）。gi 不可用时抛 DriverUnavailable。
        """
        self._require_available()
        try:
            return self._window(window_bounds).get_role_name()
        except (ElementNotFound, AmbiguousElement):
            return None
        except DriverError:
            raise
        except Exception:
            raise DriverUnavailable() from None

    def read(self, window_bounds: Rect) -> list[Element]:
        self._require_available()
        try:
            return [element for _, element in self._tree(window_bounds)]
        except DriverError:
            raise
        except Exception:
            # 总线错误可能含控件文字，不传递底层报错。
            raise DriverUnavailable() from None

    def set_text(self, window_bounds: Rect, selector: Selector, text: str) -> str:
        self._require_available()
        try:
            tree = self._tree(window_bounds)
            node, element = tree[self._unique_index(tree, selector)]
            editable = self._iface(node, "editable_text")
            if not element.enabled or editable is None:
                raise ActionRejected(selector=selector)
            if not self._atspi.EditableText.set_text_contents(node, text):
                raise ActionRejected(selector=selector)
            value = self._value(node)
            if value is None:
                raise ActionRejected(selector=selector)
            return value
        except DriverError:
            raise
        except Exception:
            raise DriverUnavailable() from None

    def list_rows(self, window_bounds: Rect,
                  list_selector: Selector) -> list[Element]:
        """返回唯一列表子树中的 check box 行，保留行名原有的前导空格。"""
        self._require_available()
        try:
            tree = self._tree(window_bounds)
            index = self._unique_index(tree, list_selector)
            parent = tree[index][1]
            if parent.role != "list":
                raise ActionRejected(selector=list_selector)
            rows = []
            for _, element in tree[index + 1:]:
                if element.depth <= parent.depth:
                    break
                if element.role == "check box":
                    rows.append(element)
            return rows
        except DriverError:
            raise
        except Exception:
            raise DriverUnavailable() from None
