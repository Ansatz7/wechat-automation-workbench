# WO-06 AT-SPI 读取

**读**：ADR 0003；「选人流程（里程碑 2）」「探测：选人界面的选中状态与按名字定位」；`docs/LINUX_WECHAT_UI.md` 里「cua-driver 读不到…」「窗口内固定布局」「选人窗口的行为」几节。

**只写这些文件**：`replica/linux_exec/atspi_reader.py`、`replica/linux_exec/tests/test_atspi_reader.py`。

**要求**
- 唯一允许 `import gi` 的模块（`gi.require_version('Atspi', '2.0')`）。`import gi` 失败时模块仍能被 import，调用读取方法时抛 `driver.DriverUnavailable`；测试里用一个**桩 Atspi 模块**（注入），不需要真实 `gi`。
- `AtspiReader(atspi_module=None)`：
  - `read(window_bounds: Rect) -> list[Element]`：在微信应用（应用名 `wechat`，不区分大小写）的顶层对象里，按**位置和大小**找到与 `window_bounds` 相同的那个（弹窗是 `filler`，选人窗口也是），遍历其子树，返回 `Element`（角色归一、名字、描述、深度、屏幕坐标 `frame`、`enabled`、文字值）。**深度从这个窗口顶层对象起算**，与 cua-driver 的深度不必一致，但同一窗口内要稳定。
  - 角色归一：AT-SPI 的 `button` → `push button`，其余沿用 AT-SPI 的角色名（`radio button`、`check box`、`text`、`list`、`filler`、`label`）。
  - `set_text(window_bounds, selector, text) -> str`：用 EditableText 的 `set_text_contents` 写入，再用 Text 读回并**返回读回值**；找不到或不唯一抛 `ElementNotFound`/`AmbiguousElement`（信息不带控件文字）。
  - 提供 `list_rows(window_bounds, list_selector) -> list[Element]` 的便利方法（选人窗口的列表行是 `check box`，名字以一个空格加标签名开头）。
- 窗口匹配对不上（没有同位置同大小的顶层对象）抛 `ElementNotFound`。
- 只读加 `set_text`；**不实现任何点击**（点击由 cua-driver 做）。

**测试**（全部用桩）：角色归一；按位置大小匹配到正确的顶层对象；弹窗树形（四个单选项、确定、取消）能读出；选人窗口树形（搜索框、一个 `check box` 行、完成、取消）；`set_text` 写入并返回读回值；0 行、多行；`gi` 缺失时抛 `DriverUnavailable`；错误信息无金丝雀字符串。

**完成标准**：测试全过，没有真实 `gi` 也能跑。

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
