"""按小号实测手写的界面；坐标是窗口内偏移，文字全部虚构。

不模拟缩略图、单选项 selected、列表 checked；这些信号真实驱动读不到。
"""

from .driver import Element, Rect


CANARY = "虚构动态_隐私金丝雀_勿输出"
DEFAULT_TAG = "虚构测试标签"
# 类型、标题、初始几何；弹窗每次生成新 id。
WINDOWS = {
    "main": ("微信", Rect(520, 711, 880, 640)),
    "moments": ("朋友圈", Rect(740, 971, 440, 560)),
    "file_dialog": ("选择文件", Rect(2576, 332, 608, 415)),
    "visibility": ("wechat", Rect(754, 1007, 410, 485)),
    "confirm": ("wechat", Rect(795, 1151, 330, 199)),
    "picker": ("微信不给谁看", Rect(1053, 944, 770, 610)),
}


CLIP_IMAGES = 7       # 实测：9 张图时编辑页卡片放不下，「谁可以看」一行被挤到操作条下方
CLIP_EXTRA = 150      # 被挤出的距离；每滚一行上移 SCROLL_STEP，直到回到原位
SCROLL_STEP = 35


def elements(screen, bounds, *, editor=False, text="", file_text="",
             visibility="公开", tag=None, search="", rows=1,
             picker_mode="不给谁看", tab="标签", image_count=1,
             duplicate_publish=True, thumbnails_hidden=True,
             scroll_offset=0, clip_row=True):
    """每次生成新快照，不向流程暴露可点击句柄。"""
    result = []

    def add(role, name, depth, x, y, w, h, description="", value=None):
        result.append(Element(role, name, description, depth,
                              Rect(bounds.x + x, bounds.y + y, w, h), True, value))

    if screen == "main":
        add("push button", "朋友圈", 5, 20, 200, 40, 40)
    elif screen == "moments":
        if not editor or duplicate_publish:
            add("push button", "发表", 5, bounds.w - 60, 15, 40, 40)
        add("list item", CANARY, 7, 15, 85, bounds.w - 30, 60)
        if editor:
            # 正文很长时可见范围那一行仍在树里，但可跑到窗口外。
            text_height = max(100, len(text) if len(text) > 1000 else 100)
            add("text", "", 13, 40, 100, bounds.w - 80, text_height, value=text)
            grid_height = 96 + 100 * ((min(image_count, 8)) // 3)
            add("list", "", 11, 40, 100 + text_height, bounds.w - 80, grid_height)
            if not thumbnails_hidden:
                for n in range(image_count):
                    add("list item", "虚构缩略图", 12, 40 + n % 3 * 70,
                        100 + text_height + n // 3 * 100, 60, 60)
            label = f"{visibility} - 标签: {tag} " if tag else "谁可以看  "
            clip = (max(0, CLIP_EXTRA - scroll_offset)
                    if clip_row and image_count >= CLIP_IMAGES else 0)
            add("push button", label, 10, 40, 110 + text_height + grid_height + clip,
                bounds.w - 80, 72 if tag else 54, "" if tag else visibility)
            add("push button", "发表", 8, 103, bounds.h - 104, 112, 30)
            add("push button", "取消", 8, 223, bounds.h - 104, 112, 30)
    elif screen == "file_dialog":
        add("text", "文件名称：", 1, 100, 320, 350, 25, value=file_text)
        add("push button", "打开", 2, 475, 320, 100, 30)
        add("push button", "取消", 2, 475, 360, 100, 30)
    elif screen == "visibility":
        for n, (name, desc) in enumerate((("公开", "所有朋友可见"),
                                         ("私密", "仅自己可见"),
                                         ("谁可以看", "选中的标签或朋友可见"),
                                         ("不给谁看", "选中的标签或朋友不可见"))):
            add("radio button", name, 2, 57, 102 + n * 62, 296, 62, desc)
        add("push button", "", 4, 313, 243, 24, 24)
        add("push button", "", 4, 313, 305, 24, 24)
        add("push button", "确定", 2, 89, 398, 112, 30)
        add("push button", "取消", 2, 209, 398, 112, 30)
    elif screen == "confirm":
        add("push button", "保留", 4, 45, 135, 112, 30)
        add("push button", "不保留", 4, 175, 135, 112, 30)
    elif screen == "picker":
        # AT-SPI 补盲区后的角色，标签页当前选中，不额外模拟选中状态。
        add("push button", "朋友" if tab == "标签" else "标签", 4,
            185 if tab == "标签" else 89, 45, 96, 20)
        add("text", "搜索", 4, 75, 84, 240, 22, value=search)
        add("list", "选择联系人", 3, 25, 117, 320, 468)
        for n in range(rows):
            name = search or DEFAULT_TAG
            add("check box", f" {name} {n + 1}人、虚构成员", 4,
                25, 117 + n * 58, 320, 58)
        add("push button", "完成", 3, 421, 531, 112, 30)
        add("push button", "取消", 3, 557, 531, 112, 30)
        add("label", picker_mode, 3, 345, 60, 300, 30)
    else:
        raise ValueError("假界面类型无效")
    return result
