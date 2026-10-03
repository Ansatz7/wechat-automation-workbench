"""从带标签的本机素材库生成朋友圈发布台导入文件。"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "配置"
EXPORTS = ROOT / "导出"
VISIBILITIES = {"public", "private", "include", "exclude"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp"}
CHINA = timezone(timedelta(hours=8))


def load_json(name: str) -> dict:
    with (CONFIG / name).open("r", encoding="utf-8-sig") as file:
        return json.load(file)


def local_file(relative: str) -> Path:
    path = (ROOT / relative).resolve()
    if not path.is_relative_to(ROOT) or not path.is_file():
        raise ValueError(f"素材路径不存在或越界：{relative}")
    return path


def validate_catalog() -> tuple[dict, list[dict]]:
    catalog = load_json("素材目录.json")
    posts = load_json("帖子配置.json").get("posts", [])
    vocabulary = load_json("标签词表.json")
    allowed_tags = set().union(
        vocabulary["content_types"], vocabulary["topics"], vocabulary["media_types"]
    )
    assets = {}
    for asset in catalog.get("assets", []):
        asset_id = asset["id"]
        if asset_id in assets:
            raise ValueError(f"重复素材 ID：{asset_id}")
        path = local_file(asset["path"])
        if asset["kind"] == "image" and path.suffix.lower() not in IMAGE_SUFFIXES:
            raise ValueError(f"图片格式不支持：{asset_id}")
        if asset["kind"] == "text" and path.suffix.lower() != ".txt":
            raise ValueError(f"文案需要 .txt：{asset_id}")
        if asset["reuse_scope"] not in vocabulary["reuse_scopes"]:
            raise ValueError(f"复用范围不在词表中：{asset_id}")
        unknown = set(asset.get("tags", [])) - allowed_tags
        if unknown:
            raise ValueError(f"素材 {asset_id} 有未登记标签：{sorted(unknown)}")
        assets[asset_id] = asset
    seen_posts = set()
    for post in posts:
        post_id = post["id"]
        if post_id in seen_posts:
            raise ValueError(f"重复帖子 ID：{post_id}")
        seen_posts.add(post_id)
        unknown = set(post.get("tags", [])) - allowed_tags
        if unknown:
            raise ValueError(f"帖子 {post_id} 有未登记标签：{sorted(unknown)}")
        text_id = post["text_asset"]
        media_ids = post["media_assets"]
        if text_id not in assets or assets[text_id]["kind"] != "text":
            raise ValueError(f"帖子 {post_id} 文案引用无效：{text_id}")
        if not 1 <= len(media_ids) <= 9 or len(set(media_ids)) != len(media_ids):
            raise ValueError(f"帖子 {post_id} 需要 1–9 张不重复图片")
        for media_id in media_ids:
            if media_id not in assets or assets[media_id]["kind"] != "image":
                raise ValueError(f"帖子 {post_id} 图片引用无效：{media_id}")
        for asset_id in [text_id, *media_ids]:
            asset = assets[asset_id]
            scope = asset["reuse_scope"]
            if scope == "仅同一案例" and asset.get("case_id") != post.get("case_id"):
                raise ValueError(f"帖子 {post_id} 跨案例使用了素材：{asset_id}")
            if scope in {"改写参考", "仅供参考"} and asset.get("owner_post_id") != post_id:
                raise ValueError(f"帖子 {post_id} 直接复用了参考素材：{asset_id}")
    return assets, posts


def find_assets(assets: dict, tag: str) -> None:
    matches = [asset for asset in assets.values() if tag in asset["tags"]]
    for asset in matches:
        print(f"{asset['id']}  {asset['reuse_scope']}  {asset['path']}")
    print(f"共 {len(matches)} 个素材")


def build(mode: str, assets: dict, posts: list[dict]) -> Path:
    result = []
    for post in posts:
        related = [assets[post["text_asset"]]] + [assets[item] for item in post["media_assets"]]
        body = local_file(related[0]["path"]).read_bytes().decode("utf-8-sig").strip()
        if not body:
            raise ValueError(f"帖子 {post['id']} 正文为空")
        media = [str(local_file(asset["path"])) for asset in related[1:]]
        if mode == "ready":
            if post["review_status"] != "已审核":
                raise ValueError(f"帖子 {post['id']} 尚未审核")
            if any(asset.get("fact_status") == "待核对" for asset in related):
                raise ValueError(f"帖子 {post['id']} 仍有事实或图片待核对")
            visibility = post.get("visibility", "")
            if visibility not in VISIBILITIES:
                raise ValueError(f"帖子 {post['id']} 尚未明确可见范围")
            scheduled = post.get("scheduled_at", "")
            if not scheduled:
                raise ValueError(f"帖子 {post['id']} 尚未设置发布时间")
            try:
                moment = datetime.fromisoformat(scheduled)
            except ValueError as error:
                raise ValueError(f"帖子 {post['id']} 发布时间格式错误") from error
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=CHINA)
            if moment <= datetime.now(CHINA):
                raise ValueError(f"帖子 {post['id']} 发布时间已过")
            title = post["title"]
        else:
            # 未确认可见范围时退到私密；已明确指定的范围可作为未排期草稿审查。
            selected = post.get("visibility", "")
            visibility = selected if selected in VISIBILITIES else "private"
            scheduled = post.get("scheduled_at", "") if mode == "plan" else ""
            if mode == "plan":
                if not scheduled:
                    raise ValueError(f"帖子 {post['id']} 尚未设置预览时间")
                try:
                    moment = datetime.fromisoformat(scheduled)
                except ValueError as error:
                    raise ValueError(f"帖子 {post['id']} 预览时间格式错误") from error
                if moment.tzinfo is None:
                    moment = moment.replace(tzinfo=CHINA)
                if moment <= datetime.now(CHINA):
                    raise ValueError(f"帖子 {post['id']} 预览时间已过")
            status = post.get("review_status")
            if status == "事实冲突待核对":
                marker = "事实冲突"
            elif status == "已执行待核对":
                marker = "已执行待核对·勿重发"
            else:
                marker = "待审核"
            title = f"[{marker}·{'排期预览' if mode == 'plan' else '未排期'}] {post['title']}"
        targets = post.get("targets", []) if visibility in {"include", "exclude"} else []
        if visibility in {"include", "exclude"} and not targets:
            raise ValueError(f"帖子 {post['id']} 缺少指定可见对象")
        if visibility in {"public", "private"} and targets:
            raise ValueError(f"帖子 {post['id']} 公开/私密不应设置对象")
        result.append({
            "title": title,
            "text": body,
            "media": media,
            "scheduled_at": scheduled,
            "visibility": visibility,
            "targets": targets,
        })
    if not result:
        raise ValueError("没有可导出的帖子")
    EXPORTS.mkdir(exist_ok=True)
    filename = {"review": "试导入_待审核未排期.json", "plan": "排期预览_待审核.json", "ready": "待导入_已审核.json"}[mode]
    output = EXPORTS / filename
    output.write_text(json.dumps({"version": 1, "posts": result}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description="检查标签素材并生成朋友圈发布台导入 JSON")
    parser.add_argument("--mode", choices=("review", "plan", "ready"), default="review")
    parser.add_argument("--find", metavar="标签", help="按标签查找素材，不生成导入文件")
    parser.add_argument("--post", action="append", metavar="帖子ID", help="只导出指定帖子，可重复填写")
    parser.add_argument("--tag", metavar="标签", help="只导出带此标签的帖子")
    parser.add_argument("--include-executed", action="store_true", help="审查或排期预览包含已有执行记录的帖子，标题会标明勿重发")
    args = parser.parse_args()
    try:
        assets, posts = validate_catalog()
        if args.find:
            find_assets(assets, args.find)
            return
        if args.include_executed and args.mode == "ready":
            raise ValueError("已执行帖子只能导入审查或排期预览")
        if not args.include_executed:
            posts = [post for post in posts if post.get("review_status") != "已执行待核对"]
        if args.post:
            unknown = set(args.post) - {post["id"] for post in posts}
            if unknown:
                raise ValueError(f"帖子 ID 不存在：{sorted(unknown)}")
            posts = [post for post in posts if post["id"] in args.post]
        if args.tag:
            posts = [post for post in posts if args.tag in post["tags"]]
        output = build(args.mode, assets, posts)
    except ValueError as error:
        parser.error(str(error))
    print(f"检查通过：{len(posts)} 篇帖子、{len(assets)} 个素材")
    print(f"导入文件：{output}")
    if args.mode == "review":
        print("审查模式：全部未排期；已明确的可见范围原样保留，未明确的设为私密草稿。")
    elif args.mode == "plan":
        print("排期预览：保留配置时间与审核提示；导入后需在发布台暂停，审核前不要启动定时发送。")


if __name__ == "__main__":
    main()
