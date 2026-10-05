import contextlib
from dataclasses import is_dataclass
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from linux_exec.cli import Args, parse_args
from linux_exec.report import ExitCode, UsageError


class CliTests(unittest.TestCase):
    CANARY = "FICTIONAL_CANARY_9381"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.image = self.root / (self.CANARY + ".png")
        self.image.write_bytes(b"fake image")
        self.base = ["--text", self.CANARY, "--media", str(self.image)]

    def assert_bad(self, argv, message):
        stderr = io.StringIO()
        stdout = io.StringIO()
        with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(stdout):
            with self.assertRaises(UsageError) as caught:
                parse_args(argv)
        error = caught.exception
        self.assertEqual(str(error), message)
        self.assertEqual(error.message, message)
        self.assertEqual(error.exit_code, ExitCode.BAD_ARGS)
        for value in (str(error), repr(error), stderr.getvalue(), stdout.getvalue()):
            self.assertNotIn(self.CANARY, value)
            self.assertNotIn(str(self.root), value)
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(stdout.getvalue(), "")
        self.assertIsNone(error.__cause__)
        self.assertTrue(error.__context__ is None or error.__suppress_context__)

    def test_default_is_public_preview_and_empty_editor_required(self):
        args = parse_args(self.base)
        self.assertIsInstance(args, Args)
        self.assertTrue(is_dataclass(args))
        self.assertEqual(args.text, self.CANARY)
        self.assertEqual(args.media, [self.image.resolve()])
        self.assertEqual(args.visibility, "public")
        self.assertEqual(args.targets, [])
        self.assertFalse(args.publish)
        self.assertTrue(args.require_empty_editor)
        self.assertNotIn(self.CANARY, repr(args))

    def test_publish_and_require_empty_editor_flags(self):
        args = parse_args(self.base + ["--publish", "--require-empty-editor"])
        self.assertTrue(args.publish)
        self.assertTrue(args.require_empty_editor)

    def test_private_without_targets(self):
        self.assertEqual(parse_args(self.base + ["--visibility", "private"]).visibility,
                         "private")

    def test_missing_media(self):
        self.assert_bad(["--text", self.CANARY], "创建图文需要图片和正文")

    def test_missing_text(self):
        self.assert_bad(["--media", str(self.image)], "创建图文需要图片和正文")

    def test_empty_text(self):
        self.assert_bad(["--text", "", "--media", str(self.image)], "正文不能留空")

    def test_whitespace_text(self):
        self.assert_bad(["--text", " \t\n\u3000", "--media", str(self.image)], "正文不能留空")

    def test_nonempty_text_is_not_trimmed(self):
        text = " \n虚构正文🙂\t\n "
        self.assertEqual(parse_args(["--text", text, "--media", str(self.image)]).text, text)

    def test_text_file_utf8_and_universal_newlines(self):
        path = self.root / (self.CANARY + ".txt")
        path.write_bytes("虚构正文🙂\r\n第二行\r第三行\n".encode("utf-8"))
        args = parse_args(["--text-file", str(path), "--media", str(self.image)])
        self.assertEqual(args.text, "虚构正文🙂\n第二行\n第三行\n")

    def test_empty_text_file(self):
        path = self.root / (self.CANARY + ".txt")
        path.write_text(" \n", encoding="utf-8")
        self.assert_bad(["--text-file", str(path), "--media", str(self.image)],
                        "正文不能留空")

    def test_unreadable_text_file(self):
        with patch.object(Path, "read_text", side_effect=PermissionError(self.CANARY)):
            self.assert_bad(["--text-file", str(self.image), "--media", str(self.image)],
                            "正文文件必须是可读取的 UTF-8 文件")

    def test_missing_text_file(self):
        self.assert_bad(["--text-file", str(self.root / self.CANARY),
                         "--media", str(self.image)], "正文文件必须是可读取的 UTF-8 文件")

    def test_text_file_is_directory(self):
        self.assert_bad(["--text-file", str(self.root), "--media", str(self.image)],
                        "正文文件必须是可读取的 UTF-8 文件")

    def test_invalid_utf8_file(self):
        path = self.root / (self.CANARY + ".txt")
        path.write_bytes(b"\xff")
        self.assert_bad(["--text-file", str(path), "--media", str(self.image)],
                        "正文文件必须是可读取的 UTF-8 文件")

    def test_text_sources_are_mutually_exclusive(self):
        self.assert_bad(self.base + ["--text-file", str(self.image)], "命令行参数无效")

    def test_zero_images(self):
        self.assert_bad(["--text", self.CANARY, "--media"], "图片数量必须为 1–9 张")

    def test_ten_images(self):
        self.assert_bad(["--text", self.CANARY, "--media"] + [str(self.image)] * 10,
                        "图片数量必须为 1–9 张")

    def test_nine_images(self):
        paths = []
        for i in range(9):
            path = self.root / f"fake-{i}.png"
            path.write_bytes(b"fake image")
            paths.append(path)
        self.assertEqual(parse_args(["--text", self.CANARY, "--media"]
                                    + [str(p) for p in paths]).media, paths)

    def test_missing_image(self):
        self.assert_bad(["--text", self.CANARY, "--media",
                         str(self.root / (self.CANARY + "-missing.png"))],
                        "图片必须是存在的 PNG/JPG/JPEG/BMP 文件")

    def test_image_is_directory(self):
        path = self.root / (self.CANARY + "-dir.png")
        path.mkdir()
        self.assert_bad(["--text", self.CANARY, "--media", str(path)],
                        "图片必须是存在的 PNG/JPG/JPEG/BMP 文件")

    def test_gif_is_rejected(self):
        path = self.root / (self.CANARY + ".gif")
        path.write_bytes(b"fake gif")
        self.assert_bad(["--text", self.CANARY, "--media", str(path)],
                        "图片必须是存在的 PNG/JPG/JPEG/BMP 文件")

    def test_supported_extensions_case_insensitive(self):
        for ext in (".png", ".jpg", ".jpeg", ".bmp", ".PNG", ".JpEg"):
            with self.subTest(ext=ext):
                path = self.root / ("fake" + ext)
                path.write_bytes(b"fake image")
                self.assertEqual(parse_args(["--text", self.CANARY,
                                             "--media", str(path)]).media, [path])

    def test_relative_and_home_paths_are_resolved(self):
        cwd = Path.cwd()
        try:
            os.chdir(self.root)
            args = parse_args(["--text", self.CANARY, "--media", self.image.name])
        finally:
            os.chdir(cwd)
        self.assertEqual(args.media, [self.image])
        with patch.dict("os.environ", {"HOME": str(self.root)}):
            args = parse_args(["--text", self.CANARY, "--media", "~/" + self.image.name])
        self.assertEqual(args.media, [self.image])

    def test_public_target_rejected(self):
        self.assert_bad(self.base + ["--target", "tag:" + self.CANARY],
                        "公开/私密不接受 --target")

    def test_private_target_rejected(self):
        self.assert_bad(self.base + ["--visibility", "private", "--target", "tag:" + self.CANARY],
                        "公开/私密不接受 --target")

    def test_exclude_one_tag(self):
        args = parse_args(self.base + ["--visibility", "exclude", "--target",
                                      "tag:  " + self.CANARY + "  "])
        self.assertEqual(args.targets, [("tag", self.CANARY)])
        self.assertEqual(args.visibility, "exclude")

    def test_exclude_without_targets(self):
        self.assert_bad(self.base + ["--visibility", "exclude"],
                        "Linux 暂只支持 exclude 加一个标签")

    def test_exclude_two_targets(self):
        self.assert_bad(self.base + ["--visibility", "exclude", "--target", "tag:" + self.CANARY,
                                    "--target", "tag:虚构标签"],
                        "Linux 暂只支持 exclude 加一个标签")

    def test_exclude_friend(self):
        self.assert_bad(self.base + ["--visibility", "exclude", "--target", "friend:" + self.CANARY],
                        "Linux 暂只支持 exclude 加一个标签")

    def test_include_rejected(self):
        for targets in ([], ["--target", "tag:" + self.CANARY]):
            with self.subTest(target_count=len(targets) // 2):
                self.assert_bad(self.base + ["--visibility", "include"] + targets,
                                "Linux 暂只支持 exclude 加一个标签")

    def test_target_format(self):
        for value in (self.CANARY, "unknown:" + self.CANARY, "tag:", "friend: \t"):
            with self.subTest(format_case=value.split(":")[0]):
                self.assert_bad(self.base + ["--visibility", "exclude", "--target", value],
                                "--target 格式应为 friend:名称 或 tag:名称")

    def test_invalid_visibility(self):
        self.assert_bad(self.base + ["--visibility", self.CANARY], "命令行参数无效")

    def test_inspect_open_editor_not_available(self):
        self.assert_bad(self.base + ["--inspect-open-editor"], "命令行参数无效")

    def test_unknown_option_and_missing_value(self):
        self.assert_bad(self.base + ["--" + self.CANARY], "命令行参数无效")
        self.assert_bad(self.base + ["--target"], "命令行参数无效")

    def test_help_works(self):
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            with self.assertRaises(SystemExit) as caught:
                parse_args(["--help"])
        self.assertEqual(caught.exception.code, 0)
        self.assertNotIn("--inspect-open-editor", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
