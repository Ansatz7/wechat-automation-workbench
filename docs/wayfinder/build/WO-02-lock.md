# WO-02 桌面互斥锁

**读**：「Linux 桌面互斥锁」工单；Windows 版 `replica/wechat_desktop_lock.py` 作行为参考。

**只写这些文件**：`replica/linux_exec/__init__.py` **不要创建**（WO-01 创建；若不存在，测试时在本地临时建，提交时不要包含它）、`replica/linux_exec/lock.py`、`replica/linux_exec/tests/test_lock.py`。

**要求**
- `fcntl.flock(LOCK_EX | LOCK_NB)`，默认锁文件 `replica/.wechat-desktop.lock`（路径可注入，用于测试）。
- `desktop_lock(path=None, wait=20, clock=None, script_name=None)`：上下文管理器；每 0.5 秒重试，最多等 `wait` 秒（用注入的 `Clock`，不真睡眠）；拿到后把 `{"pid", "script", "started"}` 写进锁文件；拿不到抛 `LockBusy`（带占用者进程号和脚本名，从锁文件读，读不到就写"未知"）。
- 文件描述符保持不被子进程继承（Python 默认）。进程结束或被杀时系统自动释放。
- 命令行入口：`python3 -m linux_exec.lock [--wait 20] -- <命令...>`：拿到锁再运行命令，命令结束释放，返回命令的退出码；拿不到锁以退出码 10 退出，向 stderr 打印 `起始状态错误·取锁·微信正被进程 N（脚本）占用，等待 20 秒仍未释放`。
- `LockBusy` 定义在 `lock.py` 里（不要依赖 `report.py`，以便本工单与 WO-01 并行）。

**测试**：路径用临时目录；单进程拿到、释放、再拿到；**两个进程竞争**（用 `multiprocessing` 或子进程）第二个拿不到并带占用者信息；持锁进程被 `kill` 后另一个立即拿到；等待用假时钟，20 秒后抛 `LockBusy`；命令行入口的退出码。

**完成标准**：测试全过，不真睡眠超过 1 秒。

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
