# 微信自动化工作台与素材库

当前 Windows 微信项目的完整源码与素材迁移包，用于在 Linux 主机继续开发和整合。
包含朋友圈发布台、消息工作台、Windows 微信执行组件、上游支持工具及20篇文案/24张素材图片。

**当前微信点击、读取和发送执行层依赖 Windows。Linux 可运行素材工具与工作台界面用于开发，原生 Linux 微信执行尚未实现。**
本仓库为私有仓库，含业务素材；原项目实时队列、聊天数据库和解密密钥未提交。

## 目录

| 目录 | 内容 |
| --- | --- |
| `replica/moments_panel/` | 朋友圈发布台：导入、编辑、队列选择、批量操作、排期、定时与立即发送 |
| `replica/message_panel/` | 消息工作台：联系人查询、文本预览、人工确认发送及排期 |
| `replica/post_moments.py`、`send_message.py` | Windows 微信执行入口与发送前校验 |
| `replica/wechatauto/` | 微信 UI、消息/媒体、朋友圈、数据库读取等底层模块 |
| `upstream/` | pywechat/pyweixin 上游源码、MCP、Skill、辅助工具、示例和说明书 |
| `moments_library/` | 原文案、图片、素材目录、标签词表、帖子组合配置和导入生成器 |
| `migration/` | 发布台保存后的正文快照；保留与 TXT 不一致的编辑内容 |
| `tools/` | 跨机器重建图片绝对路径及未排期导入文件 |
| `verification/` | 原验证脚本与记录；历史记录不代表 Linux 已通过验证 |
| `docs/` | 上传范围、功能清单、Linux 迁移步骤、源码来源及 SHA256 清单 |

## 在 Windows 运行

在仓库根目录执行（Python 3.10+，需登录且可见的 Windows 微信桌面）：

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .\replica
cd replica
..\.venv\Scripts\python.exe -m moments_panel.server
# 另一个终端，同样从 replica 目录启动：
..\.venv\Scripts\python.exe -m message_panel.server
```

朋友圈发布台默认地址 `http://127.0.0.1:17865/`，消息工作台 `http://127.0.0.1:17866/`。
微信版本、桌面状态和联系人/标签必须在目标机器重新验证；不要从历史排期恢复自动发送。

## 在 Linux 开发

```bash
git clone https://github.com/Ansatz7/wechat-automation-workbench.git
cd wechat-automation-workbench
python3 -m venv .venv
source .venv/bin/activate
python moments_library/build_import.py --mode review
python tools/build_panel_import.py
cd replica
python -m moments_panel.server --no-browser
```

素材转换和工作台核心使用 Python 标准库，不需要先安装 Windows 执行层依赖。
Linux 上暂时只用导入、编辑和队列管理；立即发送/定时执行/联系人查询依赖 Windows 执行入口，尚不能在 Linux 完成。
消息界面可另开终端从 `replica` 执行 `python -m message_panel.server`。

## 素材与最新正文

- `moments_library/配置/素材目录.json`：素材 ID、相对路径、标签、关联案例及可复用信息。
- `moments_library/配置/帖子配置.json`：组合文案和多张图片，设置可见范围与时间。现有20篇默认排除微信标签“不给看”。
- `python moments_library/build_import.py --mode review`：从原素材生成未排期草稿；默认跳过已执行待核对的记录。
- `python tools/build_panel_import.py`：从发布台最新保存正文生成未排期草稿，默认跳过7条已发表历史记录。
- 发布台编辑保存在自己的数据库中，不自动写回原 TXT；发送使用已保存的任务正文。两类导入文件不要重复导入同一帖子。
- 原排期已经有过去日期，需重新配置。P010、P014、P020 有成绩/正文事实冲突，应按原核对清单审核。

## 文档与许可

参见 [上传范围](docs/UPLOAD_SCOPE.md)、[功能清单](docs/FEATURES.md)、[Linux迁移](docs/LINUX_MIGRATION.md)。
`replica` 保留原 Apache-2.0 许可，`upstream` 保留 LGPL-2.1 许可及其他随附许可。
素材及本项目新增业务配置不因保存到本仓库而变成可公开分发内容；开源发布前应另行处理素材和组件许可。
