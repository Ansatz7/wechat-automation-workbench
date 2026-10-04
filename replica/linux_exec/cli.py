"""参数解析与预检：只返回归一后的输入，不碰微信，不输出业务文字。"""

import argparse
from dataclasses import dataclass, field
from pathlib import Path

from .report import UsageError


# 契约错误只采用类属性 message；每句都是固定文字，不带用户输入。
class InvalidArguments(UsageError):
    message = "命令行参数无效"


class MissingInputs(UsageError):
    message = "创建图文需要图片和正文"


class EmptyText(UsageError):
    message = "正文不能留空"


class TextReadFailed(UsageError):
    message = "正文文件必须是可读取的 UTF-8 文件"


class InvalidImageCount(UsageError):
    message = "图片数量必须为 1–9 张"


class InvalidMedia(UsageError):
    message = "图片必须是存在的 PNG/JPG/JPEG/BMP 文件"


class TargetsNotAllowed(UsageError):
    message = "公开/私密不接受 --target"


class InvalidTarget(UsageError):
    message = "--target 格式应为 friend:名称 或 tag:名称"


class UnsupportedVisibility(UsageError):
    message = "Linux 暂只支持 exclude 加一个标签"


@dataclass
class Args:
    text: str = field(repr=False)
    media: list[Path] = field(repr=False)
    visibility: str
    targets: list[tuple[str, str]] = field(repr=False)
    require_empty_editor: bool = True
    publish: bool = False


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse 的原始报错会包含路径、名字或未知参数，不能透传。
        raise InvalidArguments() from None


def parse_args(argv: list[str] | None = None) -> Args:
    parser = _Parser(description=__doc__, allow_abbrev=False)
    text_input = parser.add_mutually_exclusive_group()
    text_input.add_argument("--text", help="朋友圈正文")
    text_input.add_argument("--text-file", type=Path, help="UTF-8 正文文件")
    parser.add_argument("--media", nargs="*", type=Path, help="1–9 张图片")
    parser.add_argument("--visibility", choices=("public", "private", "include", "exclude"),
                        default="public")
    parser.add_argument("--target", action="append", default=[])
    parser.add_argument("--require-empty-editor", action="store_true",
                        help="已有编辑页时失败（始终如此）")
    parser.add_argument("--publish", action="store_true", help="核对后发表；默认预览")
    raw = parser.parse_args(argv)

    if raw.visibility in ("public", "private") and raw.target:
        raise TargetsNotAllowed()
    targets = []
    for value in raw.target:
        kind, sep, name = value.partition(":")
        if not sep or kind not in ("friend", "tag") or not name.strip():
            raise InvalidTarget()
        targets.append((kind, name.strip()))
    if (raw.visibility == "include"
            or (raw.visibility == "exclude"
                and (len(targets) != 1 or targets[0][0] != "tag"))):
        raise UnsupportedVisibility()

    if raw.media is None or (raw.text is None and raw.text_file is None):
        raise MissingInputs()
    if not 1 <= len(raw.media) <= 9:
        raise InvalidImageCount()
    try:
        # 与 Windows 版一致：UTF-8、通用换行；不裁剪实际正文。
        text = raw.text_file.read_text(encoding="utf-8") if raw.text_file else raw.text
    except (OSError, UnicodeError, ValueError):
        raise TextReadFailed() from None
    if not text.strip():
        raise EmptyText()

    try:
        paths = [p.expanduser().resolve(strict=True) for p in raw.media]
        if any(not p.is_file() or p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".bmp")
               for p in paths):
            raise InvalidMedia()
    except (OSError, RuntimeError, ValueError):
        raise InvalidMedia() from None
    return Args(text=text, media=paths, visibility=raw.visibility, targets=targets,
                require_empty_editor=True, publish=raw.publish)
