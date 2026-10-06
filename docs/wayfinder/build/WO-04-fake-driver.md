# WO-04 假驱动与契约测试

**读**：「假驱动策略」工单（全文，尤其「构造」「默认带上的坑」「必须覆盖的分支」）；`docs/LINUX_WECHAT_UI.md` 全文（界面模板的依据）。

**只写这些文件**：`replica/linux_exec/fake_driver.py`、`replica/linux_exec/fake_screens.py`（界面模板数据，太大时才拆）、`replica/linux_exec/tests/test_driver_contract.py`、`replica/linux_exec/tests/test_fake_driver.py`。

**要求**
- `FakeDriver(clock)` 实现 `driver.Driver`；内部是**状态机加手写界面模板**：主窗口、动态列表、朋友圈窗口、选文件对话框、编辑页、确认窗（保留/不保留）、「谁可以看」弹窗、选人窗口（页签、搜索框、列表行、完成、取消）；点击和写入触发界面切换；状态变化在假时钟若干秒后才生效（窗口出现、编辑页消失）。模板的角色、标签、深度、位置按 `docs/LINUX_WECHAT_UI.md` 的实测记录手写，**可见文字只用界面固定文案或虚构示例，不含真实动态和会话名**；动态列表里放带金丝雀字符串的虚构条目。
- 默认带上并可单独开关的坑：任何窗口可注入 `Occluded`（`raise_window` 后解除）；顶栏「发表」（深度 5）与编辑页「发表」（深度 8）同名；选文件对话框弹在与主窗口不相交的远处，`set_window_frame` 落点比请求多 38 像素；对话框文件名框 `set_text` 返回只剩文件名（多选时是带引号的文件名串）；弹窗每次窗口 id 不同；所有点击不声称成功；会话过期（第一次调用抛 `DriverUnavailable` 后恢复）；缩略图不在树里；选了标签后编辑页那一行的 `label` 变成 `不给谁看 - 标签: <标签名> `、`description` 为空，默认是「谁可以看」加两个空格加 `description`「公开」或「私密」。
- 故障注入 API（确定性）：如 `fake.fail(selector=…, times=N, error=Occluded)`、`fake.set_dialog_readback_count(n)`（让选图框读回少一个文件名）、`fake.editor_stays_open_after_publish(seconds)`、`fake.picker_rows(n)`（搜索后 0、1、多行）、`fake.click_has_no_effect(selector)`。
- 契约测试 `test_driver_contract.py`：针对 `Driver` 协议行为的一套用例，写成可对任意 `Driver` 实现跑的 `ContractTests` 混入类，本工单只对 `FakeDriver` 跑：`find` 0/1/多个；`click` 0 个抛 `ElementNotFound`、多个抛 `AmbiguousElement`、返回 `None`；`set_text` 返回读回值；`set_window_frame` 返回读回几何；`press_key`；错误信息无控件文字。

**完成标准**：测试全过；WO-07/08/09 只用 `FakeDriver` 就能完整测试流程。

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
