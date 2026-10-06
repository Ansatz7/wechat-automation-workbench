# 构建工单总览

「Linux 朋友圈执行层」的决策与探测已全部完成（见 `../map.md`）。本目录把决策转成可以派给 agent 的构建工单。**这是草案，等用户确认后再派工。**

## 依赖图与波次

```
波次 A（互不依赖，可同时开）
  WO-01 契约（driver.py、report.py）─┐
  WO-02 桌面互斥锁（lock.py）        │
                                     ▼  WO-01 合并后才开波次 B
波次 B（都只依赖 WO-01，可同时开）
  WO-03 参数与预检（cli.py）
  WO-04 假驱动与契约测试（fake_driver.py、fake_screens.py、test_driver_contract.py）
  WO-05 cua-driver 实现（cua_driver.py）+ 冒充的 cua-driver 命令行
  WO-06 AT-SPI 读取（atspi_reader.py）
                                     ▼  WO-04 合并后开波次 C
波次 C（依赖 WO-01、WO-04，可同时开）
  WO-07 朋友圈流程主体（moments_flow.py）
  WO-08 可见范围与选人（visibility.py）
  WO-09 重试、清理与预算（retry.py）
                                     ▼  WO-02、03、07、08、09 合并后
波次 D
  WO-10 入口、发布台切换与收尾（post_moments_linux.py、server.py、.gitignore、AGENTS.md 命令）
                                     ▼
波次 E
  WO-11 端到端单元测试与阶段 0 验收（test_end_to_end.py 等）
                                     ▼
真实微信验收（不派 agent）：阶段 1 只看控件 → 阶段 2 预览 → 阶段 3 真发 → 阶段 4 发布台
```

WO-05、WO-06 与 WO-07/08/09 不互相依赖（流程层只用选择器接口，测试用假驱动），可以和波次 C 并行；它们必须在阶段 1 之前都合并。

## 并行与冲突
- 一文件一主人，见每张工单的「只写这些文件」。共享文件 `linux_exec/__init__.py` 只由 WO-01 创建（空文件）。
- `driver.py`、`report.py` 是契约，WO-01 合并后，其他 agent 只读；要改契约必须回到编排者。
- 每个 agent 用独立 orca 工作树和分支，分支名建议：`Ansatz7/linux-executor-wo01-contracts`、`…-wo02-lock`、`…-wo03-cli`、`…-wo04-fake`、`…-wo05-cua`、`…-wo06-atspi`、`…-wo07-flow`、`…-wo08-visibility`、`…-wo09-retry`、`…-wo10-entry`、`…-wo11-e2e`。起点是当时的 `Ansatz7/linux-executor`（合并完前一波次后的状态）。
- **触碰真实微信同一时刻只有一个人**：构建阶段所有 agent 都不碰；真实验收由编排者和用户按阶段推进，每阶段开始前先问用户。

## 编排者的合并规矩
每张工单完成后：我先读一遍它的改动和测试输出，运行全部测试，确认没有越界改文件，再向用户报告并经用户确认后合并进 `Ansatz7/linux-executor`。不推送、不向 surface 部署。

## 派工前要用户确认的事
1. agent 可以在自己的分支上本地提交吗？（建议可以；合并仍由用户确认。）
2. 并行度：一次最多同时跑几个 agent？（建议波次内全并行，最多 4 个。）
3. 用哪个 agent 类型和模型？（建议 pi，波次 A、B 的 WO-01、05 用最强的模型，因为契约和 cua 实现最难。）

## 工单一览
| 工单 | 内容 | 波次 | 依赖 |
| --- | --- | --- | --- |
| [WO-01](WO-01-contracts.md) | 契约：驱动接口与失败报告 | A | — |
| [WO-02](WO-02-lock.md) | 桌面互斥锁 | A | — |
| [WO-03](WO-03-cli.md) | 参数解析与预检 | B | 01 |
| [WO-04](WO-04-fake-driver.md) | 假驱动与契约测试 | B | 01 |
| [WO-05](WO-05-cua-driver.md) | cua-driver 实现与冒充命令行 | B | 01 |
| [WO-06](WO-06-atspi-reader.md) | AT-SPI 读取 | B | 01 |
| [WO-07](WO-07-moments-flow.md) | 朋友圈流程主体 | C | 01、04 |
| [WO-08](WO-08-visibility.md) | 可见范围与选人 | C | 01、04 |
| [WO-09](WO-09-retry.md) | 重试、清理与预算 | C | 01、04 |
| [WO-10](WO-10-entry.md) | 入口、发布台切换、收尾 | D | 02、03、07、08、09 |
| [WO-11](WO-11-end-to-end.md) | 端到端单元测试与阶段 0 验收 | E | 10 |

## 构建结果（2026-10-05，全部 11 张已完成并合并进 `Ansatz7/linux-executor`，只在本地，未推送）

| 工单 | 分支 / 提交 | 备注 |
| --- | --- | --- |
| WO-01 契约 | `wo01-contracts` / 8443054 | `window_id` 是字符串；`Step` 英文成员加中文值；流程层错误类都在 `report.py` |
| WO-02 互斥锁 | `wo02-lock` / 2192c9a | |
| WO-03 参数与预检 | `wo03-cli` / ba25096 | 固定中文错误句用 `UsageError` 的子类承载 |
| WO-04 假驱动 | `wo04-fake` / 8dc6d23 | |
| WO-05 cua-driver 实现 | `wo05-cua` / 2b4a680 | |
| WO-06 AT-SPI 读取 | `wo06-atspi` / 371eb3c | |
| WO-07 流程主体 | `wo07-flow` / 6b41d3a | |
| WO-08 可见范围与选人 | `wo08-visibility` / b146dde | |
| WO-09 重试清理预算 | `wo09-retry` / ceb61d2 | |
| WO-10 入口与发布台切换 | `wo10-entry` / 4cbe101 | 只动 `POST_SCRIPT` 一行与 `.gitignore` 一行 |
| WO-11 端到端与阶段 0 | `wo11-e2e` / a5728e1 | 它抓到两个真缺口（见下） |

**阶段 0 结果**：执行层 269 个测试加发布台 10 个加消息工作台 13 个全部通过；隐私金丝雀、日志顺序、依赖扫描（只有 `atspi_reader.py` 里有 `gi`）、Windows 文件未改、`server.py` 只改 `POST_SCRIPT`，都有自动检查。

**集成时我加的修复**（都有测试，其中几条验证过撤掉修复测试会失败）：
1. `report._kind` 沿继承链取白名单里的父类（`UsageError` 子类不再被记成 `UnexpectedError`）。
2. `atspi_reader.top_level_role(bounds)`：cua-driver 据此判断弹窗和选人窗口（顶层角色 `filler`）要不要走 AT-SPI（弹窗盖在编辑页上，不能用"自己范围内没有控件"判断）。
3. `cua_driver` 的错误信封检测：只带 `code`、没有 `success:false` 的错误（实测的 `screenshot_context_missing` 是这样）也判失败，遮挡才能触发"提到前台再重试"。
4. 报告 `attempts[].step` 允许为空（不知道失败在哪一步，不再用"预检"顶替）。
5. 清理判据与流程统一（编辑页控件消失且顶栏「发表」回来），不再要求动态列表非空。
6. 单张图不加引号写入，读回只剩文件名也算一张。
7. 朋友圈窗口读不到顶栏入口（空树）时报起始状态错误，不再白白重试。
8. 标签行匹配按「空格加标签名加空格」收窄，避免前缀相同的标签被判不唯一。
9. 取锁超时的 stderr 一句话不再重复状态前缀。
10. 发表意图落盘后（退出码 30）写报告不再调用驱动。
11. 可见范围步骤被遮挡时提到前台一次再重试（流程主体有，这里漏了）。

**必须在真实微信上验证的点（阶段 1 起，单元测试替代不了）**：
1. AT-SPI 直读真实微信：`top_level_role` 与 cua-driver 的窗口范围能否按位置大小匹配上弹窗和选人窗口；cua-driver 与 AT-SPI 各窗口读到的内容对照（含重启微信后朋友圈窗口）。
2. 点「不给谁看」单选项的**整行中心**是否能打开选人窗口（探测时点的是行内文字位置）。
3. 第一个选图框一次接受 9 张带引号路径；单张不加引号时的读回形态。
4. `target_occluded` 的真实信封形态（只验证过 `screenshot_context_missing` 的形态）；`bring_to_front` 的"持续激活"需不需要释放。
5. 窗口放置规则（相交判据、`set_window_frame` 读回差 38 像素已容忍）。
6. 长正文时 `_inside` 过滤保留窗口下方控件、最终发表守卫不误拒。
7. 一次尝试的真实耗时（每次读树约 0.6 秒），重试预算是否合理。
8. 微信对长正文的限制（发表时才知道）。
9. surface 前置：`python-gobject` 与 AT-SPI typelib、cua-driver 0.32.0、微信由 `launch_app` 拉起。

**留着的东西**：11 个 Orca 工作树和对应分支（`Ansatz7/wo01-…` 到 `wo11-…`）还在，已无用；删除前先问你。
