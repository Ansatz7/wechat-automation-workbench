# 给图文文案 AI 的导出要求

当文案和图片顺序已经确认，让 AI 按下面要求导出。可以把本文件全文交给它。

> 请把确认好的多篇朋友圈图文导出为一个合法 JSON 文件，不要改写已经确认的正文，不要虚构图片路径、时间或可见对象。顶层是 `{"version":1,"posts":[...]}`。每篇含 `title`（仅管理用）、`text`（朋友圈正文）、`media`（本机图片路径数组，按发布顺序排列，1–9 张）、`scheduled_at`（北京时间 `YYYY-MM-DDTHH:MM`；未确认留空）、`visibility`（`public`、`private`、`include` 或 `exclude`）、`targets`（仅后两种填写）。缺少的信息留空，不要猜测。只输出 JSON，不加解释文字。

示例：

```json
{
  "version": 1,
  "posts": [
    {
      "title": "雅思听力学习反馈",
      "text": "第一段正文\n第二段正文",
      "media": [
        "C:\\内容素材\\听力反馈\\01.png",
        "C:\\内容素材\\听力反馈\\02.png"
      ],
      "scheduled_at": "2026-09-25T09:30",
      "visibility": "public",
      "targets": []
    },
    {
      "title": "仅自己可见的草稿",
      "text": "待核对正文",
      "media": ["C:\\内容素材\\草稿\\01.jpg"],
      "scheduled_at": "",
      "visibility": "private",
      "targets": []
    }
  ]
}
```

若按标签或朋友指定可见：

```json
"visibility": "include",
"targets": [
  {"type": "tag", "name": "同学"},
  {"type": "friend", "name": "张三"}
]
```

`exclude` 使用同样的 `targets` 结构，含义是「不给这些朋友或标签看」。名字必须与微信选择器显示的名字完全一致，不能用模糊称呼。一个 Markdown 文件也可以导入，只需在文中放一个包含上述完整数据的 `json` 代码块。
