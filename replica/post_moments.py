"""微信 4.1.13.65 朋友圈图文发布命令：默认停在编辑页预览。"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

import pyautogui
import uiautomation as auto
import win32gui

from wechatauto.uia_driver import WeChatUIA


def find(root, predicate, max_depth=22):
    """只从已确认的微信窗口向下查找，不扫描整个桌面。"""
    queue = [(root, 0)]
    while queue:
        node, depth = queue.pop(0)
        if predicate(node):
            return node
        if depth < max_depth:
            queue.extend((child, depth + 1) for child in node.GetChildren())
    return None


def find_all(root, predicate, max_depth=22):
    result = []
    queue = [(root, 0)]
    while queue:
        node, depth = queue.pop(0)
        if predicate(node):
            result.append(node)
        if depth < max_depth:
            queue.extend((child, depth + 1) for child in node.GetChildren())
    return result


def wait_for(getter, label, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = getter()
        if result is not None:
            return result
        time.sleep(0.25)
    raise RuntimeError(f"未找到{label}；界面可能尚未加载或微信版本已变化")


def target_rows(picker, kind, name):
    """按完整标签名定位结果行，允许 Name 后面附带成员摘要。"""
    row_class = "mmui::SPSelectionContactRow" if kind == "friend" else "mmui::SPSelectionBaseRow"
    rows = find_all(picker, lambda c: c.ClassName == row_class)
    matched = []
    for row in rows:
        label_matches = re.match(rf"^{re.escape(name)}(?:\s|$)", row.Name.strip()) or any(
            child.Name.strip() == name
            for child in find_all(row, lambda c: c.ClassName == "mmui::XTextView", max_depth=5)
        )
        if label_matches:
            matched.append(row)
    if matched:
        return matched
    # 某些微信版本把结果暴露为独立复选框，而不是可切换的结果行。
    return find_all(
        picker, lambda c: c.ControlTypeName == "CheckBoxControl" and c.Name.strip() == name
    )


def target_selected(row):
    """优先读 UIA 勾选状态；新版未暴露时核对结果行左侧绿色勾选点。"""
    toggle = row.GetTogglePattern()
    if toggle is not None:
        return toggle.ToggleState == 1
    if row.ControlTypeName != "CheckBoxControl" or row.IsOffscreen:
        return None
    rect = row.BoundingRectangle
    if rect.right <= rect.left or rect.bottom <= rect.top:
        return None
    x = rect.left + round((rect.right - rect.left) * 0.1)
    y = (rect.top + rect.bottom) // 2
    color = pyautogui.screenshot().getpixel((x, y))[:3]
    red, green, blue = color
    if green > red + 60 and green > blue + 20:
        return True
    if max(color) - min(color) < 25 and min(color) > 180:
        return False
    return None


def get_window():
    driver = WeChatUIA(timeout=5, search_timeout=0.5)
    handles = driver._wechat_hwnds()
    candidates = [(hwnd, driver._anchor(hwnd)) for hwnd in handles]
    main = [(hwnd, root) for hwnd, root in candidates if root.ClassName == "mmui::MainWindow"]
    if len(main) == 1:
        hwnd, root = main[0]
    else:
        cold = [(hwnd, root) for hwnd, root in candidates if root.ClassName == "Qt51514QWindowIcon"]
        if len(cold) != 1:
            raise RuntimeError(f"预期一个已登录的微信主窗口，实际找到 {len(main)} 个可访问窗口")
        hwnd, root = cold[0]
    if root.ClassName != "mmui::MainWindow":
        if not driver._hot_activate_accessibility(hwnd, verify=True, max_candidates=4):
            raise RuntimeError("无法恢复微信 UIA 控件树")
        root = driver._anchor(hwnd)
    if root.ClassName != "mmui::MainWindow":
        raise RuntimeError(f"微信控件树仍不可用：{root.ClassName}")
    driver._activate(root)
    return driver, hwnd, root


def get_panel(root):
    return find(root, lambda c: c.ClassName == "mmui::SnsPublishPanel")


def visible_control(root, class_name, name=None):
    """忽略切页后仍留在 UIA 树中的隐藏控件。"""
    def matches(control):
        if control.ClassName != class_name or (name is not None and control.Name != name):
            return False
        rect = control.BoundingRectangle
        return (not control.IsOffscreen and control.IsEnabled
                and rect.right > rect.left and rect.bottom > rect.top)
    return find(root, matches)


def enter_moments(root):
    """等待入口稳定后点击；仅在入口仍可见时重试，避免加载中盲点。"""
    def ready():
        timeline = visible_control(root, "mmui::TimeLineListView")
        toolbar = visible_control(root, "mmui::SNSWindowToolBar")
        return timeline if timeline is not None and toolbar is not None else None

    if ready() is not None:
        return
    discover = visible_control(root, "mmui::XTabBarItem", "发现")
    if discover is None:
        raise RuntimeError("未找到可见的“发现”选项卡")
    discover.Click()
    # 页面切换时节点可能先出现、位置随后改变，连续三次位置一致才点击。
    deadline = time.monotonic() + 30
    last_rect = None
    stable = 0
    clicks = 0
    last_click = 0
    while time.monotonic() < deadline:
        if ready() is not None:
            return
        if get_panel(root) is not None:
            raise RuntimeError("导航期间出现朋友圈编辑页；请先处理当前草稿")
        entry = visible_control(root, "mmui::ExtensionDiscoverContentCell", "朋友圈")
        if entry is None:
            last_rect, stable = None, 0
        else:
            rect = entry.BoundingRectangle
            current = (rect.left, rect.top, rect.right, rect.bottom)
            stable = stable + 1 if current == last_rect else 1
            last_rect = current
            if stable >= 3 and clicks < 3 and time.monotonic() - last_click >= 3:
                # 每轮重新查找入口，不复用切换前的控件或坐标。
                entry.Click()
                clicks += 1
                last_click = time.monotonic()
                stable = 0
        time.sleep(0.3)
    if clicks == 0:
        raise RuntimeError("切换发现后，朋友圈入口未稳定显示；尚未选图或发表")
    raise RuntimeError(
        f"朋友圈导航未完成（入口已尝试 {clicks} 次），时间线及工具栏未就绪；"
        "尚未选图或发表。请核对微信是否停在加载页。")


def file_dialog():
    windows = []
    def collect(hwnd, _):
        if (win32gui.IsWindowVisible(hwnd)
                and win32gui.GetClassName(hwnd) == "#32770"
                and win32gui.GetWindowText(hwnd) == "选择文件"):
            windows.append(hwnd)
        return True
    win32gui.EnumWindows(collect, None)
    if len(windows) == 1:
        return auto.ControlFromHandle(windows[0])
    return None


def choose_images(paths, root):
    toolbar = find(root, lambda c: c.ClassName == "mmui::SNSWindowToolBar")
    if toolbar is None:
        raise RuntimeError("未找到朋友圈工具栏")
    camera = find(toolbar, lambda c: c.ClassName == "mmui::XTabBarItem"
                  and c.Name == "发表" and c.ControlTypeName == "ButtonControl")
    if camera is None:
        raise RuntimeError("未找到朋友圈右上角的发表入口")
    camera.Click()
    dialog = wait_for(file_dialog, "系统选图框")
    edit = find(dialog, lambda c: c.ControlTypeName == "EditControl"
                and c.AutomationId == "1148", max_depth=16)
    open_button = find(dialog, lambda c: c.ControlTypeName == "SplitButtonControl"
                       and c.AutomationId == "1", max_depth=16)
    if edit is None or open_button is None:
        raise RuntimeError("系统选图框的文件名或打开按钮不可用")
    value = str(paths[0]) if len(paths) == 1 else " ".join(f'"{p}"' for p in paths)
    pattern = edit.GetValuePattern()
    if pattern is None or pattern.IsReadOnly:
        raise RuntimeError("系统选图框文件名不可填写")
    pattern.SetValue(value)
    if pattern.Value != value:
        raise RuntimeError("选图框文件名写入后校验失败")
    open_button.Click()
    return wait_for(lambda: get_panel(root), "朋友圈图文编辑页", timeout=12)


def set_text(panel, text):
    editor = find(panel, lambda c: c.ClassName == "mmui::XValidatorTextEdit"
                  and c.ControlTypeName == "EditControl")
    if editor is None:
        raise RuntimeError("未找到朋友圈正文框")
    pattern = editor.GetValuePattern()
    if pattern is None or pattern.IsReadOnly:
        raise RuntimeError("朋友圈正文框不可填写")
    pattern.SetValue(text)
    if pattern.Value != text:
        raise RuntimeError("朋友圈正文写入后校验失败")


VISIBILITY_NAMES = {"public": "公开", "private": "私密",
                    "include": "谁可以看", "exclude": "不给谁看"}


def visibility_label(panel):
    view = find(panel, lambda c: c.ClassName == "mmui::PublishPrivacyView")
    if view is None:
        raise RuntimeError("未找到谁可以看设置")
    labels = [c.Name for c in find_all(view, lambda c: c.ClassName == "mmui::XTextView")]
    for label in ("公开", "私密", "不给谁看"):
        if label in labels:
            return label
    return "谁可以看" if "谁可以看" in labels else None


def reveal_privacy_view(panel):
    """把“谁可以看”滚进编辑区，避免固定的发表栏挡住点击中心。"""
    view = find(panel, lambda c: c.ClassName == "mmui::PublishPrivacyView")
    if view is None:
        raise RuntimeError("未找到谁可以看设置")
    area = view.GetParentControl()
    while area is not None and area.ClassName != "QFScrollArea":
        area = area.GetParentControl()
    if area is None:
        raise RuntimeError("未找到朋友圈编辑区滚动容器")
    for _ in range(5):
        view_rect = view.BoundingRectangle
        area_rect = area.BoundingRectangle
        center_y = (view_rect.top + view_rect.bottom) // 2
        if area_rect.top + 10 <= center_y <= area_rect.bottom - 10:
            return view
        if center_y > area_rect.bottom - 10:
            area.WheelDown(wheelTimes=2)
        else:
            area.WheelUp(wheelTimes=2)
        view = find(panel, lambda c: c.ClassName == "mmui::PublishPrivacyView")
        if view is None:
            raise RuntimeError("滚动后丢失谁可以看设置")
    raise RuntimeError("谁可以看设置被编辑页固定按钮遮挡，无法安全点击")


def set_visibility(panel, mode, targets):
    view = reveal_privacy_view(panel)
    view.Click()
    choice = wait_for(lambda: find(panel, lambda c: c.ClassName == "mmui::PublishPrivacySelection"
                   and c.Name == VISIBILITY_NAMES[mode]), "可见范围选项")
    choice.Click()
    if mode in ("include", "exclude"):
        picker = wait_for(lambda: find(panel, lambda c: c.ClassName == "mmui::SessionPickerWindow"),
                          "朋友和标签选择器")
        for kind, name in targets:
            tab_name = "朋友" if kind == "friend" else "标签"
            tab = find(picker, lambda c: c.ClassName == "mmui::XButton" and c.Name == tab_name)
            search = find(picker, lambda c: c.ClassName == "mmui::XValidatorTextEdit"
                          and c.ControlTypeName == "EditControl" and c.Name == "搜索")
            if tab is None or search is None:
                raise RuntimeError("朋友/标签选择器缺少选项卡或搜索框")
            tab.Click()
            value = search.GetValuePattern()
            if value is None or value.IsReadOnly:
                raise RuntimeError("朋友/标签搜索框不可填写")
            value.SetValue(name)
            matches = wait_for(lambda: target_rows(picker, kind, name) or None,
                               f"{tab_name}“{name}”", timeout=6)
            if len(matches) != 1:
                raise RuntimeError(f"{tab_name}“{name}”匹配到 {len(matches)} 项，停止发布")
            row = matches[0]
            selected = target_selected(row)
            if selected is None:
                raise RuntimeError(f"无法核对{tab_name}“{name}”的勾选状态，停止发布")
            if not selected:
                row.Click()
            if wait_for(lambda: True if target_selected(row) else None,
                        f"{tab_name}“{name}”勾选状态", timeout=3) is not True:
                raise RuntimeError(f"{tab_name}“{name}”勾选后校验失败")
        finish = find(picker, lambda c: c.ClassName in ("mmui::XOutlineButton", "mmui::XButton")
                      and c.AutomationId == "confirm_btn" and c.Name == "完成")
        if finish is None:
            raise RuntimeError("朋友/标签选择器缺少完成按钮")
        finish.Click()
    confirm = wait_for(lambda: find(panel, lambda c: c.ClassName == "mmui::XOutlineButton"
                       and c.Name == "确定"), "可见范围确定按钮")
    confirm.Click()
    current = wait_for(lambda: visibility_label(panel) if visibility_label(panel)
                       == VISIBILITY_NAMES[mode] else None, "可见范围回显", timeout=4)
    if current != VISIBILITY_NAMES[mode]:
        raise RuntimeError("可见范围校验失败")


def inspect(panel, expected_text=None, expected_images=None, expected_visibility=None):
    editor = find(panel, lambda c: c.ClassName == "mmui::XValidatorTextEdit"
                  and c.ControlTypeName == "EditControl")
    publish = find(panel, lambda c: c.ClassName == "mmui::XOutlineButton"
                   and c.Name == "发表" and c.ControlTypeName == "ButtonControl")
    if editor is None or publish is None:
        raise RuntimeError("正文框或编辑页内的发表按钮不可见")
    pattern = editor.GetValuePattern()
    value = pattern.Value if pattern else ""
    images = find_all(panel, lambda c: c.ClassName == "mmui::PublishImageGridCell")
    result = {"editor_open": True, "image_count": len(images),
              "text_length": len(value), "publish_button_ready": True,
              "visibility": visibility_label(panel)}
    if expected_text is not None:
        result["text_matches"] = value == expected_text
    if expected_images is not None:
        result["image_count_matches"] = len(images) == expected_images
    if expected_visibility is not None:
        result["visibility_matches"] = result["visibility"] == VISIBILITY_NAMES[expected_visibility]
    return result, publish


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    text_input = parser.add_mutually_exclusive_group()
    text_input.add_argument("--text", help="朋友圈正文")
    text_input.add_argument("--text-file", type=Path, help="UTF-8 正文文件，适合多行文案")
    parser.add_argument("--media", nargs="+", type=Path, help="1–9 张 PNG/JPG/BMP 图片")
    parser.add_argument("--publish", action="store_true", help="核对通过后点击最终发表；默认只预览")
    parser.add_argument("--visibility", choices=VISIBILITY_NAMES, default="public",
                        help="谁可以看：public/private/include/exclude")
    parser.add_argument("--target", action="append", default=[],
                        help="指定可见对象，可重复，例如 friend:张三 或 tag:同学")
    parser.add_argument("--require-empty-editor", action="store_true",
                        help="已有朋友圈草稿时直接失败；定时任务使用")
    parser.add_argument("--inspect-open-editor", action="store_true", help="只检查当前已打开的编辑页")
    args = parser.parse_args()

    if args.inspect_open_editor and args.publish:
        parser.error("--inspect-open-editor 不能与 --publish 同用")
    if args.visibility in ("include", "exclude") and not args.target:
        parser.error("指定可见/不给谁看需要至少一个 --target")
    if args.visibility in ("public", "private") and args.target:
        parser.error("公开/私密不接受 --target")
    targets = []
    for value in args.target:
        kind, sep, name = value.partition(":")
        if not sep or kind not in ("friend", "tag") or not name.strip():
            parser.error("--target 格式应为 friend:名称 或 tag:名称")
        targets.append((kind, name.strip()))
    if not args.inspect_open_editor and (not args.media or (args.text is None and args.text_file is None)):
        parser.error("创建图文需要 --media 和 --text/--text-file")
    text = args.text_file.read_text(encoding="utf-8") if args.text_file else args.text
    if not args.inspect_open_editor and not text.strip():
        parser.error("正文不能留空")
    paths = []
    if args.media:
        if not 1 <= len(args.media) <= 9:
            parser.error("图片数量必须为 1–9 张")
        paths = [p.expanduser().resolve(strict=True) for p in args.media]
        if any(not p.is_file() or p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".bmp") for p in paths):
            parser.error("--media 只接受存在的 PNG/JPG/BMP 文件")

    _, _, root = get_window()
    panel = get_panel(root)
    if args.inspect_open_editor:
        if panel is None:
            raise RuntimeError("当前没有打开朋友圈编辑页")
    else:
        if panel is not None:
            if args.require_empty_editor or not args.publish:
                raise RuntimeError("已有朋友圈编辑页打开；请先处理当前草稿，脚本不会覆盖它")
            # 预览后再次运行 --publish：只核对当前内容，不覆盖已有草稿。
        else:
            enter_moments(root)
            panel = choose_images(paths, root)
            set_text(panel, text)
            set_visibility(panel, args.visibility, targets)
    result, publish = inspect(panel, text, len(paths) if paths else None, args.visibility)
    if text is not None and not result["text_matches"]:
        raise RuntimeError("正文校验失败；未点击发表")
    if paths and not result["image_count_matches"]:
        raise RuntimeError("图片数量校验失败；未点击发表")
    if not result["visibility_matches"]:
        raise RuntimeError("可见范围校验失败；未点击发表")
    if args.publish:
        publish.Click()
        wait_for(lambda: True if get_panel(root) is None else None, "发表完成状态", timeout=12)
        result["published"] = True
    else:
        result["published"] = False
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    from wechat_desktop_lock import desktop_lock
    with desktop_lock():
        main()
