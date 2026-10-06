"""点发表前清理重试；发表意图一旦落盘，就不再触碰微信。"""

from contextvars import ContextVar
from dataclasses import dataclass
import json

from .driver import DriverError, DriverTimeout, Occluded, Selector, size_matches
from .report import (ExitCode, FailedBeforePublish, StartStateError, Step,
                     UncertainAfterPublish, UsageError, classify)


@dataclass
class RetryResult:
    result: dict | None
    attempts: list[dict]
    error: BaseException | None
    budget_exhausted: bool
    exit_code: ExitCode


# 零参数清理回调仍能沿用其注入时钟；截止只在本次同步调用内有效。
_cleanup_deadline = ContextVar("cleanup_deadline", default=float("inf"))


def _last_step(journal, error=None):
    try:
        return Step(error.step)
    except (AttributeError, TypeError, ValueError):
        pass
    # 失败的步骤优先：嵌套步骤（如选图里的放置窗口）正常结束后，最后一个 step_start
    # 不是出错的那一步。
    started = failed = None
    try:
        with journal.path.open(encoding="utf-8") as source:
            for line in source:
                try:
                    record = json.loads(line)
                    if record.get("event") == "attempt_start":
                        started = failed = None
                    elif record.get("event") == "step_start":
                        started = Step(record.get("step"))
                    elif record.get("event") == "step_end" and record.get("ok") is False:
                        failed = Step(record.get("step"))
                except (ValueError, TypeError, AttributeError):
                    continue
    except (OSError, AttributeError):
        pass
    return failed or started


def run_with_retries(driver, clock, journal, run_attempt, cleanup,
                     started_at, budget=150) -> RetryResult:
    attempts = []
    error = None
    exhausted = False
    deadline = started_at + budget
    cleanup_deadline = started_at + 170
    for n in range(1, 4):
        if journal.publish_clicked:
            return RetryResult(None, attempts, UncertainAfterPublish(), False,
                               ExitCode.UNCERTAIN_AFTER_PUBLISH)
        if deadline - clock.now() < 50:
            exhausted = True
            if attempts:
                attempts[-1]["cleanup"] = "预算耗尽"
            else:
                attempts.append(dict(step=None, error_kind="DriverTimeout",
                                     cleanup="预算耗尽"))
            break
        journal.attempt_start(n)
        try:
            result = run_attempt()
        except Exception as caught:
            error = caught
        else:
            attempts.append(dict(step=_last_step(journal), error_kind=None,
                                 cleanup="not_needed"))
            journal.cleanup("not_needed")
            return RetryResult(result, attempts, None, False, ExitCode.OK)

        item = dict(step=_last_step(journal, error),
                    error_kind=type(error).__name__, cleanup="skipped")
        attempts.append(item)
        code = classify(journal, error)
        if isinstance(error, UncertainAfterPublish):
            code = ExitCode.UNCERTAIN_AFTER_PUBLISH
        if code == ExitCode.UNCERTAIN_AFTER_PUBLISH:
            journal.cleanup("skipped")
            return RetryResult(None, attempts, error, False, code)
        if isinstance(error, (UsageError, StartStateError)):
            journal.cleanup("not_needed")
            item["cleanup"] = "not_needed"
            return RetryResult(None, attempts, error, False, error.exit_code)

        token = _cleanup_deadline.set(cleanup_deadline)
        try:
            cleaned = cleanup() if clock.now() < cleanup_deadline else "failed"
            if clock.now() >= cleanup_deadline or cleaned != "ok":
                cleaned = "failed"
        except Exception:
            cleaned = "failed"
        finally:
            _cleanup_deadline.reset(token)
        item["cleanup"] = cleaned
        journal.cleanup(cleaned)
        if cleaned == "failed" or getattr(error, "deterministic", False):
            break
        # 未预料的异常按 report 分类，但不从未知状态盲目重试。
        if not isinstance(error, (FailedBeforePublish, DriverError)) or n == 3:
            break
        if deadline - clock.now() < 53:
            exhausted = True
            item["cleanup"] = "预算耗尽"
            break
        clock.sleep(3)
    return RetryResult(None, attempts, error or DriverTimeout(), exhausted,
                       ExitCode.FAILED_BEFORE_PUBLISH)


def cleanup_own_windows(driver, clock) -> str:
    """仅供已通过起始状态检查的尝试使用，不清理其他进程的窗口。"""
    deadline = _cleanup_deadline.get()

    def windows():
        if clock.now() >= deadline:
            raise DriverTimeout()
        return [w for w in driver.list_windows() if w.pid == pid]

    def one(title, size=None):
        matches = [w for w in windows() if w.title == title
                   and (size is None or size_matches(w, size))]
        if len(matches) > 1:
            raise DriverTimeout()
        return matches[0] if matches else None

    def wait(condition, end):
        while not condition():
            remaining = min(end, deadline) - clock.now()
            if remaining <= 0:
                raise DriverTimeout()
            clock.sleep(min(0.25, remaining))

    def action(window, selector=None):
        def perform():
            fresh = next((w for w in windows() if w.window_id == window.window_id), None)
            if fresh is None:
                raise DriverTimeout()
            if selector is None:
                driver.press_key(fresh, "Escape")
            else:
                driver.click(fresh, selector)
        try:
            perform()
        except Occluded:
            fresh = next(w for w in windows() if w.window_id == window.window_id)
            driver.raise_window(fresh)
            perform()

    def close(title, size, selector):
        window = one(title, size)
        if window:
            end = min(clock.now() + 8, deadline)
            action(window, selector)
            wait(lambda: not any(w.window_id == window.window_id for w in windows()), end)

    cancel_editor = Selector(role="push button", name="取消", depth=8)
    discard = Selector(role="push button", name="不保留", depth=4)
    try:
        mains = [w for w in driver.list_windows()
                 if w.title == "微信" and w.app_name == "wechat"]
        if len(mains) != 1 or clock.now() >= deadline:
            return "failed"
        pid = mains[0].pid
        close("微信不给谁看", (770, 610),
              Selector(role="push button", name="取消", depth=3))
        close("微信谁可以看", (770, 610),
              Selector(role="push button", name="取消", depth=3))
        close("wechat", (410, 485), None)
        close("选择文件", None, Selector(role="push button", name="取消", depth=2))
        # 失败可能已经发生在取消之后，先处理已出现的确认窗。
        close("wechat", (330, 199), discard)
        moments = one("朋友圈")
        if moments and driver.find(moments, cancel_editor):
            end = min(clock.now() + 8, deadline)
            action(moments, cancel_editor)
            wait(lambda: one("wechat", (330, 199)), end)
            close("wechat", (330, 199), discard)

        def restored():
            remaining = windows()
            if any(w.title not in ("微信", "朋友圈") for w in remaining):
                return False
            current = one("朋友圈")
            if current is None:
                return True  # 尚未打开朋友圈就失败。
            return (driver.find(current, cancel_editor) is None
                    and driver.find(current, Selector(role="text", depth=13)) is None
                    # 与 moments_flow._confirmed 同一判据：顶栏「发表」回来；不要求动态列表非空。
                    and len(driver.find_all(current, Selector(role="push button",
                                                              name="发表", depth=5))) == 1)
        wait(restored, min(clock.now() + 8, deadline))
        return "ok"
    except Exception:
        return "failed"
