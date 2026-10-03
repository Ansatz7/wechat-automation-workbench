# Windows 微信朋友圈快速验证

日期：2026-09-23

## 环境与源码

- 微信：4.1.13.65，C:\Program Files\Tencent\Weixin\Weixin.exe
- Python：3.12.8
- 原项目已克隆到 D:\weichat_auto_win\upstream
- 源码提交：9f322dae0841efe073f4c779dc621734640c8343

## 实测结果

1. 微信已登录，可以通过截图定位点击“发现 → 朋友圈”。
2. 朋友圈显示在主窗口内部，未出现原代码期待的独立朋友圈窗口。
3. 主窗口和朋友圈的 UIA 树仅返回 Window 微信，以及 Pane Weixin、Pane MMUIRenderSubWindowHW。没有朋友圈按钮、正文编辑框或发表按钮。
4. 点击朋友圈右上角相机，可以打开 Windows“选择文件”对话框。该系统对话框暴露文件名编辑框和打开按钮，证明本次 UIA 并非全局不可用。
5. 已生成不含个人信息的测试图 test-preview.png。Computer Use 在尝试写入文件路径时返回控件不可设置或缓存控件不可用，未确认选图成功，未进入带图正文预览。
6. 未点击最终“发表”，未发布内容。未安装或调用 pyweixin 的 post_moments()。

## 源码对照与结论

- WeChatTools.py:959-960：open_moments 依赖 SideBar.Moments UIA 控件与独立朋友圈窗口。
- WeChatAuto.py:2376-2394：post_moments 依赖发表按钮、SnsPublishPanel 与 mmui::XValidatorTextEdit，最后直接点击发表，没有预览开关。
- 当前暴露的控件树不足以满足上述选择器；不能据此宣称原库已兼容或发帖已验证成功。
- 本次为 Windows UIA 前置条件实测和源码对照，不是原库运行成功测试。

## 下一步

优先恢复微信内部 UIA，再检查新版内嵌朋友圈的选择器。仓库 Weixin4.0.md 提到登录前启动讲述人并维持五分钟以上的经验方法，但本次未尝试，也不保证对 4.1.13.65 有效。若控件恢复，仍需调整原库对独立窗口的假设，并为发布流程增加停在发表前的选项。
