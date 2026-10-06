# WO-11 端到端单元测试与阶段 0 验收

**读**：「假驱动策略」「必须覆盖的分支」清单；「验收标准与分阶段测试计划」的阶段 0。

**只写这些文件**：`replica/linux_exec/tests/test_end_to_end.py`、`replica/linux_exec/tests/test_privacy_canary.py`、`replica/linux_exec/tests/test_stage0_checks.py`。**不改任何非测试文件**；发现缺陷时回报编排者，不要自己改。

**要求**
- `test_end_to_end.py`：用 `post_moments_linux.main` 加 `FakeDriver`，覆盖「假驱动策略」工单列出的**全部必须覆盖的分支**：成功（文字加 1、3、9 张图；公开、私密、排除标签；预览不点发表且编辑页留着）；起始状态错误（主窗口缺失或多个、残留窗口、编辑页已开、拿不到锁含等 20 秒）；每个步骤的失败（遮挡后提前台重试、各步骤失败后清理再重试第 2、3 次成功、3 次都失败、清理失败即停、剩余不足 50 秒不开新一次、总耗时小于 180 秒）；校验（选图框读回个数不符不点「打开」、正文读回不等、可见范围读回不符、任一为假都不点发表）；最终发表守卫三条；点发表之后（编辑页消失即成功、等满 45 秒以 30 退出之后零驱动调用、`about_to_click` 在点击前落盘）；`TagNotFound` 不重试、退出码 20；`include`/好友/多个对象退出码 2。
- `test_privacy_canary.py`：用金丝雀字符串（正文、图片文件名、标签名以外的名字、动态列表条目）在所有失败路径各跑一遍，断言报告、日志、stderr 里都不出现。
- `test_stage0_checks.py`：自动检查阶段 0 的可自动化部分：`linux_exec/` 下除 `atspi_reader.py` 外没有 `import gi`、没有第三方 import（用 `ast` 扫描）；Windows 文件没有出现在 `git diff --name-only` 里（用 `subprocess` 调 `git`，在非 git 环境下跳过）；`server.py` 的 diff 只涉及 `POST_SCRIPT`。
- 汇报时附一张表：阶段 0 的 7 条标准逐条对应哪个测试、通过与否。

**完成标准**：全部测试通过；阶段 0 的七条标准在汇报里全部有对应的通过证据。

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
