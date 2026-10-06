#!/usr/bin/env bash
# surface 桌面登录后，把执行层需要的两样东西拉起来：cua-driver 守护进程和微信。
#
#   wechat-session-start.sh             执行一次（给 XFCE 自启动用）；已在运行的不动，可重复执行
#   wechat-session-start.sh --dry-run   只说明会做什么，不启动任何东西
#   wechat-session-start.sh install     写入 ~/.config/autostart/ 的自启动条目
#   wechat-session-start.sh uninstall   删掉该条目
#
# 约束（见 docs/LINUX_EXECUTOR_RULES.md）：
# - 微信必须由 cua-driver 的 launch_app 拉起，否则读不到控件；
# - 只在微信不存在时才拉起，不会关闭、重启已在运行的微信；
# - 不处理登录：重启后若要扫码或手机确认，只记日志，由人完成；
# - 不碰账号数据目录（~/.xwechat），不碰发布台、定时开关和仓库。
set -u

CUA="${CUA_DRIVER:-$HOME/.local/bin/cua-driver}"
WECHAT="${WECHAT_LAUNCHER:-$HOME/.local/bin/wechat}"
SOCKET="${CUA_SOCKET:-$HOME/.cache/cua-driver/cua-driver.sock}"
STATE_DIR="$HOME/.cache/cua-driver"
LOG="$STATE_DIR/autostart.log"
ENTRY="$HOME/.config/autostart/wechat-surface-session.desktop"
SELF="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"
DRY_RUN=0

log() { printf '%s %s\n' "$(date '+%F %T')" "$*" | tee -a "$LOG" >&2; }

# 等条件成立，最多 $2 秒；$1 是描述，其余是检测命令。
wait_for() {
    local what="$1" limit="$2" waited=0; shift 2
    until "$@"; do
        [ "$waited" -ge "$limit" ] && { log "等待超时（${limit} 秒）：$what"; return 1; }
        sleep 1; waited=$((waited + 1))
    done
}

daemon_running() { "$CUA" status 2>&1 | grep -q 'daemon is running'; }
wechat_pid()     { pgrep -u "$USER" -x wechat | head -1; }
a11y_enabled()   {
    gdbus call --session --dest org.a11y.Bus --object-path /org/a11y/bus \
        --method org.freedesktop.DBus.Properties.Get org.a11y.Status IsEnabled 2>/dev/null \
        | grep -q 'true'
}

install_entry() {
    mkdir -p "$(dirname "$ENTRY")"
    cat > "$ENTRY" <<EOF
[Desktop Entry]
Type=Application
Name=Surface WeChat session (cua-driver + WeChat)
Exec=bash $SELF
OnlyShowIn=XFCE;
Terminal=false
NoDisplay=true
X-GNOME-Autostart-Delay=10
EOF
    echo "已写入 $ENTRY（登录桌面后延迟 10 秒执行 $SELF）"
}

case "${1:-}" in
    install)   install_entry; exit 0 ;;
    uninstall) rm -f "$ENTRY"; echo "已删除 $ENTRY"; exit 0 ;;
    --dry-run) DRY_RUN=1 ;;
    "")        ;;
    *)         echo "用法：$0 [--dry-run|install|uninstall]" >&2; exit 2 ;;
esac

mkdir -p "$STATE_DIR"
exec 9>"$STATE_DIR/autostart.lock"
flock -n 9 || { log "另一个实例正在运行，退出"; exit 0; }

# 与 surface-xfce-session-init 用同一份会话环境（里面只在 XFCE 的 X11 登录里生效）。
[ -r "$HOME/.config/surface-xfce/environment.sh" ] && . "$HOME/.config/surface-xfce/environment.sh"

if [ -z "${DISPLAY:-}" ]; then
    log "没有 DISPLAY：不在桌面会话里，退出（请从桌面自启动或桌面终端运行）"
    exit 1
fi
[ -x "$CUA" ]    || { log "找不到 cua-driver：$CUA"; exit 1; }
[ -x "$WECHAT" ] || { log "找不到微信启动脚本：$WECHAT"; exit 1; }

# 1) 等 surface-xfce-session-init 打开无障碍（它与本脚本是并行的自启动项）。
if a11y_enabled; then :; else
    [ "$DRY_RUN" = 1 ] && log "[dry-run] 无障碍总线尚未启用，将等待最多 60 秒" \
        || wait_for "无障碍总线启用" 60 a11y_enabled || exit 1
fi

# 2) cua-driver 守护进程。
if daemon_running; then
    log "cua-driver 守护进程已在运行，不动"
elif [ "$DRY_RUN" = 1 ]; then
    log "[dry-run] 将启动：$CUA serve --socket $SOCKET"
else
    log "启动 cua-driver 守护进程"
    setsid nohup "$CUA" serve --socket "$SOCKET" >> "$STATE_DIR/serve.log" 2>&1 < /dev/null &
    wait_for "cua-driver 守护进程就绪" 30 daemon_running || exit 1
fi

# 3) 微信：不存在才拉起；已存在只检查是不是 cua-driver 拉起的。
pid="$(wechat_pid)"
if [ -n "$pid" ]; then
    parent="$(ps -o comm= -p "$(ps -o ppid= -p "$pid" | tr -d ' ')" 2>/dev/null | tr -d ' ')"
    if [ "$parent" = "cua-driver" ]; then
        log "微信已在运行（pid $pid，由 cua-driver 拉起），不动"
    else
        log "警告：微信已在运行（pid $pid）但不是由 cua-driver 拉起（父进程：${parent:-未知}）；"\
"执行层可能读不到控件。脚本不会关闭它，需要人工决定是否重启。"
    fi
    exit 0
fi

if [ "$DRY_RUN" = 1 ]; then
    log "[dry-run] 没有微信进程，将用 cua-driver launch_app 拉起：$WECHAT"
    exit 0
fi
label="autostart-$$"
log "没有微信进程，用 cua-driver launch_app 拉起"
"$CUA" launch_app "{\"name\":\"$WECHAT\",\"session\":\"$label\"}" >> "$STATE_DIR/serve.log" 2>&1
"$CUA" end_session "{\"session\":\"$label\"}" > /dev/null 2>&1
wait_for "微信进程出现" 30 wechat_pid || exit 1
pid="$(wechat_pid)"
if tr '\0' '\n' < "/proc/$pid/environ" 2>/dev/null | grep -qx 'ACCESSIBILITY_ENABLED=1'; then
    log "微信已拉起（pid $pid），无障碍环境变量正常。登录状态未检查：如停在登录页，需要人扫码或在手机上确认"
else
    log "警告：微信已拉起（pid $pid），但环境里没有 ACCESSIBILITY_ENABLED=1，控件可能读不到"
fi
