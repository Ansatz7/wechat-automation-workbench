# WO-09 重试、清理与预算

**读**：「重试与超时预算」工单全文（含"修订"）；「失败报告格式与退出码」；ADR 0002。

**只写这些文件**：`replica/linux_exec/retry.py`、`replica/linux_exec/tests/test_retry.py`。

**要求**：`run_with_retries(driver, clock, journal, run_attempt, cleanup, started_at, budget=150) -> RetryResult`。`run_attempt` 和 `cleanup` 是**零参数可调用对象**（由入口 WO-10 用 `functools.partial` 接好 `moments_flow.run_attempt` 和本文件的 `cleanup_own_windows`），`cleanup` 返回 `'ok'` 或 `'failed'`；`started_at` 是程序启动时的 `clock.now()`。`RetryResult` 是数据类：`result: dict | None`、`attempts: list[dict]`（每项含 `step`、`error_kind`、`cleanup`）、`error: BaseException | None`、`budget_exhausted: bool`、`exit_code: ExitCode`。
- **总预算**：自己计时，从启动算 **150 秒为总截止**；每次重试前检查剩余时间，**不足 50 秒不开新一次**，直接以 20 结束并在报告里标注"预算耗尽"。最多 3 次尝试，尝试之间停顿 3 秒（用注入时钟）。
- **点发表之前的失败**（`FailedBeforePublish` 及其子类、驱动错误）：先清理再从头重试；**清理失败就停**，以 20 结束，不再重试。**确定性错误不重试**（`deterministic=True` 的，如 `TagNotFound`、`TagAmbiguous`）：清理后立即以 20 结束。
- **起始状态错误**（退出码 10：主窗口缺失、有残留窗口、编辑页已开）和参数错误**不重试，也不清理**。
- **点发表之后**（`UncertainAfterPublish`，或日志里已有 `about_to_click`）：**不重试、不清理、不再碰微信**，以 30 结束。
- **清理**（只清理本次运行自己开的东西）：选人窗口点「取消」或按 `Escape`；弹窗按 `Escape`；选文件对话框点「取消」；编辑页点「取消」→ 确认窗点「不保留」；最后确认只剩主窗口和朋友圈窗口、朋友圈窗口回到动态列表。每步 8 秒超时。被遮挡时先 `raise_window` 一次再后台重试同一动作（这属于步骤内重试，不算一次尝试）。
- 每次尝试写 `journal.attempt_start(n)` 和 `cleanup(result)`，并往报告的 `attempts` 里填步骤、错误类名、清理结果。分类用 `report.classify`。
- 同一次运行全程持有桌面锁（由入口负责），本模块不碰锁。
- **本文件还提供默认清理实现** `cleanup_own_windows(driver, clock) -> str`：用 `driver.list_windows()` 按标题和大小找到本次自己开的窗口（选人窗口标题「微信不给谁看」770×610、弹窗标题 `wechat` 410×485、选择文件对话框标题「选择文件」、确认窗标题 `wechat` 330×199、编辑页），按下面的顺序清理，不依赖任何 Context。
- 返回最终结果或抛出带退出码的异常。

**测试**（`FakeDriver` 加假时钟，不真睡眠）：第 1 次失败第 2 次成功；3 次都失败；清理失败即停；剩余不足 50 秒不开新一次；`TagNotFound` 不重试；起始状态错误不重试不清理；点发表后失败零清理零重试（驱动调用计数）；总耗时始终小于 180 秒（假时钟）；被遮挡的步骤内重试不计入尝试；日志里每次尝试有记录。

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
