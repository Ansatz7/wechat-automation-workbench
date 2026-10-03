# 朋友圈发布台交接记录

更新时间：2026-09-23 16:54（北京时间）。本文件记录当前 Windows 本机实现与验证状态，后续接手时先读取本文件和 [`moments_panel/README.md`](moments_panel/README.md)。

## 当前状态

- 项目目录：`C:\Users\linyi\Desktop\weichat_auto_win\replica`；上游基线提交为 `ad8035d0673d6e51debf6102c1010d56b6be78ce`。
- 本地面板：`http://127.0.0.1:17865/`，只监听 `127.0.0.1`。记录时服务正在运行、微信进程存在、定时开关关闭。
- 队列：1 条“已执行”，0 条待发送、草稿、发送中或需核对。测试图文“记录今天的小美好”（任务 ID `f491ca40399c4f379c3c174597f62dbe`）为私密可见；面板在 2026-09-23 16:44:53 记录了“已发布”。这个状态表示脚本点击“发表”并观察到编辑页关闭；微信服务端最终展示仍应以微信客户端为准。
- 新增实现尚未提交 Git：`post_moments.py`、`moments_panel/`、`start_moments_panel.cmd`、本交接文件均为未跟踪文件。队列数据库位于 `moments_panel/data/queue.sqlite3`，被局部 `.gitignore` 忽略；迁移或备份时需单独保留数据库与图片。

## 启动和使用

双击仓库根目录的 `start_moments_panel.cmd`，或在 PowerShell 中执行：

```powershell
Set-Location 'C:\Users\linyi\Desktop\weichat_auto_win\replica'
& '..\.venv\Scripts\python.exe' -m moments_panel.server
```

命令窗口必须保持打开。启动后打开 `http://127.0.0.1:17865/`。每次启动时定时发送默认关闭，需在网页右上角手动开启；“立即发送”不受定时开关影响。微信需已登录，Windows 桌面需解锁并可见。若端口被占用，先检查是否已有面板进程在运行。端口 `8765` 在本机被系统预留，所以默认使用 `17865`。

虚拟环境位于项目上级目录 `.venv`，已经执行过 `pip install -e .` 安装项目依赖；若迁移到新电脑，需重新创建虚拟环境并安装依赖。

## 已实现的流程

- `moments_panel/formats.py`：导入 `.json` 或含一个 `json` 代码块的 `.md`；统一解析正文、1–9 张本地图片路径、北京时间和可见范围。缺正文、图片或定时时间的内容可保留为草稿。格式及给文案 AI 的提示见 [`moments_panel/AI_IMPORT_FORMAT.md`](moments_panel/AI_IMPORT_FORMAT.md)。
- `moments_panel/static/`：单页 Web 面板，支持导入预览、队列筛选、卡片内编辑、暂停/恢复、移除及卡片内的“立即发送”二次确认。立即发送会真实发表，即使未填定时时间或顶部定时开关关闭。
- `moments_panel/store.py`：SQLite 持久化、去重、状态与事件记录。定时任务错过超过 5 分钟转“需核对”，不自动补发；发送失败不自动重试。重启时，未完成的 `running` 或 `immediate` 任务转“需核对”，避免重复发表。
- `moments_panel/server.py`：本机 HTTP 服务和单工作线程。立即发送请求优先处理；定时队列仅在开关开启时处理。发送时调用仓库根目录的 `post_moments.py --publish --require-empty-editor`，因此已有朋友圈编辑草稿会阻止自动发送。
- `post_moments.py`：基于 `wechatauto-replica` 的 `WeChatUIA` 控制微信 4.1.13.65。默认只打开图文编辑页预览；仅带 `--publish` 时点击最终“发表”。支持 `public`、`private`、`include`、`exclude` 及朋友/标签目标。进入朋友圈时等待时间线最多 20 秒；“谁可以看”被底部固定按钮遮挡时，会先滚动到可点击区域。

## 验证记录

- 浏览器实际走通过 JSON 导入、草稿编辑、队列卡片、立即发送确认的展开与取消；没有由代理代替用户点击真实发表。
- 在当前微信 4.1.13.65 中，完整“不发表预览”验证过选 1 张图片、写正文、切换为私密、回读正文/图片数量/可见范围均一致，测试草稿随后清理。
- 立即发送队列的 4 项单元测试通过：定时开关关闭仍处理立即请求、缺图拒绝发送、重启不自动执行未领取请求、准备文件失败转需核对。运行命令：`..\.venv\Scripts\python.exe -m unittest discover -s moments_panel/tests -v`。`compileall` 和 `node --check moments_panel/static/app.js` 也通过。
- 用户在 16:44 的真实立即发送使面板记录 `posted`；本次交接只核对本地任务状态，未独立检查朋友圈时间线的最终展示。

## 已知边界与后续接手

- 当前实现依赖微信 4.1.13.65 的 UIA 控件树与可见桌面；微信升级、换号或布局变化后需重新实测。之前出现过朋友圈白色加载页导致导航超时，属于微信页面未加载出来，脚本会停止并提示，不会在这种状态下发表。
- 公开与私密的图文编辑页已实测；`include` / `exclude` 的朋友或标签精确选择代码已接入，但尚未完成真实发布验证。目标必须与微信选择器显示的名称完全一致。
- 图片在 JSON/Markdown 中使用本机路径，导入文件不内嵌图片。移动图片或项目目录后，既有队列中的绝对路径可能失效；发送前会重新校验。
- 当前是随命令窗口运行的本机程序，不是 Windows 服务，也没有开机自启。消息自动化已在独立工作台接入，见 `MESSAGES_HANDOFF.md`。
- 排查失败时先看卡片错误信息与 `moments_panel/data/queue.sqlite3` 的 `events` 表；确认微信实际结果后再手动重排或立即发送，避免重复发布。
