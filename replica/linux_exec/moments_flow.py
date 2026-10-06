"""一次朋友圈尝试；重试、清理与入口输出由调用方负责。"""

from contextlib import contextmanager
from dataclasses import replace
from importlib import import_module
import re

from .driver import Occluded, Selector, wait_until, windows_intersect
from .report import (FailedBeforePublish, PlacementFailed, StartStateError,
                     Step, UncertainAfterPublish)


TEXT = Selector(role="text", depth=13)
VISIBILITY = Selector(role="push button", depth=10)
PUBLISH = Selector(role="push button", name="发表", depth=8)
CANCEL = Selector(role="push button", name="取消", depth=8)
TOOLBAR = Selector(role="push button", name="发表", depth=5)
EDITOR = (TEXT, VISIBILITY, PUBLISH, CANCEL)


@contextmanager
def _step(journal, step):
    journal.step_start(step)
    try:
        yield
    except Exception as error:
        journal.step_end(step, False, type(error))
        raise
    else:
        journal.step_end(step, True)


def _input(driver, window, action, *args):
    # 仅发表前允许一次提窗；发表意图落盘后不再使用此函数。
    try:
        return action(window, *args)
    except Occluded:
        driver.raise_window(window)
        return action(window, *args)


def _windows(driver, pid, title):
    return [w for w in driver.list_windows()
            if w.pid == pid and w.app_name == "wechat" and w.title == title
            and w.is_on_screen]


def _window(driver, pid, title):
    matches = _windows(driver, pid, title)
    if len(matches) > 1:
        raise FailedBeforePublish(matches=len(matches))
    return matches[0] if matches else None


def _place(driver, journal, main, window):
    with _step(journal, Step.PLACE_WINDOW):
        if not windows_intersect(main.bounds, window.bounds):
            bounds = driver.set_window_frame(window, main.bounds.x, main.bounds.y,
                                             window.bounds.w, window.bounds.h)
            if not windows_intersect(main.bounds, bounds):
                raise PlacementFailed(window=window)
            window = replace(window, bounds=bounds)
        return window


# 朋友圈窗口默认可能只有 440×560（重启后的微信）：9 张图的缩略图会把「谁可以看」一行挤到窗口外，
# cua-driver 点不到（element_bounds_unavailable）。打开后先把它拉高。
MIN_MOMENTS_HEIGHT = 760
MIN_USABLE_HEIGHT = 700


def _ensure_height(driver, journal, window):
    if window.bounds.h >= MIN_MOMENTS_HEIGHT:
        return window
    with _step(journal, Step.PLACE_WINDOW):
        bounds = driver.set_window_frame(window, window.bounds.x, window.bounds.y,
                                         window.bounds.w, MIN_MOMENTS_HEIGHT)
        if bounds.h < MIN_USABLE_HEIGHT:
            raise PlacementFailed(window=window)
        return replace(window, bounds=bounds)


def _ensure_in_front(driver, window):
    """更靠前的同进程窗口（常是主窗口）压在朋友圈窗口上时先提窗一次。

    cua-driver 不检测同一应用内部的遮挡：被压住的顶栏相机按钮点了没有任何反应，也不报
    target_occluded，流程只会在选图时等到超时（surface 实测）。窗口信息自带层序，越大越靠前，
    所以不等驱动报错，相交且有更靠前的窗口就先提。
    """
    windows = driver.list_windows()
    current = next((w for w in windows if w.window_id == window.window_id), None)
    if current is None:
        return window
    covered = any(w.pid == current.pid and w.window_id != current.window_id and w.is_on_screen
                  and (w.z_index or 0) > (current.z_index or 0)
                  and windows_intersect(w.bounds, current.bounds)
                  for w in windows)
    if not covered:
        return window
    driver.raise_window(current)
    return next((w for w in driver.list_windows() if w.window_id == window.window_id), window)


def _editor(driver, window):
    # 标签选择后名称改变，因此可见范围行只按角色和深度找。
    return all(driver.find_all(window, selector) for selector in EDITOR)


def _visibility_matches(driver, window, mode, target):
    rows = driver.find_all(window, VISIBILITY)
    if len(rows) != 1:
        return False
    row = rows[0]
    if mode in ("public", "private"):
        return row.description == {"public": "公开", "private": "私密"}[mode]
    return (mode == "exclude" and target is not None
            and row.name.strip() == "不给谁看 - 标签: " + target)


def _guard(driver, window):
    groups = [driver.find_all(window, selector) for selector in EDITOR]
    if any(len(group) != 1 for group in groups):
        raise FailedBeforePublish(selector=PUBLISH)
    publish, cancel = groups[2][0], groups[3][0]
    a, b, bounds = publish.frame, cancel.frame, window.bounds

    def lower_half(frame):
        return (frame is not None and frame.w > 0 and frame.h > 0
                and bounds.x <= frame.x and frame.x + frame.w <= bounds.x + bounds.w
                and bounds.y + bounds.h / 2 <= frame.y
                and frame.y + frame.h <= bounds.y + bounds.h)

    if (not publish.enabled or not cancel.enabled
            or not lower_half(a) or not lower_half(b)
            or a.y != b.y
            or not (a.x + a.w <= b.x or b.x + b.w <= a.x)):
        raise FailedBeforePublish(selector=PUBLISH)


def _confirmed(driver, pid, window_id):
    windows = _windows(driver, pid, "朋友圈")
    if len(windows) != 1 or windows[0].window_id != window_id:
        return False
    window = windows[0]
    # 不把半残的编辑页或空树误当成功；动态列表的顶栏入口必须回来。
    if any(driver.find_all(window, selector) for selector in EDITOR):
        return False
    return len(driver.find_all(window, TOOLBAR)) == 1


def run_attempt(driver, clock, journal, args, started_at) -> dict:
    with _step(journal, Step.FIND_MAIN_WINDOW):
        windows = driver.list_windows()
        mains = [w for w in windows if w.app_name == "wechat" and w.title == "微信"
                 and w.is_on_screen and w.pid > 0]
        if len(mains) != 1:
            raise StartStateError(matches=len(mains))
        main = mains[0]

    with _step(journal, Step.CHECK_RESIDUAL_WINDOWS):
        windows = driver.list_windows()
        own = [w for w in windows if w.pid == main.pid]
        moments = [w for w in own if w.app_name == "wechat" and w.title == "朋友圈"
                   and w.is_on_screen]
        allowed = {main.window_id, *(w.window_id for w in moments)}
        if len(moments) > 1 or any(w.window_id not in allowed for w in own):
            raise StartStateError()

    with _step(journal, Step.OPEN_MOMENTS):
        if moments:
            window = moments[0]
        else:
            _input(driver, main, driver.click,
                   Selector(role="push button", name="朋友圈", depth=5))
            window = wait_until(lambda: _window(driver, main.pid, "朋友圈"), 8, clock)
            window = _place(driver, journal, main, window)
        window = _ensure_height(driver, journal, window)
        window = _ensure_in_front(driver, window)

    with _step(journal, Step.CHECK_EDITOR):
        if _editor(driver, window):
            raise StartStateError()
        # 朋友圈窗口自己范围内读不到顶栏入口（空树或不在动态列表）：不硬点，报起始状态错误。
        if len(driver.find_all(window, TOOLBAR)) != 1:
            raise StartStateError()

    with _step(journal, Step.SELECT_IMAGES):
        _input(driver, window, driver.click, TOOLBAR)
        dialog = wait_until(lambda: _window(driver, main.pid, "选择文件"), 8, clock)
        dialog = _place(driver, journal, main, dialog)
        # 与 Windows 版一致：单张写完整路径（不加引号），多张写带引号、空格分隔的绝对路径。
        # 实测读回只剩文件名，多张时是带引号的文件名串；不比较目录部分。
        if len(args.media) == 1:
            paths = str(args.media[0])
        else:
            paths = " ".join(f'"{path}"' for path in args.media)
        readback = _input(driver, dialog, driver.set_text,
                          Selector(role="text", name="文件名称：", depth=1), paths)
        count = len(re.findall(r'"[^"\r\n]+"', readback))
        # 单张：读回可能只剩文件名，也可能是完整路径（取决于对话框当前目录），按文件名比较。
        if count == 0 and len(args.media) == 1 and \
                readback.strip().replace("\\", "/").rsplit("/", 1)[-1] == args.media[0].name:
            count = 1
        image_count_matches = count == len(args.media)
        if not image_count_matches:
            raise FailedBeforePublish()
        _input(driver, dialog, driver.click,
               Selector(role="push button", name="打开", depth=2))

        def editor_ready():
            return (not _windows(driver, main.pid, "选择文件") and _editor(driver, window))

        wait_until(editor_ready, 12, clock)

    # 先设可见范围，再写正文：长正文会把「谁可以看」那一行撑到窗口和屏幕之外，
    # 到那时 cua-driver 点不到它（element_bounds_unavailable）；读它不受影响。
    target = args.targets[0][1] if args.targets else None
    with _step(journal, Step.SET_VISIBILITY):
        visibility = import_module(".visibility", __package__)
        visibility.set_visibility(driver, clock, journal, window, args.visibility, target)

    with _step(journal, Step.WRITE_TEXT):
        readback = _input(driver, window, driver.set_text, TEXT, args.text)
        text_matches = readback == args.text
        if not text_matches:
            raise FailedBeforePublish(selector=TEXT)

    with _step(journal, Step.VERIFY):
        texts = driver.find_all(window, TEXT)
        text_matches = len(texts) == 1 and texts[0].value == args.text
        visibility_matches = _visibility_matches(driver, window, args.visibility, target)
        if not (text_matches and image_count_matches and visibility_matches
                and _editor(driver, window)):
            raise FailedBeforePublish()
        result = dict(published=False, text_matches=text_matches,
                      image_count_matches=image_count_matches,
                      visibility_matches=visibility_matches)

    if not args.publish:
        return result

    with _step(journal, Step.PUBLISH):
        _guard(driver, window)
        journal.about_to_click()
        try:
            driver.click(window, PUBLISH)
            journal.click_returned()
        except Exception:
            # 动作是否落地无法保证，绝不再提窗、重试或清理。
            raise UncertainAfterPublish() from None
        clicked_at = clock.now()

    with _step(journal, Step.CONFIRM_PUBLISH):
        deadline = min(clicked_at + 45, started_at + 170)
        try:
            if clock.now() >= deadline:
                raise UncertainAfterPublish()
            wait_until(lambda: _confirmed(driver, main.pid, window.window_id),
                       deadline - clock.now(), clock)
        except Exception:
            raise UncertainAfterPublish() from None
        result["published"] = True
    return result
