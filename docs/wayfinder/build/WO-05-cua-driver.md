# WO-05 cua-driver 实现与冒充命令行

**读**：「驱动接口形状」「窗口放置与多屏策略」「选人流程（里程碑 2）」；ADR 0001、0003；`docs/LINUX_WECHAT_UI.md` 全文；`cua-driver describe <工具名>`（只读帮助，不连微信）。

**只写这些文件**：`replica/linux_exec/cua_driver.py`、`replica/linux_exec/tests/fake_cua_driver.py`（一个冒充 `cua-driver` 的小脚本）、`replica/linux_exec/tests/test_cua_driver.py`。**不要写 `atspi_reader.py`**（WO-06）；按下面的接口调用它，测试里用桩替身。

**要求**
- `CuaDriver(clock, session_label=None, atspi=None, executable='cua-driver')` 实现 `driver.Driver`。所有 cua-driver 调用都通过一个内部 `_call(tool, args)`（`subprocess` 调 `cua-driver <tool> '<json>'`，带超时，解析 JSON）。cua-driver 的原始 JSON 不得漏到调用方。
- 会话标签由实例创建时生成（如 `moments-exec-<pid>`）；遇到 `session has ended` 自动换新标签并重试一次；已结束的标签不能复用。
- 动作按选择器每次现找：先 `get_window_state` 读树，挑出**恰好一个**匹配（0 个 `ElementNotFound`，多个 `AmbiguousElement`），再动手。点击读得到的窗口用 `element_token`，`delivery_mode='background'`；点击返回的 `effect: unverifiable` 一律当作 `None`，**不声称成功**。错误分类：`target_occluded` → `Occluded`；`point_owned_by_another_element` 等 → `ActionRejected`；超时 → `DriverTimeout`；命令行或守护进程不可用 → `DriverUnavailable`。
- **读树只返回目标窗口自己的元素**：`get_window_state` 常返回整个应用的树，必须按窗口范围过滤，并**丢弃范围外的所有元素，不留存、不记录**。
- **补盲区**：如果 cua-driver 返回的这个窗口自己范围内没有控件，且注入了 `atspi`，就改用 `atspi.read(window_bounds) -> list[Element]` 读；点击这类窗口时，用 `atspi` 给出的控件 `frame` 算窗口内坐标，先取一次带截图的 `get_window_state`，再用 `click` 传 `window_id` 加 `x`、`y`（后台）。`set_text` 对这类窗口用 `atspi.set_text(window_bounds, selector, text)`，返回读回值。`atspi` 为 `None` 或不可用时抛 `DriverUnavailable`（信息不带控件文字）。
- `set_text` 对读得到的窗口用 `set_value`，**返回读回的值**，不自己比较。
- `set_window_frame` 返回读回几何（驱动自己的读回可能因标题栏差 38 像素，原样返回）；`raise_window` 对应 `bring_to_front`；`press_key` 对应 `press_key`（如 `Escape`）。
- `list_windows` 返回 `WindowInfo`（含 `is_on_screen`、`z_index`、`app_name`）。
- 隐私：不记录控件文字；不打印整棵树；调试输出默认关闭。

**冒充命令行 `fake_cua_driver.py`**：按事先写好的脚本（环境变量指向一个 JSON 剧本文件）对每个工具调用打印预置的 JSON；罕见输出从已实测记录手写：`effect: unverifiable`、`suspected_noop`、`screenshot_context_missing`、`session has ended`、`target_occluded`、整棵树里夹着别的窗口的元素。

**测试**：解析与过滤（范围外元素被丢弃）；会话换新重试；每类错误分类；唯一匹配与歧义；`set_text` 返回读回值；补盲区路径（注入桩 `atspi`，验证用 `atspi` 的 `frame` 算出窗口内坐标）；`atspi=None` 时抛 `DriverUnavailable`；错误信息无金丝雀字符串。

**完成标准**：测试全过；对真实 cua-driver 的调用形态与 `docs/LINUX_WECHAT_UI.md` 里的示例一致（0.32.0）。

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
