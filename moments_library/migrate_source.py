"""只读扫描旧朋友圈目录，复制到本机素材库并补全配置。"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = Path(r"C:\Users\linyi\OneDrive\教培事业_电脑端备份_20260714\【待发朋友圈图文库】")
CONFIG = ROOT / "配置"

POST_TAGS = {
    1: ["服务展示", "口语", "发音", "批改图"],
    2: ["服务展示", "写作", "逻辑链", "批改图"],
    3: ["服务展示", "督学", "入营规划"],
    4: ["干货类", "口语", "语速", "语法"],
    5: ["干货类", "阅读", "同义替换", "解题方法"],
    6: ["干货类", "听力", "数字拼写", "解题方法"],
    7: ["干货类", "全科备考", "考前心态"],
    8: ["个例类", "全科备考", "首考出分"],
    9: ["干货类", "写作", "小作文", "解题方法"],
    10: ["个例类", "在职备考", "全科备考", "出分报喜"],
    11: ["干货类", "口语", "口语Part2", "解题方法"],
    12: ["干货类", "阅读", "长难句"],
    13: ["干货类", "写作", "同意与否", "解题方法"],
    14: ["个例类", "写作", "单科提分", "出分报喜"],
    15: ["干货类", "听力", "多选题", "解题方法"],
    16: ["干货类", "口语", "连贯度", "解题方法"],
    17: ["干货类", "阅读", "小标题题", "解题方法"],
    18: ["干货类", "写作", "主体段", "解题方法"],
    19: ["干货类", "全科备考", "考前冲刺", "模考"],
    20: ["个例类", "全科备考", "艺术生", "考前冲刺"],
}

FACT_CONFLICTS = {
    10: "正文及聊天写总分 6.5，配图成绩单显示总分 6.0。",
    14: "正文及聊天写写作 6.5、总分 7.5，配图成绩单显示写作 7.0、总分 8.0。",
    20: "正文及聊天写总分 6.5，配图成绩单显示总分 7.5。",
}

NEW_TOPICS = [
    "发音", "逻辑链", "语速", "语法", "同义替换", "数字拼写", "考前心态",
    "小作文", "口语Part2", "同意与否", "单科提分", "多选题", "连贯度",
    "小标题题", "主体段", "考前冲刺", "模考", "艺术生",
]


def load(name: str) -> dict:
    return json.loads((CONFIG / name).read_text(encoding="utf-8-sig"))


def save(name: str, data: dict) -> None:
    (CONFIG / name).write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def digest(path: Path) -> str:
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def copy_verified(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if digest(source) != digest(target):
            raise ValueError(f"现有本机素材与原文件不一致，请人工核对：{target}")
    else:
        shutil.copy2(source, target)
        if digest(source) != digest(target):
            raise ValueError(f"复制后校验失败：{target}")


def main() -> None:
    if not SOURCE.is_dir():
        raise ValueError(f"原目录不存在：{SOURCE}")
    dirs = {}
    for folder in SOURCE.iterdir():
        match = re.fullmatch(r"(\d{3})_(.+)", folder.name) if folder.is_dir() else None
        if match:
            dirs[int(match.group(1))] = folder
    if set(dirs) != set(range(1, 21)):
        raise ValueError(f"原目录篇号异常：{sorted(dirs)}")

    catalog = load("素材目录.json")
    posts_config = load("帖子配置.json")
    vocabulary = load("标签词表.json")
    existing_assets = {asset["id"]: asset for asset in catalog["assets"]}
    existing_posts = {post["id"]: post for post in posts_config["posts"]}
    for tag in NEW_TOPICS:
        if tag not in vocabulary["topics"]:
            vocabulary["topics"].append(tag)

    assets = []
    posts = []
    rows = []
    for number, folder in sorted(dirs.items()):
        post_id = f"P{number:03d}"
        source_text = folder / "朋友圈文案.txt"
        images = sorted(folder.glob("*.png"))
        expected = {source_text.name, *(image.name for image in images)}
        if set(item.name for item in folder.iterdir()) != expected or not images or len(images) > 9:
            raise ValueError(f"原目录文件不符合预期：{folder}")
        if not source_text.read_text(encoding="utf-8-sig").strip():
            raise ValueError(f"文案为空：{source_text}")
        text_id = f"T{number:03d}"
        text_path = Path("文案") / f"{post_id}.txt"
        copy_verified(source_text, ROOT / text_path)
        tags = POST_TAGS[number]
        text_asset = existing_assets.get(text_id) or {
            "id": text_id,
            "path": text_path.as_posix(),
            "kind": "text",
            "owner_post_id": post_id,
            "tags": tags,
            "reuse_scope": "改写参考",
            "source": f"{folder.name}/{source_text.name}",
            "fact_status": "待核对",
        }
        assets.append(text_asset)

        media_ids = []
        for index, image in enumerate(images, 1):
            image_id = f"I{number:03d}_{index:02d}"
            image_path = Path("图片/帖子") / f"{post_id}_{index:02d}.png"
            copy_verified(image, ROOT / image_path)
            media_ids.append(image_id)
            image_tags = [tags[0], *tags[1:3]]
            if len(images) > 1:
                image_tags.extend(["报名", "转账", "聊天图"] if index == 1 else ["成绩单", "出分报喜", "聊天图"])
            else:
                image_tags.append("聊天图")
            image_asset = existing_assets.get(image_id) or {
                "id": image_id,
                "path": image_path.as_posix(),
                "kind": "image",
                "owner_post_id": post_id,
                "case_id": post_id,
                "tags": list(dict.fromkeys(image_tags)),
                "reuse_scope": "仅同一案例",
                "source": f"{folder.name}/{image.name}",
                "fact_status": "待核对",
            }
            assets.append(image_asset)

        post = existing_posts.get(post_id) or {
            "id": post_id,
            "case_id": post_id,
            "title": folder.name[4:],
            "tags": tags,
            "text_asset": text_id,
            "media_assets": media_ids,
            "review_status": "待审核",
            "scheduled_at": "",
            "visibility": "exclude",
            "targets": [{"type": "tag", "name": "不给看"}],
        }
        if post["text_asset"] != text_id or post["media_assets"] != media_ids:
            raise ValueError(f"现有帖子引用与原目录不一致：{post_id}")
        if number in FACT_CONFLICTS:
            post["review_status"] = "事实冲突待核对"
            post["review_note"] = FACT_CONFLICTS[number]
        posts.append(post)
        rows.append((post_id, post["title"], len(images), post["review_status"], "、".join(post["tags"])))

    if set(existing_assets) - {asset["id"] for asset in assets}:
        raise ValueError("现有素材含本批以外的 ID，停止覆盖配置")
    if set(existing_posts) - {post["id"] for post in posts}:
        raise ValueError("现有帖子含本批以外的 ID，停止覆盖配置")
    catalog["source_root"] = str(SOURCE)
    catalog["assets"] = assets
    posts_config["posts"] = posts
    save("标签词表.json", vocabulary)
    save("素材目录.json", catalog)
    save("帖子配置.json", posts_config)

    lines = [
        "# 20 篇迁移与核对清单", "", "原 OneDrive 目录仅作读取；素材已复制到本机。图片与原文件逐一按 SHA-256 校验。", "",
        "| 帖子 | 来源主题 | 图片 | 审核状态 | 内容标签 |", "| --- | --- | ---: | --- | --- |",
    ]
    lines += [f"| {pid} | {title} | {count} | {status} | {tags} |" for pid, title, count, status, tags in rows]
    lines += ["", "## 出分图与文案冲突", ""]
    lines += [f"- P{number:03d}：{issue}" for number, issue in FACT_CONFLICTS.items()]
    lines += ["", "以上 3 篇只能作为待核对草稿，修正正文或图片、重新确认真实凭证前不能标为已审核。其余案例的成绩图与文案可见数字一致，但真实性、学员授权及实际发送效果仍未完成核对。", ""]
    (CONFIG / "迁移核对清单.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"已复制并校验：{len(posts)} 篇、{len(assets)} 个素材（其中 {len(assets)-len(posts)} 张图片）")
    print("出分冲突：P010、P014、P020；保留为事实冲突待核对。")


if __name__ == "__main__":
    main()
