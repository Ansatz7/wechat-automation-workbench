# WO-01 契约：驱动接口与失败报告

**目标**：写出所有其他模块都依赖的两个契约文件，和它们自己的单元测试。这是最先合并的一张。

**读**：`docs/wayfinder/` 里的「驱动接口形状」「文件布局…」「窗口放置与多屏策略」「失败报告格式与退出码」「重试与超时预算」「发表成功的判定」。

**只写这些文件**：`replica/linux_exec/__init__.py`（空）、`replica/linux_exec/driver.py`、`replica/linux_exec/report.py`、`replica/linux_exec/tests/__init__.py`、`replica/linux_exec/tests/test_driver_types.py`、`replica/linux_exec/tests/test_report.py`。

## `driver.py` 要提供
- 数据类（`@dataclass(frozen=True)`）：`Rect(x, y, w, h)`；`WindowInfo(pid, window_id, title, app_name, bounds: Rect, is_on_screen: bool, z_index: int)`；`Selector(role=None, name=None, name_match='exact'|'prefix', depth=None（单个整数或 (最小, 最大)）, description=None)`；`Element(role, name, description, depth, frame: Rect | None, enabled: bool, value: str | None)`。**没有句柄**，只是数据快照。
- 错误类：`DriverError` 为基类，子类 `Occluded`、`ElementNotFound`、`AmbiguousElement`、`ActionRejected`、`DriverTimeout`、`DriverUnavailable`（共 6 类，**没有 `ValueMismatch`**）。每个错误可带 `selector`、`window`、`matches`（匹配个数），错误信息里**不得带控件文字**。
- `Driver` 协议（`typing.Protocol`）：`list_windows() -> list[WindowInfo]`；`find_all(window, selector) -> list[Element]`；`find(window, selector) -> Element | None`（0 个返回 `None`，多于 1 个抛 `AmbiguousElement`）；`click(window, selector) -> None`（必须恰好一个，0 个抛 `ElementNotFound`，多个抛 `AmbiguousElement`，不声称成功）；`set_text(window, selector, text) -> str`（**返回读回的值**，由调用方比较，驱动不比较）；`set_window_frame(window, x, y, w, h) -> Rect`（返回读回几何，不要求与请求相等）；`raise_window(window) -> None`；`press_key(window, key) -> None`。
- 时钟：`Clock` 协议（`now()`、`sleep(seconds)`）、`SystemClock`、可单步推进的 `FakeClock`（睡眠只推进时间）；`wait_until(condition, timeout, clock, interval=0.25)`：条件返回真值就返回它，超时抛 `DriverTimeout`。
- 窗口匹配辅助：`windows_intersect(a: Rect, b: Rect) -> bool`；`find_windows(driver, title=None, app_name=None, size=None)`。

## `report.py` 要提供
- `ExitCode`（`IntEnum`）：`OK=0`、`UNEXPECTED=1`、`BAD_ARGS=2`、`BAD_START_STATE=10`、`FAILED_BEFORE_PUBLISH=20`、`UNCERTAIN_AFTER_PUBLISH=30`。
- `Step` 枚举（固定中文名）：预检、取锁、找主窗口、查残留窗口、开朋友圈窗口、查编辑页、选图、写正文、设可见范围、核对、最终发表、确认发表结果、放置窗口、清理。
- `Journal(path, clock)`：JSON Lines 追加；`step_start/step_end(step, ok, error_kind=None)`、`attempt_start(n)`、`cleanup(result)`；**`about_to_click()` 必须写入并 `flush()` 加 `os.fsync()` 之后才返回**；`click_returned()`；`publish_clicked` 属性（日志里出现过 `about_to_click` 即为真）。
- `Report` 数据类和 `write_report(dir, report)`：字段 `schema`、`run_id`、起止时间、`exit_code`、`outcome`（`bad_arguments`/`bad_start_state`/`failed_before_publish`/`uncertain_after_publish`）、`mode`（`preview`/`publish`）、`publish_clicked`、`step`、`error`（驱动错误类名、流程层错误类名、选择器的角色/标签/深度范围/匹配个数）、`inputs`（图片张数、可见范围类型、选人个数、正文字数）、`windows`（只记标题属于固定集合「微信」「朋友圈」「选择文件」「wechat」「微信谁可以看」「微信不给谁看」的窗口和大小，其他窗口只记「其他」）、`attempts`（列表，每项：步骤、错误类名、清理结果）、`journal`（相对路径）。**不得有正文、图片路径、选人名、控件文字。**
- `format_stderr_line(outcome, step, reason, report_path) -> str`：形如 `点发表前失败·选图·选图框读回个数不符（报告：…）`；状态词固定四个：`参数错误`、`起始状态错误`、`点发表前失败`、`发表后结果不确定，请先核对朋友圈，勿重发`。
- `new_run_id()`（时间戳加进程号）、`prune_runs(dir, keep=200)`（按时间删最老的 `.report.json` 和 `.journal.jsonl`）、`runs_dir()`（`replica/linux_exec/data/runs/`，不存在就创建）。
- **流程层错误类**（所有流程模块共用，定义在 `report.py`，不要放在别处）：`FlowError` 为基类，带 `exit_code` 和 `deterministic: bool = False` 属性；子类 `UsageError`（退出码 2）、`StartStateError`（10：主窗口缺失或多个、有残留窗口、编辑页已开、朋友圈窗口自己范围内没有控件、拿不到锁）、`FailedBeforePublish`（20）、`PlacementFailed`（20，继承前者）、`TagNotFound`、`TagAmbiguous`（都继承 `FailedBeforePublish` 且 `deterministic=True`）、`UncertainAfterPublish`（30）。错误信息只能是固定中文句，**不得含正文、路径、名字、控件文字**。
- 分类函数 `classify(journal, error) -> ExitCode`：日志里有 `about_to_click` 则是 30，否则 20；与错误类型无关（但 `UsageError` 是 2、`StartStateError` 是 10，不走此函数）。

## 测试要点
数据类相等与不可变；每个错误类可构造且信息里无控件文字；`wait_until` 用 `FakeClock` 不真睡眠，超时抛 `DriverTimeout`；`Journal.about_to_click` 返回前文件里已有该行（用临时目录读回）；`prune_runs` 保留最近 200；`Report` 序列化后用金丝雀字符串（正文、路径、名字）检查不出现；`format_stderr_line` 的四个状态词。

**完成标准**：测试全过；其他模块只需 `from linux_exec.driver import …`、`from linux_exec.report import …` 即可使用。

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
