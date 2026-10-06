"""同步驱动契约：动作按选择器现找，Element 只是没有句柄的数据快照。

公开类型：Rect、WindowInfo、Selector、Element、Driver、Clock、SystemClock、
FakeClock；工具：wait_until、windows_intersect、find_windows。
错误：DriverError、Occluded、ElementNotFound、AmbiguousElement、ActionRejected、
DriverTimeout、DriverUnavailable。错误可带 selector/window/matches，但不输出其文字。
"""

from dataclasses import dataclass
import time
from typing import Callable, Literal, Protocol, TypeVar


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    w: int
    h: int


@dataclass(frozen=True)
class WindowInfo:
    pid: int
    window_id: str
    title: str
    app_name: str
    bounds: Rect
    is_on_screen: bool
    z_index: int


@dataclass(frozen=True)
class Selector:
    role: str | None = None
    name: str | None = None
    name_match: Literal["exact", "prefix"] = "exact"
    depth: int | tuple[int, int] | None = None
    description: str | None = None

    def __post_init__(self):
        if self.name_match not in ("exact", "prefix"):
            raise ValueError("名称匹配方式无效")
        if self.depth is not None:
            if isinstance(self.depth, int):
                valid = self.depth >= 0
            else:
                valid = (isinstance(self.depth, tuple) and len(self.depth) == 2
                         and all(isinstance(n, int) for n in self.depth)
                         and 0 <= self.depth[0] <= self.depth[1])
            if not valid:
                raise ValueError("深度范围无效")


@dataclass(frozen=True)
class Element:
    role: str
    name: str
    description: str
    depth: int
    frame: Rect | None
    enabled: bool
    value: str | None


class DriverError(Exception):
    message = "驱动操作失败"

    def __init__(self, message=None, *, selector=None, window=None, matches=None):
        # 不采用底层消息，里面可能有正文、路径或控件文字。
        super().__init__(self.message)
        self.selector = selector
        self.window = window
        self.matches = matches


class Occluded(DriverError):
    message = "窗口被遮挡，未发出输入"


class ElementNotFound(DriverError):
    message = "未找到控件"


class AmbiguousElement(DriverError):
    message = "控件不唯一"


class ActionRejected(DriverError):
    message = "操作被拒绝"


class DriverTimeout(DriverError):
    message = "驱动等待超时"


class DriverUnavailable(DriverError):
    message = "驱动不可用"


class Driver(Protocol):
    def list_windows(self) -> list[WindowInfo]: ...
    def find_all(self, window: WindowInfo, selector: Selector) -> list[Element]: ...

    def find(self, window: WindowInfo, selector: Selector) -> Element | None:
        """零个返回 None，多个抛 AmbiguousElement。"""
        ...

    def click(self, window: WindowInfo, selector: Selector) -> None:
        """必须恰好一个；零个抛 ElementNotFound，多个抛 AmbiguousElement。

        返回不代表成功；Occluded 保证没有发出输入。
        """
        ...

    def set_text(self, window: WindowInfo, selector: Selector, text: str) -> str:
        """恰好一个才写；返回读回值，不比较，也不声称成功。"""
        ...

    def set_window_frame(self, window: WindowInfo, x: int, y: int,
                         w: int, h: int) -> Rect:
        """返回读回几何，不要求与请求相等。"""
        ...

    def raise_window(self, window: WindowInfo) -> None: ...
    def press_key(self, window: WindowInfo, key: str) -> None: ...

    def scroll(self, window: WindowInfo, selector: Selector,
               direction: str = "down", amount: int = 3) -> None:
        """在恰好一个控件的中心滚动（按行）；不声称成功，由调用方重新读位置确认。"""
        ...


class Clock(Protocol):
    def now(self) -> float: ...
    def sleep(self, seconds: float) -> None: ...


class SystemClock:
    def now(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


class FakeClock:
    def __init__(self, start: float = 0.0):
        self._now = float(start)

    def now(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("时间不能倒退")
        self._now += seconds

    def sleep(self, seconds: float) -> None:
        self.advance(seconds)


T = TypeVar("T")


def wait_until(condition: Callable[[], T], timeout: float, clock: Clock,
               interval: float = 0.25) -> T:
    if timeout < 0 or interval <= 0:
        raise ValueError("等待预算无效")
    deadline = clock.now() + timeout
    while True:
        value = condition()
        if value:
            return value
        remaining = deadline - clock.now()
        if remaining <= 0:
            raise DriverTimeout()
        clock.sleep(min(interval, remaining))


def windows_intersect(a: Rect, b: Rect) -> bool:
    # 边缘接触不算相交，零面积窗口也不算。
    return (a.w > 0 and a.h > 0 and b.w > 0 and b.h > 0
            and a.x < b.x + b.w and b.x < a.x + a.w
            and a.y < b.y + b.h and b.y < a.y + a.h)


# 同一个弹窗在不同机器上大小可以差 1 像素（实测确认窗 330×199 与 330×198），不能按精确值认。
SIZE_TOLERANCE = 2


def size_matches(window: WindowInfo, size: tuple[int, int]) -> bool:
    return (abs(window.bounds.w - size[0]) <= SIZE_TOLERANCE
            and abs(window.bounds.h - size[1]) <= SIZE_TOLERANCE)


def find_windows(driver: Driver, title: str | None = None,
                 app_name: str | None = None,
                 size: tuple[int, int] | None = None) -> list[WindowInfo]:
    """按精确标题、应用名、大小（容差 SIZE_TOLERANCE）筛选；屏幕可见性和进程由流程决定。"""
    return [w for w in driver.list_windows()
            if (title is None or w.title == title)
            and (app_name is None or w.app_name == app_name)
            and (size is None or size_matches(w, size))]
