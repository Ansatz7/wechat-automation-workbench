"""AI 图文批量导入格式与队列字段校验。"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

CHINA = timezone(timedelta(hours=8))
VISIBILITIES = {"public", "private", "include", "exclude"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp"}


def parse_import(filename: str, content: str) -> list[dict]:
    """读取 JSON，或 Markdown 中的一个 JSON 代码块。"""
    if len(content.encode("utf-8")) > 2_000_000:
        raise ValueError("导入文件超过 2 MB")
    suffix = Path(filename).suffix.lower()
    if suffix == ".md":
        match = re.search(r"```json\s*([\s\S]*?)\s*```", content, re.I)
        if not match:
            raise ValueError("Markdown 中需要一个 ```json ... ``` 图文数据块")
        content = match.group(1)
    elif suffix != ".json":
        raise ValueError("只支持 .json 或 .md 文件")
    try:
        payload = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 格式错误：第 {exc.lineno} 行 {exc.msg}") from exc
    if isinstance(payload, list):
        posts, base_dir = payload, None
    elif isinstance(payload, dict):
        if payload.get("version", 1) != 1:
            raise ValueError("只支持 version 1 格式")
        posts, base_dir = payload.get("posts"), payload.get("base_dir")
    else:
        raise ValueError("顶层必须是 posts 数组或直接使用数组")
    if not isinstance(posts, list) or not 1 <= len(posts) <= 100:
        raise ValueError("一次需导入 1–100 篇图文")
    return [normalize_post(post, base_dir=base_dir) for post in posts]


def normalize_post(raw: dict, base_dir: str | None = None, require_schedule: bool = True) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("每篇图文必须是 JSON 对象")
    title = str(raw.get("title") or "").strip()
    body = str(raw.get("text") or raw.get("body") or "").strip()
    if len(title) > 100:
        raise ValueError("标题最多 100 字")
    if len(body) > 10_000:
        raise ValueError("正文最多 10000 字")
    media = raw.get("media", [])
    if isinstance(media, str):
        media = [line.strip() for line in media.splitlines() if line.strip()]
    if not isinstance(media, list) or len(media) > 9 or any(not isinstance(x, str) for x in media):
        raise ValueError("media 必须是最多 9 个图片路径组成的数组")
    base = Path(base_dir).expanduser() if base_dir else None
    paths = []
    for item in media:
        path = Path(item.strip()).expanduser()
        if not path.is_absolute():
            if base is None or not base.is_absolute():
                raise ValueError("相对图片路径需要顶层绝对路径 base_dir")
            path = base / path
        if path.suffix.lower() not in IMAGE_SUFFIXES:
            raise ValueError(f"图片格式不支持：{path.suffix}")
        paths.append(str(path.resolve(strict=False)))
    visibility = str(raw.get("visibility") or "public").strip().lower()
    if visibility not in VISIBILITIES:
        raise ValueError("visibility 应为 public/private/include/exclude")
    targets_raw = raw.get("targets", [])
    if not isinstance(targets_raw, list):
        raise ValueError("targets 必须是数组")
    targets = []
    for target in targets_raw:
        if isinstance(target, str):
            kind, sep, name = target.partition(":")
            if not sep:
                raise ValueError("targets 字符串格式为 friend:名称 或 tag:名称")
        elif isinstance(target, dict):
            kind, name = target.get("type"), target.get("name")
        else:
            raise ValueError("targets 中的每项必须是字符串或对象")
        kind, name = str(kind or "").strip(), str(name or "").strip()
        if kind not in ("friend", "tag") or not name or len(name) > 100:
            raise ValueError("targets 项需要 type=friend/tag 和非空 name")
        targets.append({"type": kind, "name": name})
    if len(targets) > 30:
        raise ValueError("指定可见对象最多 30 个")
    if visibility in ("public", "private") and targets:
        raise ValueError("公开/私密不应填写 targets")
    scheduled_at = str(raw.get("scheduled_at") or "").strip()
    scheduled_ts = None
    if scheduled_at:
        try:
            moment = datetime.fromisoformat(scheduled_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("scheduled_at 应为 2026-09-25T09:30 或带时区的 ISO 日期") from exc
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=CHINA)
        scheduled_ts = moment.timestamp()
        scheduled_at = moment.astimezone(CHINA).strftime("%Y-%m-%dT%H:%M")
    issues = []
    if not title:
        title = (body.splitlines()[0][:48] if body else "未命名图文")
    if not body:
        issues.append("正文为空")
    if not paths:
        issues.append("缺少图片")
    for path in paths:
        if not Path(path).is_file():
            issues.append(f"图片不存在：{path}")
    if visibility in ("include", "exclude") and not targets:
        issues.append("指定可见范围缺少朋友或标签")
    if require_schedule:
        if scheduled_ts is None:
            issues.append("尚未设置发送时间")
        elif scheduled_ts <= datetime.now(timezone.utc).timestamp():
            issues.append("发送时间已过")
    return {"title": title, "body": body, "media": paths,
            "scheduled_at": scheduled_at, "scheduled_ts": scheduled_ts,
            "visibility": visibility, "targets": targets,
            "status": "draft" if issues else "queued", "issues": issues}
