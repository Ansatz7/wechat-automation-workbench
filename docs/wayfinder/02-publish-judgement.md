---
type: grilling
status: closed
claimed_by: user+claude
blocked_by: []
---
# 发表成功的判定

## Question
点了最终「发表」后，Linux 执行层凭什么判断 `published=true`？

## Resolution
编辑页关闭，并且朋友圈窗口回到动态列表。判不准就报「不确定」错误并标记已点过发表，交给 ADR 0002 的核对流程；不去「我的朋友圈」里找新帖（发表有延迟，容易误判）。
