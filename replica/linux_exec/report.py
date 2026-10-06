"""失败产物契约，序列化只取白名单字段，绝不记录业务文字。

ExitCode: OK/UNEXPECTED/BAD_ARGS/BAD_START_STATE/FAILED_BEFORE_PUBLISH/
UNCERTAIN_AFTER_PUBLISH。Step 的英文成员与中文值见枚举定义。
流程错误：FlowError、UsageError、StartStateError、FailedBeforePublish、
PlacementFailed、TagNotFound、TagAmbiguous、UncertainAfterPublish。
Journal(path, clock) 支持 step_start(step)、step_end(step, ok, error_kind=None)、
attempt_start(n)、cleanup(result)、about_to_click()、click_returned()、close()，
可用上下文管理器；publish_clicked 包括本文件过去落盘的发表意图。
Report 的时间字段为 started_at/ended_at（数值时钟或 ISO 时间）；
error 字段：driver_kind/flow_kind/selector（role/name/depth）/matches；
也可直接传异常，由序列化提取选择器。inputs：image_count/visibility/
target_count/text_length。windows 可传 WindowInfo 或 title/width/height 字典。
attempts 每项：step/error_kind/cleanup。journal 是本次日志的相对路径。
write_report(dir, report) 返回 Path；另有 format_stderr_line、classify、
new_run_id、prune_runs、runs_dir。FlowError 与 DriverError 不接受动态报错文字。
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum, IntEnum
import json
import os
from pathlib import Path
import re

from .driver import DriverError, Selector, WindowInfo


class ExitCode(IntEnum):
    OK = 0
    UNEXPECTED = 1
    BAD_ARGS = 2
    BAD_START_STATE = 10
    FAILED_BEFORE_PUBLISH = 20
    UNCERTAIN_AFTER_PUBLISH = 30


class Step(str, Enum):
    PRECHECK = "预检"
    LOCK = "取锁"
    FIND_MAIN_WINDOW = "找主窗口"
    CHECK_RESIDUAL_WINDOWS = "查残留窗口"
    OPEN_MOMENTS = "开朋友圈窗口"
    CHECK_EDITOR = "查编辑页"
    SELECT_IMAGES = "选图"
    WRITE_TEXT = "写正文"
    SET_VISIBILITY = "设可见范围"
    VERIFY = "核对"
    PUBLISH = "最终发表"
    CONFIRM_PUBLISH = "确认发表结果"
    PLACE_WINDOW = "放置窗口"
    CLEANUP = "清理"


class FlowError(Exception):
    exit_code = ExitCode.FAILED_BEFORE_PUBLISH
    deterministic = False
    message = "流程执行失败"

    def __init__(self, message=None, *, selector=None, window=None, matches=None):
        super().__init__(self.message)
        self.selector = selector
        self.window = window
        self.matches = matches


class UsageError(FlowError):
    exit_code = ExitCode.BAD_ARGS
    message = "参数或预检错误"


class StartStateError(FlowError):
    exit_code = ExitCode.BAD_START_STATE
    message = "微信起始状态不符合要求"


class FailedBeforePublish(FlowError):
    message = "点发表前失败"


class PlacementFailed(FailedBeforePublish):
    message = "窗口放置失败"


class TagNotFound(FailedBeforePublish):
    deterministic = True
    message = "未找到标签"


class TagAmbiguous(FailedBeforePublish):
    deterministic = True
    message = "标签不唯一"


class UncertainAfterPublish(FlowError):
    exit_code = ExitCode.UNCERTAIN_AFTER_PUBLISH
    message = "发表后结果不确定，请先核对朋友圈，勿重发"


_ERROR_KINDS = frozenset((
    "DriverError", "Occluded", "ElementNotFound", "AmbiguousElement",
    "ActionRejected", "DriverTimeout", "DriverUnavailable", "FlowError",
    "UsageError", "StartStateError", "FailedBeforePublish", "PlacementFailed",
    "TagNotFound", "TagAmbiguous", "UncertainAfterPublish", "UnexpectedError",
))
_WINDOW_TITLES = frozenset(("微信", "朋友圈", "选择文件", "wechat",
                            "微信谁可以看", "微信不给谁看"))
_LABELS = frozenset(("发表", "取消", "确定", "谁可以看", "不给谁看", "公开",
                     "私密", "完成", "搜索", "打开", "文件名", "不保留",
                     "部分可见", "标签", "朋友", "文件名称：", "谁可以看  "))
_ROLES = frozenset(("button", "push button", "combo box", "text", "text field", "entry", "label", "list",
                    "list item", "list_item", "radio button", "radio_button",
                    "checkbox", "check box", "edit", "edit text", "frame",
                    "filler", "window", "dialog", "panel", "tab", "tab item"))
_CLEANUP_RESULTS = frozenset(("ok", "failed", "succeeded", "not_needed",
                              "skipped", "成功", "失败", "无需清理", "预算耗尽"))
_OUTCOMES = {
    "bad_arguments": "参数错误",
    "bad_start_state": "起始状态错误",
    "failed_before_publish": "点发表前失败",
    "uncertain_after_publish": "发表后结果不确定，请先核对朋友圈，勿重发",
}


def _kind(value):
    if value is None:
        return None
    # 异常（或异常类）沿继承链取第一个在白名单里的类名，子类不会被记成 UnexpectedError。
    cls = type(value) if isinstance(value, BaseException) else value
    if isinstance(cls, type):
        for base in cls.__mro__:
            if base.__name__ in _ERROR_KINDS:
                return base.__name__
        return "UnexpectedError"
    return value if isinstance(value, str) and value in _ERROR_KINDS else "UnexpectedError"


def _step(value):
    try:
        return Step(value).value
    except (ValueError, TypeError):
        raise ValueError("步骤无效") from None


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _cleanup(value):
    if type(value) is bool:
        return value
    return value if isinstance(value, str) and value in _CLEANUP_RESULTS else None


class Journal:
    def __init__(self, path, clock):
        self.path = Path(path)
        self.clock = clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._publish_clicked = False
        if self.path.exists():
            # 保守恢复：截断行也可能意味着发表意图已经写入。
            with self.path.open(encoding="utf-8") as old:
                self._publish_clicked = any('"about_to_click"' in line for line in old)
        self._file = self.path.open("a", encoding="utf-8")

    @property
    def publish_clicked(self):
        return self._publish_clicked

    def _append(self, event, **fields):
        record = {"event": event, "time": self.clock.now(), **fields}
        self._file.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._file.flush()

    def step_start(self, step):
        self._append("step_start", step=_step(step))

    def step_end(self, step, ok, error_kind=None):
        self._append("step_end", step=_step(step), ok=bool(ok),
                     error_kind=_kind(error_kind))

    def attempt_start(self, n):
        if type(n) is not int or n < 1:
            raise ValueError("尝试次数无效")
        self._append("attempt_start", n=n)

    def cleanup(self, result):
        self._append("cleanup", result=_cleanup(result))

    def about_to_click(self):
        self._append("about_to_click")
        # 写入或 fsync 出错时也按可能已经发表处理，不允许重试。
        self._publish_clicked = True
        os.fsync(self._file.fileno())

    def click_returned(self):
        self._append("click_returned")

    def close(self):
        self._file.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def classify(journal, error) -> ExitCode:
    """仅按发表意图分类；UsageError/StartStateError 由入口单独处理。"""
    return (ExitCode.UNCERTAIN_AFTER_PUBLISH if journal.publish_clicked
            else ExitCode.FAILED_BEFORE_PUBLISH)


@dataclass
class Report:
    schema: int = 1
    run_id: str = ""
    started_at: float | str = 0.0
    ended_at: float | str = 0.0
    exit_code: ExitCode = ExitCode.FAILED_BEFORE_PUBLISH
    outcome: str = "failed_before_publish"
    mode: str = "preview"
    publish_clicked: bool = False
    step: Step = Step.PRECHECK
    error: dict | BaseException = field(default_factory=dict)
    inputs: dict = field(default_factory=dict)
    windows: list = field(default_factory=list)
    attempts: list = field(default_factory=list)
    journal: str = ""


def _selector(value):
    if isinstance(value, Selector):
        value = {"role": value.role, "name": value.name, "depth": value.depth}
    if not isinstance(value, dict):
        return {}
    result = {}
    role, name, depth = value.get("role"), value.get("name"), value.get("depth")
    if isinstance(role, str) and role in _ROLES:
        result["role"] = role
    if isinstance(name, str) and name in _LABELS:
        result["name"] = name
    if _count(depth) is not None:
        result["depth"] = [depth, depth]
    elif (isinstance(depth, (tuple, list)) and len(depth) == 2
          and all(_count(n) is not None for n in depth) and depth[0] <= depth[1]):
        result["depth"] = list(depth)
    return result


def _error(value):
    if isinstance(value, BaseException):
        value = {"driver_kind": value if isinstance(value, DriverError) else None,
                 "flow_kind": value if isinstance(value, FlowError) else None,
                 "selector": getattr(value, "selector", None),
                 "matches": getattr(value, "matches", None)}
    return {"driver_kind": _kind(value.get("driver_kind")),
            "flow_kind": _kind(value.get("flow_kind")),
            "selector": _selector(value.get("selector")),
            "matches": _count(value.get("matches"))}


def _window(value):
    if isinstance(value, WindowInfo):
        value = {"title": value.title, "width": value.bounds.w,
                 "height": value.bounds.h}
    title = value.get("title")
    if not isinstance(title, str) or title not in _WINDOW_TITLES:
        return {"title": "其他"}
    return {"title": title, "width": _count(value.get("width")),
            "height": _count(value.get("height"))}


def _time(value):
    if type(value) in (int, float):
        return value
    try:
        datetime.fromisoformat(value)
    except (ValueError, TypeError):
        raise ValueError("报告时间无效") from None
    return value


def write_report(dir, report: Report) -> Path:
    """只序列化契约字段；未知字段与动态标签丢弃。"""
    if type(report.schema) is not int or report.schema != 1:
        raise ValueError("报告版本无效")
    if not isinstance(report.run_id, str) or not re.fullmatch(r"[0-9][0-9T_.-]*-[0-9]+", report.run_id):
        raise ValueError("运行编号无效")
    if report.outcome not in _OUTCOMES or report.mode not in ("preview", "publish"):
        raise ValueError("报告状态无效")
    # 日志只能引用当前运行的相对日志文件，不能成为泄露路径的通道。
    journal = report.journal or report.run_id + ".journal.jsonl"
    parts = Path(journal).parts
    if (Path(journal).is_absolute() or ".." in parts
            or Path(journal).name != report.run_id + ".journal.jsonl"
            or any(p not in ("replica", "linux_exec", "data", "runs") for p in parts[:-1])):
        raise ValueError("日志相对路径无效")
    inputs = {k: _count(report.inputs.get(k))
              for k in ("image_count", "target_count", "text_length")}
    visibility = report.inputs.get("visibility")
    inputs["visibility"] = visibility if visibility in ("public", "private", "include", "exclude") else None
    payload = {"schema": report.schema, "run_id": report.run_id,
               "started_at": _time(report.started_at), "ended_at": _time(report.ended_at),
               "exit_code": int(ExitCode(report.exit_code)), "outcome": report.outcome,
               "mode": report.mode, "publish_clicked": bool(report.publish_clicked),
               "step": _step(report.step), "error": _error(report.error),
               "inputs": inputs, "windows": [_window(w) for w in report.windows],
               "attempts": [{"step": None if a["step"] is None else _step(a["step"]),
                             "error_kind": _kind(a.get("error_kind")),
                             "cleanup": _cleanup(a.get("cleanup"))} for a in report.attempts],
               "journal": journal}
    directory = Path(dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (report.run_id + ".report.json")
    with path.open("w", encoding="utf-8") as output:
        json.dump(payload, output, ensure_ascii=False, indent=2, allow_nan=False)
        output.write("\n")
    return path


def format_stderr_line(outcome, step, reason, report_path) -> str:
    """reason 必须由流程提供固定中文句，不得拼接业务输入。"""
    if any(c in str(reason) + str(report_path) for c in "\r\n"):
        raise ValueError("错误摘要必须为单行")
    return f"{_OUTCOMES[outcome]}·{_step(step)}·{reason}（报告：{report_path}）"


def new_run_id() -> str:
    return f"{datetime.now():%Y%m%dT%H%M%S%f}-{os.getpid()}"


def runs_dir() -> Path:
    path = Path(__file__).resolve().parent / "data" / "runs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def prune_runs(dir, keep=200):
    """以运行编号的时间戳排序；每次运行的报告与日志一起删除。"""
    if keep < 0:
        raise ValueError("保留次数无效")
    directory = Path(dir)
    runs = {}
    for suffix in (".report.json", ".journal.jsonl"):
        for path in directory.glob("*" + suffix):
            if path.is_file():
                runs.setdefault(path.name[:-len(suffix)], []).append(path)
    for run_id in sorted(runs, reverse=True)[keep:]:
        for path in runs[run_id]:
            path.unlink()
