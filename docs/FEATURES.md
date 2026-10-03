# 功能实现地图

| 功能 | 实现入口 | 当前边界 |
| --- | --- | --- |
| 朋友圈JSON/Markdown批量导入、文案图片编辑 | moments_panel/formats.py、server.py、static/ | 工作台持久化到自身SQLite；不自动写回素材TXT |
| 队列全选/反选、批量删除与排期调整 | moments_panel/static/app.js、store.py | 草稿、暂停、待发送等状态有各自限制 |
| 定时/立即发送、重启恢复 | moments_panel/server.py、store.py | 定时开关开启且服务持续运行才执行；不恢复中断时不确定的发表请求 |
| 公开/私密/给谁看/不给谁看 | post_moments.py | friend/tag分别处理；按微信真实标签选取成员，标签查找失败停止发表 |
| 写入文案及发表前校验 | post_moments.py | 使用工作台已保存正文生成执行TXT；写入微信后校验 |
| 消息查询、预览、确认发送/排期 | message_panel/、send_message.py | 当前以文本为主；执行前校验目标和编辑版本，成功不等同已读 |
| 桌面互斥 | wechat_desktop_lock.py | 防止两个工作台同时操作同一Windows桌面 |
| 微信底层读取/点击/媒体/朋友圈模块 | wechatauto/ | Windows依赖；模块能力不等同全部已接入两个工作台 |
| 上游微信3.x/4.x、MCP与Skill参考 | upstream/ | 保留支持源码和文档，不是自动替换当前执行后端 |
| 可复用素材标签与帖子组合 | moments_library/配置/、build_import.py | 素材事实、跨案例复用、图片路径和排期需校验 |
| Tailscale远程访问朋友圈工作台 | moments_panel/server.py | 配置明确HTTPS源并用Tailscale Serve；消息工作台未完成同等远程接入 |

客服模型桥接、自动回复扩展见 `message_panel/CUSTOMER_SERVICE_PLAN.md` 和 `MODEL_BRIDGE_CONTRACT.md`，属于设计/未来接入说明。
Linux原生微信执行、Linux常驻服务与跨设备分布式执行尚未实现，本快照不提供自动部署完成承诺。
