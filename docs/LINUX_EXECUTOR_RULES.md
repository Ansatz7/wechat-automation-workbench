# Linux 朋友圈执行层：专属规则

适用范围：`replica/linux_exec/`、`replica/post_moments_linux.py`，以及任何操作 Linux 微信的工作。这些规则来自 `Ansatz7/linux-executor` 分支的 `AGENTS.md`，合入 `main` 时抽出，使 `main` 的 `AGENTS.md` 保持各模块通用。该分支继续保留自己的 `AGENTS.md`；其中的红线条款与本文件须保持一致，变更时两处同步并在提交里说明。本文件的"主线"状态表、"执行层契约"里的支持范围说明和测试数是合入时按实际代码更新的，分支里的旧文字可能滞后，以本文件和代码为准。

接手本模块先读 `docs/PROJECT_OVERVIEW.md` 和[模块入口 issue #3](https://github.com/Ansatz7/wechat-automation-workbench/issues/3)。词汇见 `CONTEXT.md`，重大决策见 `docs/adr/`，旧决策保留在 `docs/wayfinder/`，真实微信验收记录见 `docs/wayfinder/build/stage-log.md`。`docs/HANDOFF.md` 可能滞后，当前状态须核对模块入口、代码及最新验收记录。

## 主线

Linux 执行层让发布台把帖子发到 Linux 微信（先朋友圈，回复其后）。发布台的界面（`replica/moments_panel/`、`replica/message_panel/`）和素材库（`moments_library/`）保持复用；发布台后端已按 Linux 适配，见下。

| 模块 | 位置 | 状态 |
| --- | --- | --- |
| 朋友圈执行入口，契约同 `post_moments.py` | `replica/post_moments_linux.py` | 已实现；真实微信阶段 1–4 已验收（见 `docs/wayfinder/build/stage-log.md`） |
| 驱动接口、cua-driver 实现、假驱动 | `replica/linux_exec/` | 已实现 |
| 回复执行入口，契约同 `send_message.py` | 待设计 | 未开始；等客服模块（issue #4）定范围后再设计 |

- 执行层工作树（`Ansatz7/linux-executor`）只面向 Linux，不再考虑 Windows 兼容：发布台后端直接用 `post_moments_linux.py`（`moments_panel/server.py` 的 `POST_SCRIPT`），按 Linux 的实际情况改发布台（如用 `/proc` 判断微信是否运行）。
- Windows 执行层（`post_moments.py`、`send_message.py`、`wechat_desktop_lock.py`、`message_panel/driver.py`）保持原样，移植时以它为行为规范。`validate_text` 是跨平台的，替换驱动时保留。

## `linux-executor` 工作树是稀疏检出

Windows 遗留（`upstream/`、`verification/` 除测试图外、`replica/wechatauto/` 等）不在磁盘上，但仍在 git 历史里。缺失的文件不是被删除，`git status` 保持干净；保留 `git sparse-checkout` 现状，不要 `disable`。

## 执行层契约

- 参数：`--text-file`、`--media`（1–9 张）、`--visibility`（public/private/include/exclude）、`--target`（`friend:名` 或 `tag:名`，可重复）、`--require-empty-editor`、`--publish`。不带 `--publish` 即预览。
- **参数能解析不等于已实现**，`linux_exec/cli.py` 当前的实际支持范围：可见范围只有 `public`、`private`，以及 `exclude` 加**恰好一个** `tag:` 目标（里程碑 2，不给谁看）。`include`、`exclude` 带好友或多个目标、`public`/`private` 带 `--target`，一律以退出码 2 拒绝且不碰微信。图片只认 png / jpg / jpeg / bmp。
- 输出：最后一行 JSON，含 `published`、`text_matches`、`image_count_matches`、`visibility_matches`；发布台要四项全真才算成功。
- 失败：非零退出码，错误详情写在 stderr 最后一行。发布台超时 180 秒。
- 业务流程只通过驱动接口动作（找控件、点击、写文字、读文字、搬窗口、列窗口）操作微信，用假驱动做单元测试。
- 失败重试、排障 agent 的边界见 `docs/adr/0002-failure-retry-and-agent-troubleshooting.md`。

## 红线

- 最终发表只由带 `--publish` 的执行脚本点击。开发验证用预览；真发测试帖须用户在场并明确同意，可见范围「私密」，只用小号。唯一例外：里程碑 2 验收允许一条「不给谁看＋测试标签」的真发测试帖，仅当小号里所有好友都是测试对象，发表前再向用户确认一次这个前提，发表后用户手动删除。
- 定时开关保持关闭，用户说开才开。
- Linux 脚本只用标准库、cua-driver 命令行，以及经用户同意的系统包（AT-SPI 的 Python 绑定 `python-gobject`，surface 上也装）；不用 pip 装第三方包，不执行 `pip install -e replica`（它含 Windows 专用依赖）。业务目标优先：体积小、能解决问题的系统组件可以用，不必为"少依赖"牺牲可靠性。
- 实时队列库（`*.sqlite*`、`*/data/`）、聊天数据库、解密密钥、业务素材（`moments_library/文案|图片|配置`、`migration/`）：不提交，不读取其内容；脚本处理时不打印正文。小号的界面控件树可以读。
- 推送到 GitHub、向 surface 部署之前先问用户。
- 点击默认后台投递；需要前台（会抢鼠标）先问用户。
- cua-driver 守护进程是共享的，用独立 session 标签，不停它。

## 命令

```bash
cd replica
python3 -m unittest discover -s moments_panel/tests    # 12 个，Linux 实测通过
python3 -m unittest discover -s message_panel/tests    # 13 个，Linux 实测通过
python3 -m unittest discover -s linux_exec/tests       # Linux 执行层，假驱动，不碰微信
python -m moments_panel.server --no-browser            # 127.0.0.1:17865
python -m message_panel.server                         # 127.0.0.1:17866
cd .. && python moments_library/build_import.py --mode review
python tools/build_panel_import.py                     # 生成未排期草稿到被忽略的目录
```

两类导入文件不要重复导入同一帖子；已发表的历史记录默认不导入，标题带「勿重发」的永不再发。

## 操作微信（cua-driver）

微信界面的已验证经验在 `docs/LINUX_WECHAT_UI.md`：开编辑页、选图、写字、两个同名「发表」、窗口摆放。动手操作微信前先读它。

- 每次点击前重新取窗口状态，句柄会过期；会话标签过期就换新的。
- 读控件树时限制数量并过滤字段，任何微信窗口的树都可能是整个应用的树。
- 驱动版本固定为 0.33.1（2026-10-04 从 0.32.0 升级，阶段 2 的五个预览场景在 0.33.1 上重跑通过）。部署前 surface 必须升到同一版本。

## 部署（surface）

surface 上的仓库保持干净：运行时数据只写进被忽略的 `data/` 目录，代码改动都经 git。部署是 surface 上的 agent 在干净仓库里 `git pull --ff-only` 后重启服务。

### 登录桌面后自动拉起 cua-driver 和微信

`tools/surface/wechat-session-start.sh`：surface 桌面登录后（XFCE 自启动，延迟 10 秒）启动 cua-driver 守护进程，再用 `launch_app` 拉起微信。可重复执行：守护进程或微信已在运行就不动，**绝不关闭或重启已在运行的微信**；微信不是由 cua-driver 拉起时只写警告日志。

- `--dry-run` 只说明会做什么；`install` / `uninstall` 写入或删除 `~/.config/autostart/wechat-surface-session.desktop`（在仓库之外，不弄脏部署目录）。
- 日志在 `~/.cache/cua-driver/autostart.log`；守护进程与 `launch_app` 的输出在同目录 `serve.log`。
- **只能在装有微信、且准备让它在线的那台机器上运行**：同一个小号在两处同时登录会互相挤下线。不要在开发机上运行真正的执行（`--dry-run` 无副作用）。
- 不处理登录：重启后若需要扫码或在手机上确认，由人完成；这里只负责把进程拉起来。
