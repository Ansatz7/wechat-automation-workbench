# WO-10 入口、发布台切换与收尾

**读**：「文件布局、POST_SCRIPT 切换与并行归属」「失败报告格式与退出码」「重试与超时预算」「Linux 桌面互斥锁」「朋友圈流程与校验读取」；`replica/post_moments.py` 末尾的入口写法；`replica/moments_panel/server.py` 的 `POST_SCRIPT` 和 `send`。

**只写这些文件**：`replica/post_moments_linux.py`、`replica/moments_panel/server.py`（**只改 `POST_SCRIPT` 那一处**）、`.gitignore`（只加一行 `replica/linux_exec/data/`）、（**不要改 `AGENTS.md` 和 `docs/` 下任何文件**——它们在主工作树里是未跟踪文件，你的工作树里没有，由编排者另行处理）`replica/linux_exec/tests/test_entry.py`。

**要求**
- `post_moments_linux.py` 很薄：`main(argv, driver_factory=default_driver_factory, clock=None) -> int`，**可注入驱动和时钟，不留环境变量后门**。流程：解析参数（`cli.parse_args`，`UsageError` → 退出码 2）→ 开日志 → 取锁（`lock.desktop_lock`，最多等 20 秒，计入总预算；`LockBusy` → 退出码 10）→ `retry.run_with_retries(driver, clock, journal, run_attempt=partial(moments_flow.run_attempt, driver, clock, journal, args, started_at), cleanup=partial(retry.cleanup_own_windows, driver, clock), started_at=started_at)` → 成功时**最后一行 stdout** 打印 JSON（`published`、`text_matches`、`image_count_matches`、`visibility_matches`）；失败时写报告、**stderr 最后一行**打印 `report.format_stderr_line`，**失败时 stdout 不输出**；顶层统一异常处理：任何未捕获异常按「日志里是否已有 `about_to_click`」归到 20 或 30，写报告、打印那句人话再退出；若连日志都没打开，退出码 1。每次运行结束 `prune_runs(keep=200)`。
- `default_driver_factory`：创建 `CuaDriver(clock, atspi=AtspiReader())`。
- `server.py`：`POST_SCRIPT = PROJECT_ROOT / ("post_moments_linux.py" if sys.platform == "linux" else "post_moments.py")`；**不加环境变量覆盖**，其他一行不动；`moments_panel/tests` 仍须通过。
- 入口脚本以 `sys.executable <路径>`、cwd 为 `replica/` 启动时能 `import linux_exec`（不需要安装包）。

**测试**：`main` 注入 `FakeDriver`：成功返回 0 且最后一行 JSON 满足发布台的成功判定（`published/text_matches/image_count_matches/visibility_matches` 全真）；各退出码（2、10 含拿不到锁、20、30、1）与 stderr 最后一行格式；失败时 stdout 为空；金丝雀字符串（正文、图片名、标签名、动态条目）不出现在 stderr、报告、日志；`POST_SCRIPT` 在 linux 上选到新脚本；用一个子进程跑参数错误（退出码 2，不需要驱动）。

**补充细节**
- 失败时写报告：`Report` 的 `inputs` 只填计数（图片张数、可见范围类型、选人个数、正文字数）；`windows` 用 `driver.list_windows()` 的尽力而为结果（调用失败就留空，不要让写报告本身再抛错）；`journal` 填日志的相对路径；`step` 用 `RetryResult.attempts` 里最后一次尝试的步骤，没有就用 `Step.PRECHECK`；`outcome` 按退出码映射（2→`bad_arguments`，10→`bad_start_state`，20→`failed_before_publish`，30→`uncertain_after_publish`）。
- 总预算的起点：`started_at = clock.now()` 在 `main` 一开始取，**早于取锁**，所以等锁的时间计入 150 秒预算；取锁最多等 20 秒（`lock.desktop_lock(wait=20, clock=clock, script_name='post_moments_linux.py')`）。
- 参数错误（`UsageError`）和拿不到锁（`lock.LockBusy`，在 `lock.py` 里定义，映射到 `report.StartStateError` 的语义、退出码 10）都不重试；`lock.LockBusy` 的信息本身就是 stderr 那句人话的原因部分，可直接作 `reason`。
- 成功路径不写报告，但日志照写（`Journal` 在 `runs_dir()` 下，文件名 `<run_id>.journal.jsonl`）。
- 入口脚本能被 `python3 post_moments_linux.py ...` 直接运行（`if __name__ == "__main__": sys.exit(main(sys.argv[1:]))`），cwd 为 `replica/`。

**完成标准**：测试全过；`git diff --stat` 里没有 Windows 文件；`server.py` 只有 `POST_SCRIPT` 一处改动。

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
