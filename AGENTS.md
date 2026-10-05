# Agent instructions

接手任何模块前，先读 `docs/PROJECT_OVERVIEW.md`，按其共享入口读取项目总览及当前模块 issue（含评论），再确认当前分支、工作树范围及对应模块的规划和最新验收记录。三个模块是当前规划，图文和微信是当前试点，不是产品的永久边界。工作树之间的文件不会自动同步。

## 协作与安全

- 中文沟通；先对齐需求再动手。Git 操作用大白话说明，只在用户明确要求时提交。
- 保留各模块已有安全限制。发表、启用定时、操作真实微信、推送和部署须遵守对应授权；项目规划不是操作授权。
- 操作真实微信前，读取当前分支的操作规范和验收约束；缺少规范或授权时先询问用户。
- 公共文档和 Issues 不记录业务素材内容、客户消息、运行数据库内容或凭据。保持已有的数据访问限制。
- 同步公共文档时保留各开发分支的专属规则，不用本文件整体覆盖它们。

## Agent skills

### Issue tracker

全项目使用 GitHub Issues；操作与旧规划衔接规则见 `docs/agents/issue-tracker.md`。

### Triage labels

使用五个默认分类标签，映射见 `docs/agents/triage-labels.md`。

### Domain docs

采用单一领域文档结构；探索代码前按 `docs/agents/domain.md` 读取词汇表和相关 ADR。

## Linux 微信朋友圈执行层

`replica/linux_exec/` 与 `replica/post_moments_linux.py` 是模块二的 Linux 执行层，已合入本分支。动手前读 `docs/LINUX_EXECUTOR_RULES.md`（红线、执行层契约、命令、部署规则）和 `docs/LINUX_WECHAT_UI.md`（微信界面的已验证经验）。真实微信、发表测试、定时和部署的授权规则以前者为准。
