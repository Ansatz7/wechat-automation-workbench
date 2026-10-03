# Linux迁移与已有仓库整合

## 先区分开发主机和微信执行设备

工作台HTTP、SQLite存储、前端、素材配置与转换脚本主要是跨平台Python。
执行入口使用Windows UI Automation、pywin32、Windows SDK等；复制代码并不能让Linux微信窗口接受这些调用。
本次未对真实Linux桌面或Linux微信做发送测试。

推荐先让Linux负责开发与素材管理，Windows继续负责已验证的微信执行。下一阶段再设计明确的执行服务接口，将任务ID、正文、图片、可见范围、幂等和执行回执传给Windows工作节点。
当前仓库尚没有这种远程执行接口，不能仅修改一个地址就完成分布式发送。
如果最终全部部署原生Linux设备，需要单独实现Linux执行后端，并验证微信版本、X11/Wayland、可见登录桌面与长时运行。

## Linux第一步

1. 克隆本仓库，在干净Python 3.10+环境中运行素材工具和工作台测试。
2. 运行 `python tools/build_panel_import.py` 恢复12条未发表记录的正文为未排期草稿；不要自动恢复历史发送时间。
3. 图片绝对路径由本机生成；导入文件中的路径指向运行工作台的主机，手机/浏览器选择文件不代表自动上传图片到主机。
4. 仅进行界面和队列开发，Linux执行层完成前保持定时关闭，不使用发送/联系人查找来验证。
5. 从 `replica` 运行 `python -m unittest discover -s moments_panel/tests` 与 `python -m unittest discover -s message_panel/tests`。

不在Linux执行 `pip install -e replica`：其原依赖包含Windows专用包。原安装方式用于Windows执行设备。
此迁移包不包括现有Windows虚拟环境，目标机器需重新建环境。

## 与 wechat-container-lab 整合

个人已有私有仓库 `Ansatz7/wechat-container-lab`，它已有Docker/Compose、container、experiments等Linux实验结构。
本次另建完整应用仓库，未改动它，也未假定它已能执行当前Windows自动化。

可先并排克隆两个仓库，比较Linux实验代码与本包的入口。
如需要明确版本关联，在已有仓库的新功能分支执行：

```bash
git submodule add https://github.com/Ansatz7/wechat-automation-workbench.git vendor/wechat-automation-workbench
git commit -m "Add workbench source for migration development"
```

这样保持两套历史与许可证，不会把已有container目录覆盖。私有子模块拉取需要目标主机GitHub访问权限。
若选择复制合并，应只挑选要迁入的模块和素材，保留来源与许可，并明确哪套配置作为唯一维护版本。

## 长期部署下一阶段

- 拆分任务控制层与平台执行接口，先验证一条文本+图片+排除标签任务。
- 多设备任务归属、幂等去重、失败回执和不确定发表状态必须有明确规则。
- Linux服务采用systemd或已有容器流程；GUI执行仍需要受支持的实际桌面环境，容器启动成功不代表能操作微信。
- 任务数据库和业务素材做好独立备份；队列数据库仍不进Git。
- 远程访问可继续Tailscale Serve并配置自己的准确HTTPS源；不要把示例域名当目标设备配置。

原 `migrate_source.py` 默认来源仍是Windows OneDrive路径，只作为原始迁移记录工具；Linux不需再次访问它。素材已随仓库迁入。
