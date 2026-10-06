---
type: grilling
status: closed
claimed_by: user+claude
blocked_by: []
---
# 文件布局、POST_SCRIPT 切换与并行归属

## Question
AGENTS.md 说新文件位置「首个文件落地时确认」。要定：`replica/post_moments_linux.py` 与 `replica/linux_exec/` 的内部分模块（驱动接口、cua-driver 实现、假驱动、流程、报告）；测试放哪、怎么跑（标准库 unittest）；`moments_panel/server.py` 的 `POST_SCRIPT` 按系统切换怎么写、要不要环境变量覆盖。同时划分哪个模块归哪个 agent，保证并行时不同时写同一文件。

## Resolution

**模块划分**（按职责分，一个文件一个职责）：

- `replica/post_moments_linux.py`：很薄的入口，只做读参数、拿锁、调流程、打印最后一行 JSON。
- `replica/linux_exec/`：`cli.py`（参数解析与校验，契约同 `post_moments.py`）、`lock.py`（桌面互斥锁）、`report.py`（失败报告与退出码）、`driver.py`（驱动接口与错误类型）、`cua_driver.py`（cua-driver 命令行实现）、`fake_driver.py`（假驱动）、`moments_flow.py`（朋友圈流程与校验）。
- 参数校验在 Linux 侧重写一份：Windows 的 `post_moments.py` 不能 import（含 Windows 专用依赖），也不能改。

**脚本切换**：`moments_panel/server.py` 的 `POST_SCRIPT` 只按 `sys.platform` 判断，linux 用 `post_moments_linux.py`，其余用 `post_moments.py`。不加环境变量覆盖。消息工作台的 `send_message.py` 不动。

**测试**：放 `replica/linux_exec/tests/`，标准库 `unittest`，命令 `cd replica && python3 -m unittest discover -s linux_exec/tests`，构建时同步补进 `AGENTS.md` 的命令一节。

**并行原则**：一个模块同一时刻只有一个 agent 写。`driver.py` 和 `report.py` 是其他模块都依赖的契约，先由一个 agent 落地并合并，其余 agent 再从它拉分支；契约之后要改，回到它的主人那里改。每个 agent 独立工作树与分支，合并由用户确认。具体哪个 agent 拿哪些模块，等其余决策定完、转构建工单时再分。

**核实过的事实**（后续工单要用）：发布台以 `sys.executable <脚本路径>` 启动执行层，cwd 是 `replica/`，所以入口可直接 `import linux_exec`，不需要安装包；发布台总是带 `--require-empty-editor --publish`，「预览后再 --publish」只是手动命令行的用法；发布台只显示 stderr 最后一行；`POST_SCRIPT` 在 `server.py` 里只出现两处，测试里没引用。

## 补充（来自「Linux 桌面互斥锁」）
`linux_exec/lock.py` 除了供执行脚本 import，还带命令行入口 `python3 -m linux_exec.lock -- <命令...>`，供排障 agent 和手动调试用。

## 补充（来自「选人流程（里程碑 2）」）
`linux_exec/` 增加第 8 个模块 `atspi_reader.py`：驱动内部用的 AT-SPI 读取与定位（`gi.repository.Atspi`），归 `cua_driver.py` 的负责人。`cua_driver.py` 在 cua-driver 读不到某窗口时调用它；流程层和假驱动不 import 它。依赖：系统包 `python-gobject`。
