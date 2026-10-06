"""设可见范围；只信编辑页读回，不把选人文字写进日志。"""

from contextlib import contextmanager

from .driver import (AmbiguousElement, ElementNotFound, Occluded, Selector,
                     find_windows, wait_until)
from .report import (FailedBeforePublish, PlacementFailed, Step, TagAmbiguous,
                     TagNotFound, UsageError)


_ROW = Selector(role="push button", depth=10)
_SEARCH = Selector(role="text", name="搜索", depth=4)
_TIMEOUT = 10


def _input(driver, window, action, *args):
    """被遮挡时（驱动保证没发出任何输入）提到前台一次再后台重试同一动作；仅用于发表前。"""
    try:
        return action(window, *args)
    except Occluded:
        driver.raise_window(window)
        return action(window, *args)


@contextmanager
def _step(journal):
    journal.step_start(Step.SET_VISIBILITY)
    try:
        yield
    except Exception as error:
        journal.step_end(Step.SET_VISIBILITY, False, type(error).__name__)
        raise
    else:
        journal.step_end(Step.SET_VISIBILITY, True)


def _windows(driver, moments_window, title, size):
    return [w for w in find_windows(driver, title, moments_window.app_name, size)
            if w.pid == moments_window.pid and w.is_on_screen]


def _window(driver, moments_window, title, size):
    windows = _windows(driver, moments_window, title, size)
    if len(windows) > 1:
        raise AmbiguousElement(matches=len(windows))
    return windows[0] if windows else None


def _read_row(driver, window):
    row = driver.find(window, _ROW)
    if row is None:
        raise ElementNotFound(selector=_ROW, window=window, matches=0)
    return row


def pick_tag_row(driver, picker, target):
    """返回点击该标签行用的选择器；0 行抛 TagNotFound，无法收窄到恰好一行抛 TagAmbiguous。

    真实行名形如「 标签名 N人、成员…」，所以先按「空格加标签名」前缀找；
    多于一行（另有名字以它开头的标签）时，再收窄到「空格加标签名加空格」。
    """
    selection = Selector(role="check box", name=" " + target, name_match="prefix")
    rows = driver.find_all(picker, selection)
    if not rows:
        # 内部选择器供诊断；报告序列化会丢弃动态名称。
        raise TagNotFound(selector=selection, matches=0)
    if len(rows) == 1:
        return selection
    strict = Selector(role="check box", name=" " + target + " ", name_match="prefix")
    if len(driver.find_all(picker, strict)) != 1:
        raise TagAmbiguous(matches=len(rows))
    return strict


_PUBLISH = Selector(role="push button", name="发表", depth=8)
_GRID = Selector(role="list", depth=11)


def _reveal_row(driver, moments_window):
    """9 张图时编辑页卡片放不下，「谁可以看」一行被挤到操作条下方：点它没有任何反应。
    先在卡片里（缩略图网格中心）向下滚动，直到它回到「发表」操作条上方。"""
    for _ in range(10):
        row = driver.find(moments_window, _ROW)
        bar = driver.find(moments_window, _PUBLISH)
        if (row is None or bar is None or row.frame is None or bar.frame is None
                or row.frame.y + row.frame.h <= bar.frame.y):
            return
        driver.scroll(moments_window, _GRID, "down", 3)
    raise PlacementFailed(selector=_ROW)


def set_visibility(driver, clock, journal, moments_window, mode, target):
    """公开/私密先读再改，排除标签最后精确核对；不点击最终发表。"""
    with _step(journal):
        if (mode not in ("public", "private", "exclude")
                or (mode == "exclude" and (not isinstance(target, str) or not target.strip()))
                or (mode != "exclude" and target is not None)):
            raise UsageError()
        row = _read_row(driver, moments_window)
        desired = {"public": "公开", "private": "私密"}.get(mode)
        if desired is not None and row.description == desired:
            return

    with _step(journal):
        _reveal_row(driver, moments_window)
        _input(driver, moments_window, driver.click, _ROW)
        dialog = wait_until(
            lambda: _window(driver, moments_window, "wechat", (410, 485)),
            _TIMEOUT, clock)

    with _step(journal):
        _input(driver, dialog, driver.click,
               Selector(role="radio button", name=desired or "不给谁看"))
        if mode == "exclude":
            picker = wait_until(
                lambda: _window(driver, moments_window, "微信不给谁看", (770, 610)),
                _TIMEOUT, clock)

    if mode == "exclude":
        with _step(journal):
            if _input(driver, picker, driver.set_text, _SEARCH, target) != target:
                raise FailedBeforePublish(selector=_SEARCH)
        with _step(journal):
            _input(driver, picker, driver.click, pick_tag_row(driver, picker, target))
        with _step(journal):
            _input(driver, picker, driver.click,
               Selector(role="push button", name="完成", depth=3))
            wait_until(lambda: not _windows(driver, moments_window, "微信不给谁看", (770, 610)),
                       _TIMEOUT, clock)

    with _step(journal):
        # 重新按标题与大小取弹窗，不依赖先前 id。
        dialog = wait_until(
            lambda: _window(driver, moments_window, "wechat", (410, 485)),
            _TIMEOUT, clock)
        _input(driver, dialog, driver.click,
               Selector(role="push button", name="确定", depth=2))
        wait_until(lambda: not _windows(driver, moments_window, "wechat", (410, 485)),
                   _TIMEOUT, clock)

    with _step(journal):
        row = _read_row(driver, moments_window)
        matches = (row.name.strip() == "不给谁看 - 标签: " + target
                   if mode == "exclude" else row.description == desired)
        if not matches:
            raise FailedBeforePublish(selector=_ROW)
