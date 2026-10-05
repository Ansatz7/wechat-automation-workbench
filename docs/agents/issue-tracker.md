# Issue tracker: GitHub

## 归属与操作

全项目的新规划、问题和决策统一记录在 `Ansatz7/wechat-automation-workbench` 的 GitHub Issues，跨工作树共享，不属于单一分支。使用 `gh` CLI；以下命令中的 `<repo>` 为 `Ansatz7/wechat-automation-workbench`。

- 创建：`gh issue create --repo <repo> --title "..." --body-file <file>`。
- 读取：`gh issue view <number> --repo <repo> --comments`。
- 查询：`gh issue list --repo <repo> --state open --limit 100 --json number,title,labels,assignees`；完整查询须处理分页。
- 评论：`gh issue comment <number> --repo <repo> --body-file <file>`。
- 标签：`gh issue edit <number> --repo <repo> --add-label "..."` / `--remove-label "..."`。
- 关闭：`gh issue close <number> --repo <repo>`。

技能要求发布到 tracker 时，创建 GitHub issue；要求读取工单时，读取 issue 及评论。对用户展示时以带链接的标题引用工单，不只报编号。

按模块职责组织规划，在地图中注明当前试点与范围。跨模块事项显式关联依赖。未来可能拓展的方向不自动变成开发任务。

配置此 tracker 不代表已创建任何远程 issue 或标签，也不替代远程写操作所需的用户授权。

## Pull requests as a triage surface

**PRs as a request surface: no.**

## 旧规划衔接

Linux 执行层已有 `docs/wayfinder/` 本地 Markdown 地图及工单，位于相关开发分支。原始主分支可能尚未包含这些文件；找不到时到对应分支读取，不能据此认定规划不存在。

保留历史决策和验收记录，不把已完成事项重新打开。迁移前核对原始记录，迁移后在两端明确权威位置和指向关系；同一个答案不维护两份可编辑版本。尚未迁移的旧决策仍以原文件为来源。

## Wayfinding operations

- **Map**：单个 issue，标签 `wayfinder:map`。正文含 Destination、Notes、Decisions so far、Not yet specified、Out of scope。模块地图的终点是本次决策范围，不是整个产品愿景。
- **Child ticket**：标签 `wayfinder:research`、`wayfinder:prototype`、`wayfinder:grilling` 或 `wayfinder:task`。先创建 issue，再用 GitHub sub-issue 关系关联地图：`gh api --method POST repos/<repo>/issues/<map-number>/sub_issues -F sub_issue_id=<child-db-id>`。数据库 id 用 `gh api repos/<repo>/issues/<number> --jq .id` 获取，不是 issue 编号或 node id。
- **Blocking**：使用原生依赖：`gh api --method POST repos/<repo>/issues/<child-number>/dependencies/blocked_by -F issue_id=<blocker-db-id>`。先建所有相关工单，再添加关系。
- **Frontier query**：用 `gh api --paginate repos/<repo>/issues/<map-number>/sub_issues` 读取子工单。筛选开放、无人指派、没有开放阻塞者的工单，按地图子工单顺序选择。必要时查询 `repos/<repo>/issues/<number>/dependencies/blocked_by` 并逐一检查阻塞者状态。
- **Claim**：开始工作前执行 `gh issue edit <number> --repo <repo> --add-assignee @me`；指派就是领取，已有指派的工单不抢领。
- **Resolve**：先评论记录答案，再关闭工单，最后向地图的 Decisions so far 追加标题链接和一句摘要。答案只保存在工单，地图只做索引。
- **并行更新**：修改地图前重新读取最新正文，保留其他会话的更新；检查更新结果，避免用旧快照覆盖并行修改。

仅当确认 tracker 不支持对应原生关系时才降级，不把权限或鉴权错误当作不支持：子工单关系改为地图内任务列表及子工单的 `Part of #<map>`；依赖改为子工单顶部的 `Blocked by: #<number>`。降级时查询须逐项验证工单状态，不能只看正文中的完成标记。
