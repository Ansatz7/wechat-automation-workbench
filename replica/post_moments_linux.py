"""Linux 朋友圈执行入口；流程与桌面操作由 linux_exec 负责。"""

from functools import partial
import json
import sys

from linux_exec import cli, lock, moments_flow, report, retry
from linux_exec.atspi_reader import AtspiReader
from linux_exec.cua_driver import CuaDriver
from linux_exec.driver import DriverError, SystemClock


def default_driver_factory(clock):
    return CuaDriver(clock, atspi=AtspiReader())


_OUTCOMES = {
    report.ExitCode.BAD_ARGS: "bad_arguments",
    report.ExitCode.BAD_START_STATE: "bad_start_state",
    report.ExitCode.FAILED_BEFORE_PUBLISH: "failed_before_publish",
    report.ExitCode.UNCERTAIN_AFTER_PUBLISH: "uncertain_after_publish",
}


def _failure(directory, run_id, started_at, clock, journal, args, driver,
             attempts, code, error):
    step = (attempts[-1].get("step") if attempts else None) or report.Step.PRECHECK
    if isinstance(error, lock.LockBusy):
        step = report.Step.LOCK
    windows = []
    # 发表意图一旦落盘（退出码 30），之后绝不再调用任何驱动方法，窗口列表留空。
    if driver is not None and not journal.publish_clicked:
        try:
            windows = driver.list_windows()
        except Exception:
            pass
    inputs = {} if args is None else dict(
        image_count=len(args.media), visibility=args.visibility,
        target_count=len(args.targets), text_length=len(args.text))
    outcome = _OUTCOMES[code]
    path = "linux_exec/data/runs/" + run_id + ".report.json"
    try:
        report.write_report(directory, report.Report(
            run_id=run_id, started_at=started_at, ended_at=clock.now(),
            exit_code=code, outcome=outcome,
            mode="publish" if args is not None and args.publish else "preview",
            publish_clicked=journal.publish_clicked, step=step,
            error=report.StartStateError() if isinstance(error, lock.LockBusy) else error,
            inputs=inputs, windows=windows, attempts=attempts,
            journal=run_id + ".journal.jsonl"))
    except Exception:
        # 报告写失败也必须保留退出分类和一句人话，绝不透传底层异常。
        pass
    if isinstance(error, lock.LockBusy):
        # LockBusy 的信息自带状态前缀，stderr 那句话要避免重复。
        reason = f"微信正被进程 {error.pid}（{error.script}）占用，等待 {error.wait:g} 秒仍未释放"
    elif isinstance(error, (report.FlowError, DriverError)):
        reason = str(error)
    else:
        reason = "执行层发生未预料异常"
    print(report.format_stderr_line(outcome, step, reason, path), file=sys.stderr)


def main(argv, driver_factory=default_driver_factory, clock=None) -> int:
    clock = clock if clock is not None else SystemClock()
    journal = directory = args = driver = None
    attempts = []
    result = None
    code = report.ExitCode.OK
    try:
        started_at = clock.now()  # 必须早于参数预检及等锁。
        argument_error = None
        try:
            args = cli.parse_args(argv)
        except report.UsageError as error:
            argument_error = error
        directory = report.runs_dir()
        run_id = report.new_run_id()
        journal = report.Journal(directory / (run_id + ".journal.jsonl"), clock)
        journal.step_start(report.Step.PRECHECK)
        journal.step_end(report.Step.PRECHECK, argument_error is None, argument_error)
        if argument_error is not None:
            raise argument_error
        journal.step_start(report.Step.LOCK)
        with lock.desktop_lock(wait=20, clock=clock, script_name="post_moments_linux.py"):
            journal.step_end(report.Step.LOCK, True)
            driver = driver_factory(clock)
            retried = retry.run_with_retries(
                driver, clock, journal,
                run_attempt=partial(moments_flow.run_attempt, driver, clock, journal,
                                    args, started_at),
                cleanup=partial(retry.cleanup_own_windows, driver, clock),
                started_at=started_at)
            attempts = retried.attempts
            code = retried.exit_code
            if code != report.ExitCode.OK:
                _failure(directory, run_id, started_at, clock, journal, args,
                         driver, attempts, code, retried.error)
            else:
                result = json.dumps(retried.result, ensure_ascii=False)
        journal.close()
    except Exception as error:
        if journal is None:
            code = report.ExitCode.UNEXPECTED
            print("执行层日志未能打开", file=sys.stderr)
        else:
            if journal.publish_clicked:
                code = report.ExitCode.UNCERTAIN_AFTER_PUBLISH
            elif isinstance(error, report.UsageError) and error is argument_error:
                code = report.ExitCode.BAD_ARGS
            elif isinstance(error, lock.LockBusy):
                code = report.ExitCode.BAD_START_STATE
            else:
                code = report.classify(journal, error)
            _failure(directory, run_id, started_at, clock, journal, args,
                     driver, attempts, code, error)
    finally:
        close = getattr(driver, "close", None)
        if close is not None:
            try:
                close()  # 结束 cua 会话，释放它在 X 上建的虚拟键盘/指针。
            except Exception:
                pass
        if journal is not None:
            try:
                journal.close()
            except Exception:
                pass
        try:
            report.prune_runs(directory if directory is not None else report.runs_dir(), keep=200)
        except Exception:
            pass
    if code == report.ExitCode.OK:
        print(result)
    return int(code)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
