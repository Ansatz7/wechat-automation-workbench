# WO-03 参数解析与预检

**读**：`replica/post_moments.py` 的 `main`（行为规范）；「朋友圈流程与校验读取」步骤 0；「选人流程（里程碑 2）」已定前提。

**只写这些文件**：`replica/linux_exec/cli.py`、`replica/linux_exec/tests/test_cli.py`。

**要求**
- `parse_args(argv) -> Args`（数据类）：`--text`、`--text-file`（互斥）、`--media`（1–9 个）、`--visibility`（`public`/`private`/`include`/`exclude`，默认 `public`）、`--target`（可重复，`friend:名` 或 `tag:名`）、`--require-empty-editor`（接受，语义变成"总是如此"）、`--publish`（不带即预览）。**不提供 `--inspect-open-editor`。**
- 预检失败抛 `report.UsageError(message)`（定义在 `report.py`，不要自己定义）（信息里不含正文、路径、名字；写"图片数量必须为 1–9 张"这类固定句），由入口映射为退出码 2（用 `report.ExitCode.BAD_ARGS`）。规则：创建图文需要 `--media` 和正文；正文去空白后非空；图片 1–9 张、存在、是文件、扩展名为 PNG/JPG/JPEG/BMP；`public`/`private` 不接受 `--target`；**只支持 `exclude` 加恰好一个 `tag:名`，`include`、好友、多个对象一律 `UsageError`，信息为 `Linux 暂只支持 exclude 加一个标签`**；`--target` 格式错误。
- 正文读取沿用 Windows 版：`Path.read_text(encoding='utf-8')`（通用换行）。
- 不 import 任何 Windows 或第三方模块。

**测试**：每条规则一个用例（含边界：0 张、10 张、不存在的文件、`.gif`）；`exclude` 加一个标签通过；`exclude` 加两个、加好友、`include` 被拒；错误信息里无金丝雀字符串；`--text` 与 `--text-file` 互斥。

**完成标准**：测试全过。

## 共同规则（每张工单都适用，先读）
- 先读：`AGENTS.md`（红线）、`CONTEXT.md`（词汇）、`docs/adr/0001`、`0002`、`0003`、`docs/wayfinder/map.md`。本工单引用的「工单名」在 `docs/wayfinder/` 里，决策以那些工单的 Resolution 为准。
- 本工作树是稀疏检出，不要 `git sparse-checkout disable`。Windows 文件（`replica/post_moments.py`、`send_message.py`、`wechat_desktop_lock.py`、`message_panel/driver.py`）保持原样，只作行为规范读。
- **只写本工单列出的文件**（一个文件同一时刻只有一个 agent 写）。要改别人的文件，停下来向编排者报告。
- **不碰真实微信**：不运行 `cua-driver` 去操作微信，不点任何东西。所有测试只用假驱动、假 cua-driver 命令行和假 AT-SPI。真实微信的验收由编排者和用户按验收计划另做。
- 只用 Python 标准库；唯一例外是 `gi`（AT-SPI 绑定），且只允许出现在 `linux_exec/atspi_reader.py`，测试里用桩替身，不能因为没装 `gi` 而失败。
- 测试：`cd replica && python3 -m unittest discover -s linux_exec/tests`；所有现有测试（`moments_panel/tests`、`message_panel/tests`）必须仍然通过。
- 不读、不打印业务素材（`moments_library/文案|图片|配置`、`migration/`）和队列库；测试数据全部虚构。报告、日志、错误信息里不得出现正文、图片路径、选人名。
- 代码风格：沿用周边文件（中文注释和报错信息，简洁，不加多余抽象）。
- 在自己的分支上提交（本地），提交信息用中文一句话；**不推送、不合并**。完成后用一段话汇报：改了哪些文件、测试结果、与契约不一致处、遗留问题。
