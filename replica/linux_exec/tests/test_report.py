"""报告和日志只含虚构计数与固定枚举。"""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from linux_exec.driver import FakeClock, Selector, WindowInfo, Rect, ElementNotFound
from linux_exec.report import (
    ExitCode, Step, Journal, Report, write_report, classify, format_stderr_line,
    new_run_id, prune_runs, runs_dir, FlowError, UsageError, StartStateError,
    FailedBeforePublish, PlacementFailed, TagNotFound, TagAmbiguous,
    UncertainAfterPublish,
)


class ReportTests(unittest.TestCase):
    def test_flow_errors_are_fixed_and_classified(self):
        for cls, code in ((FlowError, 20), (UsageError, 2), (StartStateError, 10),
                          (FailedBeforePublish, 20), (PlacementFailed, 20),
                          (TagNotFound, 20), (TagAmbiguous, 20), (UncertainAfterPublish, 30)):
            error = cls("金丝雀正文/路径/名字")
            self.assertNotIn("金丝雀", str(error))
            self.assertEqual(error.exit_code, code)
            self.assertEqual(error.deterministic, cls in (TagNotFound, TagAmbiguous))
        self.assertTrue(issubclass(PlacementFailed, FailedBeforePublish))

    def test_journal_fsync_precedes_return_and_recovers_intent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.journal.jsonl"
            clock = FakeClock()
            with Journal(path, clock) as journal:
                journal.attempt_start(1)
                journal.step_start(Step.PUBLISH)
                self.assertEqual(classify(journal, UncertainAfterPublish()), 20)
                observed = []
                real_fsync = os.fsync
                def fsync(fd):
                    records = [json.loads(line) for line in path.read_text().splitlines()]
                    self.assertEqual(records[-1]["event"], "about_to_click")
                    observed.append(True)
                    real_fsync(fd)
                with patch("linux_exec.report.os.fsync", side_effect=fsync):
                    journal.about_to_click()
                self.assertEqual(observed, [True])
                self.assertTrue(journal.publish_clicked)
                self.assertEqual(classify(journal, FailedBeforePublish()), 30)
                journal.click_returned()
                clock.advance(1)
                journal.step_end(Step.PUBLISH, False, ElementNotFound("金丝雀"))
                journal.cleanup("金丝雀")
            records = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual(records[-2]["error_kind"], "ElementNotFound")
            self.assertEqual(records[-2]["time"], 1)
            self.assertNotIn("金丝雀", path.read_text())
            with Journal(path, clock) as reopened:
                self.assertTrue(reopened.publish_clicked)

    def test_fsync_failure_is_conservative(self):
        with tempfile.TemporaryDirectory() as tmp:
            with Journal(Path(tmp) / "journal", FakeClock()) as journal:
                with patch("linux_exec.report.os.fsync", side_effect=OSError()):
                    with self.assertRaises(OSError):
                        journal.about_to_click()
                self.assertEqual(classify(journal, RuntimeError()), 30)

    def test_report_privacy_canaries_and_contract_fields(self):
        secrets = ["金丝雀正文", "/虚构/金丝雀图片.png", "金丝雀人名"]
        error = ElementNotFound(secrets[0], selector=Selector(
            role="button", name=secrets[2], description=secrets[0], depth=(2, 5)), matches=0)
        report = Report(run_id=new_run_id(), started_at=0, ended_at=1,
                        step=Step.SELECT_IMAGES, error=error,
                        inputs={"image_count": 2, "visibility": "private", "target_count": 0,
                                "text_length": 12, "text": secrets[0], "paths": secrets[1], "names": secrets[2]},
                        windows=[WindowInfo(1, "w", secrets[2], "fake", Rect(0, 0, 1, 1), True, 0),
                                 {"title": "微信", "width": 800, "height": 600, "text": secrets[0]}],
                        attempts=[{"step": Step.SELECT_IMAGES, "error_kind": "ElementNotFound",
                                   "cleanup": "ok", "text": secrets[0]}])
        with tempfile.TemporaryDirectory() as tmp:
            path = write_report(tmp, report)
            text = path.read_text()
            for secret in secrets:
                self.assertNotIn(secret, text)
            payload = json.loads(text)
            self.assertEqual(payload["error"]["selector"], {"role": "button", "depth": [2, 5]})
            self.assertEqual(payload["error"]["matches"], 0)
            self.assertEqual(payload["windows"], [{"title": "其他"}, {"title": "微信", "width": 800, "height": 600}])
            self.assertEqual(payload["journal"], report.run_id + ".journal.jsonl")
            self.assertEqual(payload["step"], "选图")
            report.error = {"driver_kind": secrets[0], "flow_kind": "TagNotFound",
                            "selector": {"role": secrets[2], "name": "发表", "depth": 8,
                                         "description": secrets[0]}, "message": secrets[0]}
            payload = json.loads(write_report(tmp, report).read_text())
            self.assertEqual(payload["error"]["driver_kind"], "UnexpectedError")
            self.assertEqual(payload["error"]["selector"], {"name": "发表", "depth": [8, 8]})
            report.journal = secrets[1]
            with self.assertRaises(ValueError):
                write_report(tmp, report)

    def test_prune_groups_recent_200_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for n in range(205):
                # 最后一次没有报告，仍占一次运行。
                run_id = f"20260101T000000{n:06d}-1"
                (directory / (run_id + ".journal.jsonl")).touch()
                if n < 204:
                    (directory / (run_id + ".report.json")).touch()
            unrelated = directory / "保留.txt"
            unrelated.touch()
            prune_runs(directory)
            self.assertEqual(len(list(directory.glob("*.journal.jsonl"))), 200)
            self.assertEqual(len(list(directory.glob("*.report.json"))), 199)
            self.assertFalse((directory / "20260101T000000000004-1.journal.jsonl").exists())
            self.assertTrue((directory / "20260101T000000000005-1.journal.jsonl").exists())
            prune_runs(directory, keep=0)
            self.assertEqual(list(directory.iterdir()), [unrelated])

    def test_runs_directory_is_package_relative_and_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            module_path = Path(tmp) / "replica" / "linux_exec" / "report.py"
            with patch("linux_exec.report.__file__", str(module_path)):
                expected = module_path.parent / "data" / "runs"
                self.assertEqual(runs_dir(), expected)
                self.assertTrue(expected.is_dir())
                self.assertEqual(runs_dir(), expected)

    def test_invalid_report_metadata_has_fixed_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            for kwargs in ({"run_id": "金丝雀"}, {"started_at": "金丝雀"},
                           {"schema": "金丝雀"}, {"step": "金丝雀"}):
                report = Report(run_id=new_run_id())
                for key, value in kwargs.items():
                    setattr(report, key, value)
                with self.assertRaises(ValueError) as raised:
                    write_report(tmp, report)
                self.assertNotIn("金丝雀", str(raised.exception))

    def test_stderr_states_and_exit_codes(self):
        states = {"bad_arguments": "参数错误", "bad_start_state": "起始状态错误",
                  "failed_before_publish": "点发表前失败",
                  "uncertain_after_publish": "发表后结果不确定，请先核对朋友圈，勿重发"}
        for outcome, state in states.items():
            self.assertEqual(format_stderr_line(outcome, Step.SELECT_IMAGES,
                             "选图框读回个数不符", "runs/test.report.json"),
                             f"{state}·选图·选图框读回个数不符（报告：runs/test.report.json）")
        self.assertEqual([int(c) for c in ExitCode], [0, 1, 2, 10, 20, 30])
        self.assertEqual(len(Step), 14)
        self.assertRegex(new_run_id(), r"^\d{8}T\d{12}-\d+$")


if __name__ == "__main__":
    unittest.main()
