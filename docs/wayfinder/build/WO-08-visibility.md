# WO-08 可见范围与选人

**读**：「选人流程（里程碑 2）」工单全文（Resolution）；「朋友圈流程与校验读取」里"已确认的修订"（步骤 8）；「探测：『谁可以看』界面」「探测：选人界面的选中状态与按名字定位」；`docs/LINUX_WECHAT_UI.md` 对应几节。

**只写这些文件**：`replica/linux_exec/visibility.py`、`replica/linux_exec/tests/test_visibility.py`。

**要求**：`set_visibility(driver, clock, journal, moments_window, mode, target)`（纯参数，不依赖别的工单的 Context 类型）：`moments_window` 是朋友圈窗口的 `WindowInfo`，`mode` 为 `public`/`private`/`exclude`，`target` 是 `exclude` 的标签名或 `None`；每个子步骤用 `journal.step_start/step_end(Step.SET_VISIBILITY, …)` 记录。
- **读那一行**：编辑页「谁可以看」那一行是深度 10 的 `push button`，**按深度或位置找，不按标签前缀**；值要同时看 `label` 和 `description`：默认状态 `label` 是「谁可以看」加两个空格，`description` 是「公开」或「私密」；选了标签后 `label` 是 `不给谁看 - 标签: <标签名> `（末尾一个空格），`description` 为空。
- **公开 / 私密**：先读，已是目标就不动；否则点这一行 → 等弹窗（`app_name` 同微信，标题 `wechat`，大小 410×485）→ 点「公开」或「私密」那一行（选择器：`radio button`，名字）→ 点「确定」→ 等弹窗消失 → 再读，`description` 必须等于目标，否则抛 `FailedBeforePublish`。
- **exclude 加一个标签**（7 步）：点这一行 → 弹窗 → 点「不给谁看」那一行（实测直接打开选人窗口）→ 等选人窗口（标题「微信不给谁看」，770×610）→ **往搜索框 `set_text` 写入标签名**（驱动内部用 AT-SPI；读回必须等于标签名）→ 读列表行（`check box`，名字以**一个空格加标签名**开头）：**恰好一行**才继续，0 行或没有名字匹配 → 抛 `TagNotFound`，多于一行匹配 → 抛 `TagAmbiguous`（两个都是**确定性错误**，供 WO-09 不重试）→ 点这一行 → 点「完成」→ 点弹窗「确定」→ 等弹窗消失 → 读那一行，`label` 去首尾空白后必须精确等于 `不给谁看 - 标签: <标签名>`，否则抛 `FailedBeforePublish`。**不在选人窗口里检查选中状态。**
- 窗口按标题加大小找，不按 id；所有等待用 `driver.wait_until` 和注入的时钟。
- 错误类 `FailedBeforePublish`、`TagNotFound`、`TagAmbiguous` 都从 `linux_exec.report` import（WO-01 已定义，`TagNotFound`/`TagAmbiguous` 的 `deterministic=True`），本工单**不定义错误类**。

**测试**（全部用 `FakeDriver`）：公开/私密已是目标不点击；切换后读回等于目标；读回不等抛错；exclude 成功路径（最终 `label` 精确匹配）；0 行 → `TagNotFound`；多行且无一行精确匹配 → `TagAmbiguous`；多行但恰好一行以「空格加标签名」开头 → 选对那一行；点击没生效（那一行没变）→ `FailedBeforePublish`；弹窗不出现 → 超时；错误信息无金丝雀字符串（含标签名只在 `TagNotFound` 的内部属性里，不进字符串信息）。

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
