# WO-07 朋友圈流程主体

**读**：「朋友圈流程与校验读取（里程碑 1）」工单全文（含"已确认的修订"与"待重审"）；「发表成功的判定」「图片数量怎么校验」「窗口放置与多屏策略」「失败报告格式与退出码」；Windows 版 `replica/post_moments.py` 的 `main`、`choose_images`、`set_text`、`inspect`。

**只写这些文件**：`replica/linux_exec/moments_flow.py`、`replica/linux_exec/tests/test_moments_flow.py`。**可见范围的设置不在本工单**（WO-08 的 `visibility.py`），这里只调用它的接口 `visibility.set_visibility(driver, clock, journal, moments_window, mode, target)`（`moments_window` 是朋友圈窗口的 `WindowInfo`，`mode` 为 `public`/`private`/`exclude`，`target` 是标签名或 `None`），测试里用桩。

**要求**（一次尝试 `run_attempt(driver, clock, journal, args, started_at) -> dict`，**不含重试和清理，那是 WO-09**；`args` 是 `cli.Args`，`started_at` 是整个程序启动时的 `clock.now()`，用来算『启动后 170 秒』；函数内部自己维护主窗口、朋友圈窗口等状态，不依赖外部 Context 类型）
- 步骤与完成判据按「朋友圈流程」的 11 步：找主窗口（`app_name` 为 `wechat`、标题「微信」、**按 `is_on_screen` 和进程过滤**，恰好一个）；查残留窗口（除主窗口、朋友圈窗口外出现任何其他顶层窗口一律抛起始状态错误，不清理）；朋友圈窗口已有就复用，没有就点主窗口侧栏「朋友圈」（深度 5），按放置规则搬位（新窗口与主窗口不相交就搬到主窗口左上角，搬完与主窗口相交为准）；**编辑页判据**（`text` 深度 13、「谁可以看」前缀 `push button` 深度 10、「发表」深度 8、「取消」深度 8 同时存在），**编辑页已开一律抛起始状态错误**；选图（点顶栏「发表」深度 5，等「选择文件」窗口，搬位，文件名框 `set_text` 一次写入全部路径——多张用带引号空格分隔的绝对路径，读回的带引号文件名个数必须等于张数，不等不点「打开」；点「打开」；等编辑页）；写正文（`set_text`，读回与正文**精确相等**才算 `text_matches` 为真）；调用 `visibility.set_visibility(driver, clock, journal, moments_window, mode, target)`；核对四项；最终发表（见下）；确认发表结果。
- **最终发表守卫**（三条都满足才点，否则拒绝并抛 `report.FailedBeforePublish`）：(a) 选择器「发表」深度 8 且恰好一个；(b) 它与同级「取消」（深度 8）垂直位置相同、左右并排，且都落在朋友圈窗口范围的下半部；(c) 正文框和「谁可以看」那一行也在控件树里。点之前先 `journal.about_to_click()`（落盘），再点，再 `journal.click_returned()`。
- 点之后：轮询「编辑页消失且朋友圈窗口回到动态列表」，**最多等 45 秒，且不超过启动后 170 秒**（用注入的时钟）；成立则 `published=True`；等满不成立抛 `report.UncertainAfterPublish`。起始状态错误抛 `report.StartStateError`。**点之后绝不再有任何驱动调用**（测试里用驱动的调用计数断言）。
- 预览（不带 `--publish`）：核对通过后停在编辑页，`published=False`，不清理。
- 每步 `journal.step_start/step_end`；每步默认超时：窗口出现 8 秒、选图框出现 8 秒、点「打开」后编辑页出现 12 秒。
- 返回结果字典：`published`、`text_matches`、`image_count_matches`、`visibility_matches`（发布台要这四项）。

**测试**（全部用 `FakeDriver`，**不真睡眠**）：成功（文字加 1、3、9 张图）；各起始状态错误（主窗口缺失或多个、有残留窗口、编辑页已开）；选图框读回少一个文件名不点「打开」；正文读回不等；守卫三条各自拒绝；点发表后编辑页消失即成功；等满 45 秒以 `UncertainAfterPublish` 退出且之后零驱动调用；`about_to_click` 在点击调用之前已写入（用调用顺序断言）；预览不点发表。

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
