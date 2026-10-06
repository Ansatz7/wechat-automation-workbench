# cua-driver 虚拟键盘与 Chromium 物理输入：0.32.0 → 0.33.1 调查

调查日期：2026-10-04。只读查 GitHub 发布说明、tag 源码、本机输入设备；未升级、停启、配置服务，未调用任何 GUI 动作、未操作微信、未安装包。源码浅克隆暂存在 `/tmp/cua-keyboard-research/source`；**实际源码目录是 `libs/cua-driver/rust/`，不是旧名 `cua-driver-rs/`**。

## 总结

**没有证据表明 0.33.1 修复了“Chromium/Electron 收不到物理键盘输入”。** 两个 tag 的 Linux MPX/uinput 输入代码完全相同；0.33.1 发布说明的输入/焦点修复属于 Windows，不是 Linux。[版本比较](https://github.com/trycua/cua/compare/cua-driver-rs-v0.32.0...cua-driver-rs-v0.33.1)

存在非常接近的官方仓库问题 [#3337](https://github.com/trycua/cua/issues/3337)：报告者称残留 XInput master keyboard 导致 Chrome 与物理键盘失联，移除残留 master 后恢复。历史修复 [#3601](https://github.com/trycua/cua/pull/3601) **只修复可证明归属的孤儿设备启动清理，明确说没有复现或证明修复 Chrome 症状**；0.32.0 已包含它。不能把 issue 的报告者解释、本机用户描述或 issue 的 closed 状态当成根因/修复验收。

确定程度：对“这次升级未改变 MPX/uinput 路径”高；对“本机具体故障一定由它导致”低，未做物理键盘复现及升级前后对照。本机调查时 CLI 已显示 **0.33.1**，不是任务背景的 0.32.0；因此此次不能提供 0.32.0 本机基线。

## 1. 各版本发布说明

GitHub releases API 与 release 的 compare 边界确认此区间发布版本为 **0.32.0、0.33.0、0.33.1**，未见 0.32.x 中间发布。

| 版本 / 原文来源 | 输入、焦点等相关原文要点 | 对本问题的意义 |
|---|---|---|
| [0.32.0](https://github.com/trycua/cua/releases/tag/cua-driver-rs-v0.32.0) | “run the cursor event loop when PiP is enabled.” (#4304)；其余是 Windows 安装更新与 macOS 窗口列举等 | 未提 Linux 键盘/uinput/Chromium 物理输入修复 |
| [0.33.0](https://github.com/trycua/cua/releases/tag/cua-driver-rs-v0.33.0) | “let embedding hosts set the macOS key gap.” (#3489，功能非修复)；“map Windows browser window rect into Chromium DIP layout.” (#4506)；“extend first Linux snapshot budget.” (#4375)；“support rotated Hyprland outputs.” (#3969)；“re-resolve visible windows on a stale Space view.” (#4509，macOS) | 分别是 macOS 按键间隔、Windows 浏览器坐标、Linux 首次控件树超时、输出旋转、macOS 窗口重找；不是物理键盘修复 |
| [0.33.1](https://github.com/trycua/cua/releases/tag/cua-driver-rs-v0.33.1) | “drain Windows foreground input before restoring focus.” (#4500)；“keep idle X11 cursor overlays unmapped.” (#4529) | 前者明确 Windows；后者改光标 overlay，不改 Linux 输入设备/焦点路由 |

这三个发布说明均未声称修复 Linux uinput、evdev、libinput、多键盘设备或 Chromium/Electron 的物理按键丢失。

注意：0.33.1 tag 内 `rust/CHANGELOG.md:3–7` 有 **Unreleased** 条目：“deliver X11 key-down before the tap delay and finish background keyboard delivery before closing the input connection.”；它不在 0.33.1 发布说明中，且两个 tag 的输入代码无差异，**不能当成本次已发布修复证据**。[tag 中的 changelog](https://github.com/trycua/cua/blob/cua-driver-rs-v0.33.1/libs/cua-driver/rust/CHANGELOG.md#L3-L9)

## 2. Linux 是否创建虚拟设备、何时创建、可能为何影响物理键盘

以下位置均相对 `libs/cua-driver/rust/crates/platform-linux/src/`，链接固定到 0.33.1（相关 X11 输入文件与 0.32.0 相同）。

### 已读到的源码证据

- **X11 背景输入有 MPX + uinput 路径**：[input/mod.rs:597–709](https://github.com/trycua/cua/blob/cua-driver-rs-v0.33.1/libs/cua-driver/rust/crates/platform-linux/src/input/mod.rs#L597-L709)。`ensure_master_pointer` 先创建 evdev uinput pointer，再 `XIAddMaster` 创建 **X server 的 master pointer + master keyboard 一对**，然后把 uinput slave 接到自己的 master。必须区分：**即使只点击/滚动，XInput 层也会出现额外 master keyboard，但内核层不一定有 uinput keyboard**。
- **内核虚拟键盘按需创建**：[input/mpx_keyboard.rs:287–350](https://github.com/trycua/cua/blob/cua-driver-rs-v0.33.1/libs/cua-driver/rust/crates/platform-linux/src/input/mpx_keyboard.rs#L287-L350)。`ensure_master_keyboard` 调用 `VirtualDeviceBuilder`，宣告 KEY 1…0xff（不含 BTN 范围），设备名结尾 `uinput keyboard`，等待 Xorg/udev/libinput 热插拔后附到自己的 master。`send_steps` 在发送背景按键时调用它。
- **不是守护进程启动就无条件创建**。创建调用在实际 MPX pointer/keyboard 输入路径内；仅启动/只读观测不等于产生该设备。Standalone 启动有孤儿 master **清理**，不是创建：[cua-driver/src/serve.rs:946](https://github.com/trycua/cua/blob/cua-driver-rs-v0.33.1/libs/cua-driver/rust/crates/cua-driver/src/serve.rs#L946)。AT-SPI、PTY、XSendEvent 等路径不一定需要 MPX；并非每次“首次按键/点击”都创建。
- **设备可能长期存在**：[input/mpx_keyboard.rs:651–655](https://github.com/trycua/cua/blob/cua-driver-rs-v0.33.1/libs/cua-driver/rust/crates/platform-linux/src/input/mpx_keyboard.rs#L651-L655) 明确“master pair is retained for reuse”，在 `end_session / idle / startup reap` 清理。`input/mod.rs:163–164` 的 idle TTL 为 1800 秒、检查周期 60 秒。文件头“每次输入后销毁”的注释与实现不一致，应以实现为准。
- **独立焦点**：[input/mpx_keyboard.rs:550–581](https://github.com/trycua/cua/blob/cua-driver-rs-v0.33.1/libs/cua-driver/rust/crates/platform-linux/src/input/mpx_keyboard.rs#L550-L581) 对自己的 master 调 `XISetFocus`，并比较 core focus 是否变化；这只能说明设计意图和检测范围，不能证明所有客户端均兼容多 master。
- **前台 X11 路径是 XTest**，不用这套 uinput master；背景也可能走 XSendEvent、AT-SPI。参见 [tools/impl_.rs:3020–3105](https://github.com/trycua/cua/blob/cua-driver-rs-v0.33.1/libs/cua-driver/rust/crates/platform-linux/src/tools/impl_.rs#L3020-L3105) 与 `input/foreground.rs`、`input/targeted.rs`。
- **Wayland 是另一条路径**：需 native Wayland opt-in `CUA_DRIVER_RS_ENABLE_WAYLAND`；wlroots 的 [wayland/virtual_keyboard.rs:107–153](https://github.com/trycua/cua/blob/cua-driver-rs-v0.33.1/libs/cua-driver/rust/crates/platform-linux/src/wayland/virtual_keyboard.rs#L107-L153) 在 hotkey 调用内连接、`create_virtual_keyboard`、上传 keymap、发送、destroy；不是 `/dev/uinput` 设备。GNOME/KDE 可通过 RemoteDesktop portal/libei 建输入连接，[wayland/libei.rs](https://github.com/trycua/cua/blob/cua-driver-rs-v0.33.1/libs/cua-driver/rust/crates/platform-linux/src/wayland/libei.rs) 的 `OnceLock TX`/worker 按输入请求启动并保持连接。Hyprland 另有插件的隔离键盘实现。**本机快照为 X11/XFCE，不能拿 Wayland 布局/seat 推断解释本机。**

### 原因：哪些有依据、哪些未证实

1. **最贴近的历史报告**：#3337 在 Ubuntu/Xorg-xrdp/XFCE、Chrome 150、cua 0.17/0.21 上报告 master 泄漏、物理输入和 XTest 均失败、移除 master 后即恢复；报告者归因到窗口/master 焦点关系。这是有细节的第一手故障报告，**不是本机复现实验或 Chromium 内部机理证明**。
2. **开发者核实范围**：[#3601](https://github.com/trycua/cua/pull/3601) 在 real Xorg 21.1.11 上核实 SIGTERM/SIGKILL 可留下 master，核实启动清理；同时 GTK fixture 仍能打字。原文：“the original Chrome keyboard symptom is not claimed reproduced or fixed.”、“This is a bounded partial repair.”。本机可能是活跃/残留额外 master 与 Chromium XI2/focus 处理不兼容，但仍是**假设**。
3. **未找到物理键盘独占证据**：所查 `platform-linux/src/input/` 无 `EVIOCGRAB`、物理 evdev `grab_device` 或 `XGrabKeyboard`；孤儿清理使用短时 `XGrabServer`（配对 ungrab）。已有“popup_keyboard_grab”处理描述的是**目标应用菜单持有 grab 导致虚拟输入丢失**，不是 driver 独占主键盘。不能归因为 driver 抢占物理设备。
4. 设备 KEY 范围、warm-up、keymap remap 可影响输入路径，但未发现证明它们使本机所有 Chromium 应用失收的证据；**内核 7.2、libinput、多键盘、键盘布局或 Wayland compositor bug 均未被本次查证确认为原因**。

## 3. 0.33.1 相比 0.32.0 是否改变该行为

对照的准确提交：

- 0.32.0：`58aba84b5b83d77e7e2b0f006547699eb594e50d`
- 0.33.1：`a9baa8d107fba8b0aef5a4ed6233e498e88d14d0`

`git diff 0.32.0 0.33.1 -- libs/cua-driver/rust/crates/platform-linux/src/input` 输出为空，包含 `mod.rs`、`mpx_keyboard.rs`、`mpx_owner.rs`、前台/焦点相关文件；standalone `serve.rs` 也无差异。`mpx_keyboard.rs` 两端 SHA256 均为 `eb11a79b81109f1e27dbcd2f395422eb140a1f4b049b79c049627728e8fdbc37`。

Linux crate 仅四个文件有差异：`overlay.rs`（idle overlay）、`tools/impl_.rs`（首次 snapshot 超时及 capture snapshot 发布）、`wayland/hyprland.rs`、`wayland/mod.rs`（旋转输出）。Hyprland plugin 无差异。没有新禁用虚拟键盘、改 master 归属/焦点、改清理或修复物理键盘接收的代码证据。[完整比较](https://github.com/trycua/cua/compare/cua-driver-rs-v0.32.0...cua-driver-rs-v0.33.1)

容易混淆的**旧修复**：0.24.0 已记录 [76e00c7 / #3601](https://github.com/trycua/cua/commit/76e00c75e81b17f779d56e2aa6b5a27d691066a9)，根据 boot/PID namespace/uid、PID start-time 等，仅清理可证明本地旧 owner 已死的 master。保留 live peer、旧式名字、外域、无法查验 owner 的设备；SIGTERM/SIGKILL 后仍可残留到下一次 standalone 启动。0.32.0 已有，**不是 0.33.1 新修复，也不是完整 Chrome 验收**。[官方说明](https://github.com/trycua/cua/blob/cua-driver-rs-v0.33.1/libs/cua-driver/docs/linux-mpx-recovery.md)

结论：**没有证据表明已修复**；这不等于实测证明新版绝对不能改善任何症状。

## 4. 0.32.0 可否避免

- **未发现专用 `disable virtual keyboard/MPX/uinput` CLI/env/config 开关**。`CUA_MPX_PRESS_MS`、`CUA_MPX_CLICK_GAP_MS` 只是点击时序；`CUA_DRIVER_RS_ENABLE_WAYLAND` 只管 native Wayland opt-in，不是 X11 禁用键盘开关。[0.32.0 input/mod.rs](https://github.com/trycua/cua/blob/cua-driver-rs-v0.32.0/libs/cua-driver/rust/crates/platform-linux/src/input/mod.rs)
- **动作层避免 MPX**：显式 `delivery_mode:"foreground"` 的 X11 输入使用 XTest，或只用 AT-SPI/只读操作；这是绕开创建路径，非已存在 master 的修复。前台会抢焦点，必须先获用户许可；切换某一个动作并不会阻止其他默认背景动作创建设备。[0.32.0 前台路径](https://github.com/trycua/cua/blob/cua-driver-rs-v0.32.0/libs/cua-driver/rust/crates/platform-linux/src/input/foreground.rs)
- **OS 权限限制**：源码检查 `/dev/uinput` 能否 read+write；若不可访问，则不走 MPX/uinput（背景降级 XSendEvent 或拒绝，Chromium 等可能不支持降级）。这是可由编排者评估的进程隔离/权限方案，**本次未修改权限**；不能消除已残留的 XInput master，不推荐全系统 chmod 作为盲目“修复”。[0.32.0 capability probe](https://github.com/trycua/cua/blob/cua-driver-rs-v0.32.0/libs/cua-driver/rust/crates/platform-linux/src/input/mod.rs#L554-L595)
- **已有 KDE X11 自动保护**：检测真实 KDE/Plasma X11 时禁 MPX/uinput，原因为 Qt 热插拔崩溃，不是本机 XFCE/Chromium 症状。不要伪造桌面环境变量充当受支持的关闭选项。[旧实现](https://github.com/trycua/cua/blob/cua-driver-rs-v0.32.0/libs/cua-driver/rust/crates/platform-linux/src/input/mod.rs#L505-L549)
- `--permission-mode standard/bounded/unrestricted` 是授权/风险审批模式，不是输入驱动选择；没有源码证据能单凭这些模式避开 MPX。可以用 policy 禁止相关输入动作，但等于失去那些动作，不能称物理键盘故障修复。[CLI 定义](https://github.com/trycua/cua/blob/cua-driver-rs-v0.32.0/libs/cua-driver/rust/crates/cua-driver/src/cli.rs)

## 5. 本机只读快照与最小对照验证

### 已执行的诊断（不是升级前后测试）

- `uname -r`：`7.2.8-1-cachyos`；环境：`XDG_SESSION_TYPE=x11`、`XDG_CURRENT_DESKTOP=XFCE`。
- `cua-driver --version`：`cua-driver 0.33.1`（只查 CLI，不调用会自动启动服务的 status/doctor/tool）。初次进程查询未见 daemon；后续 **08:29:14 UTC** 有 PID `722901`，命令 `cua-driver serve --socket …/cua-driver.sock`，`/proc/722901/exe` 指向 `…/releases/0.33.1-x86_64-unknown-linux-gnu/cua-driver`。这是调查期间外部状态变化，我未停启/升级。
- 读取 `/proc/bus/input/devices`：未见 `CUA`/`uinput keyboard` 或 `/devices/virtual/input/` 条目；物理 `2.4G Wireless Keyboard` 与 `2.4G Wireless Device` 存在。未把无关设备序列号纳入报告。
- 本机无 `xinput`、`libinput` CLI；未安装。以 Python 标准库 `ctypes` 调系统 `libX11`/`libXi` 的**只读** `XOpenDisplay → XIQueryDevice(XIAllDevices=0) → XIFreeDeviceInfo → XCloseDisplay` 查询：

```text
2 Virtual core pointer   master pointer  attachment=3 enabled=1
3 Virtual core keyboard  master keyboard attachment=2 enabled=1
4 Virtual core XTEST pointer  slave pointer  attachment=2 enabled=1
5 Virtual core XTEST keyboard slave keyboard attachment=3 enabled=1
其余均为物理输入 slaves；键盘 slaves attachment=3。
未见 CUA master、CUA uinput slave 或额外 master pair。
```

**Virtual core / XTEST 是 X server 正常设备，不是 cua 新造设备。** `/proc` 看不到不代表 XInput master 不存在，故两层必须一起检查。此快照只能说明“当时没有这类 CUA 设备”，**不证明触发背景输入后也没有、不证明物理键盘已能打字**；本次未由用户手动输入验收。

### 编排者/用户最小 A/B 流程（本次未执行）

升级/停启仅由编排者按用户授权完成；不要拿微信做测试。保留当前 X session、相同物理键盘、相同 Chromium 与非 Chromium 对照应用，记录 Chromium 使用 X11 还是 native Wayland（不要在升级时同时改变它）。

1. **版本 A 基线**：在 0.32.0 daemon 正常运行、未新增动作时记录时间、CLI 版本、daemon `/proc/<pid>/exe`、下述两层设备清单；用户在 Chromium/Electron 的无发送副作用输入框和非 Chromium 编辑器各用**物理键盘**输入 `cua-physical-123`、Backspace，记录是否显示。不要用自动 type_text 代替物理输入证明。
2. **触发条件必须相同**：在用户授权的临时 GTK 测试窗口，编排者用独立 session 做一次已知走 `mpx_uinput` 的背景按键（若只查 scroll/click，最多证明 pointer/master 路径）。立即再查两层清单，并让用户重复物理输入；记录路由、额外 master/slave、有没有失收。不要只验证 daemon 启动后、从没输入过的状态。
3. **版本 B 重复**：编排者自行升级为 0.33.1 后重复 1、2，尽可能保持相同动作及客户端。需记录升级前旧 master 是否存在、升级后被清理：若仅启动清掉孤儿导致好转，不能把它归为 0.33.1 新修复；旧版已有相同清理。
4. 两版都出现同名/同类虚拟设备且 B 仍丢物理输入：未修复；B 有虚拟设备但可稳定物理输入：只证明该环境这轮通过，**不说明虚拟设备被移除**；两版都未触发 MPX 或 A 未复现：不足以验收这个修复。不要在共享桌面故意 SIGKILL、删除 master、改权限来复现。

只读清单命令（已有工具才运行，不自动安装、不 sudo）：

```sh
uname -r
printf 'session=%s desktop=%s\n' "$XDG_SESSION_TYPE" "$XDG_CURRENT_DESKTOP"
cua-driver --version
pgrep -a -x cua-driver
# 对上面列出的 daemon PID：readlink /proc/<pid>/exe
python3 - <<'PY'
from pathlib import Path
for block in Path('/proc/bus/input/devices').read_text().split('\n\n'):
    if any(s in block.lower() for s in ('cua', 'uinput', '/devices/virtual/input/')):
        print(block)
PY
# 必须再看 X server 层（master 在 /proc 中不可见）
xinput list --short             # 若已安装
libinput list-devices           # 若已安装且当前权限允许；拒绝则记“无权限”
```

当前无 xinput 的本机，可用下面标准库脚本替代 `xinput list`，不创建/删除设备、不发按键：

```sh
python3 - <<'PY'
import ctypes as C, ctypes.util
x = C.CDLL(ctypes.util.find_library('X11'))
xi = C.CDLL(ctypes.util.find_library('Xi'))
class Device(C.Structure):
    _fields_ = [('id', C.c_int), ('name', C.c_char_p), ('use', C.c_int),
                ('attachment', C.c_int), ('enabled', C.c_int),
                ('nclasses', C.c_int), ('classes', C.c_void_p)]
x.XOpenDisplay.argtypes = [C.c_char_p]
x.XOpenDisplay.restype = C.c_void_p
x.XCloseDisplay.argtypes = [C.c_void_p]
xi.XIQueryDevice.argtypes = [C.c_void_p, C.c_int, C.POINTER(C.c_int)]
xi.XIQueryDevice.restype = C.POINTER(Device)
xi.XIFreeDeviceInfo.argtypes = [C.POINTER(Device)]
display = x.XOpenDisplay(None)
if not display:
    raise SystemExit('Cannot open DISPLAY; no conclusion')
try:
    count = C.c_int()
    devices = xi.XIQueryDevice(display, 0, C.byref(count))
    if not devices:
        raise SystemExit('XIQueryDevice failed; no conclusion')
    try:
        for i in range(count.value):
            d = devices[i]
            print(d.id, d.name.decode(errors='replace'),
                  'use=', d.use, 'attachment=', d.attachment, 'enabled=', d.enabled)
    finally:
        xi.XIFreeDeviceInfo(devices)
finally:
    x.XCloseDisplay(display)
# use: 1=master pointer, 2=master keyboard, 3=slave pointer, 4=slave keyboard
PY
```

以上数据没有解释“为什么所有 Chromium 软件而非其他应用”到源码级的完整因果链；仍需用户实际复现、XInput/focus 快照以及客户端版本/后端记录，不能根据传闻直接承诺升级解决。

## 编排者补充：本机实测（2026-10-04，调查报告之后）
- 上面的快照是调查 agent 在守护进程刚重启后拍的，没有 CUA 设备。**之后**用同一个只读 XInput 查询，本机一次看到 **11 对 `CUA v1.…` 主指针＋主键盘**（各带 XTEST 与 uinput 从设备），正好对应 `cua-driver sessions` 里 11 个没结束的 `moments-exec-*` 会话——每次执行脚本一个。
- 对照实验：新开一个会话做一次后台点击，主设备对从 11 变 12；对该会话调用 `end_session` 后回到 11。所以**一个会话的第一次后台输入会在 X 上建一对主设备，会话不结束就一直留着**（空闲 30 分钟才回收）。
- 我们的驱动此前从不结束会话，每次执行和每次重试都留下一对。这与「cua 运行时 Chromium 收不到物理键盘」的症状方向一致，但**因果仍未证实**（没有做物理键盘对照）。
- 已修：`CuaDriver.close()` 在入口 `finally` 里结束本次用过的所有会话（尽力而为，不影响发布结果）。实测一次 S5 预览前后主设备对数不增加。
- 仍待用户验证：旧的残留会在空闲 30 分钟后被回收；回收完后，请用 Chromium 内核软件试试物理键盘是否恢复。
