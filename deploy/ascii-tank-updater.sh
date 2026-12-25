#!/usr/bin/env bash
# ASCII Tank 开机轻量对账与自动更新脚本（单向读 main + 回执写 tank-state，零冲突防变砖）
set -euo pipefail

CONF_FILE="$HOME/.config/ascii-tank/updater.conf"
APP_DIR="$HOME/ascii-tank"
BACKUP_DIR="$HOME/ascii-tank.last-good"
REPO_CACHE="$HOME/.local/share/ascii-tank/repo"
LOG_FILE="$HOME/.local/share/ascii-tank/updater.log"
FISH_LOG="$HOME/ascii-fish.log"
STATE_SYNC_BIN="$HOME/.local/bin/ascii-tank-state-sync.sh"

mkdir -p "$(dirname "$LOG_FILE")" "$(dirname "$REPO_CACHE")"

log() {
    printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG_FILE"
}

report_status() {
    local st="$1" dep="$2" tgt="$3" msg="$4"
    if [[ -x "$STATE_SYNC_BIN" ]]; then
        "$STATE_SYNC_BIN" --report-update "$st" "$dep" "$tgt" "$msg" || true
    fi
}

if [[ ! -f "$CONF_FILE" ]]; then
    log "未找到配置文件 $CONF_FILE，跳过本次更新。"
    exit 0
fi

# shellcheck disable=SC1090
source "$CONF_FILE"

REPO_URL="${REPO_URL:-}"
BRANCH="${BRANCH:-main}"

if [[ -z "$REPO_URL" ]]; then
    log "REPO_URL 为空，尚未绑定 GitHub 仓库，跳过本次更新。"
    exit 0
fi

# 1. 仅用 1KB 的 git ls-remote 探测网络并读取远端 main 最新 commit（支持 Clash Verge 7897 兜底）
remote_rev=""
for _ in 1 2 3 4 5 6; do
    if line="$(git ls-remote --heads "$REPO_URL" "$BRANCH" 2>/dev/null)" && [[ -n "$line" ]]; then
        remote_rev="$(awk '{print $1}' <<< "$line")"
        break
    fi
    if [[ -z "${https_proxy:-}" ]] && (exec 3<>/dev/tcp/127.0.0.1/7897) 2>/dev/null; then
        exec 3>&-
        export http_proxy="http://127.0.0.1:7897" https_proxy="http://127.0.0.1:7897"
        if line="$(git ls-remote --heads "$REPO_URL" "$BRANCH" 2>/dev/null)" && [[ -n "$line" ]]; then
            remote_rev="$(awk '{print $1}' <<< "$line")"
            break
        fi
    fi
    sleep 10
done

if [[ -z "$remote_rev" ]]; then
    log "当前离线或无法访问 $REPO_URL，静默退出。"
    exit 0
fi

local_rev="$(cat "$APP_DIR/.deployed_rev" 2>/dev/null || true)"
if [[ -n "$local_rev" && "$local_rev" == "$remote_rev" ]]; then
    # 已是最新提交，1 秒静默退出，不下载代码也不重启鱼缸
    exit 0
fi

log "检测到新提交：$remote_rev（当前：${local_rev:-unknown}），开始拉取..."

# 2. 拉取新代码到独立缓存仓库
if [[ ! -d "$REPO_CACHE/.git" ]]; then
    rm -rf "$REPO_CACHE"
    git clone --depth 1 --branch "$BRANCH" "$REPO_URL" "$REPO_CACHE"
else
    git -C "$REPO_CACHE" fetch --depth 1 origin "$BRANCH"
    git -C "$REPO_CACHE" checkout -q -f FETCH_HEAD
fi
remote_rev="$(git -C "$REPO_CACHE" rev-parse HEAD)"

# 3. 检查可选发布闸门 release.json（若显式设 auto_update=false 则暂缓发版）
if [[ -f "$REPO_CACHE/release.json" ]]; then
    allow="$(/usr/bin/python3 -c 'import json,sys; d=json.load(open(sys.argv[1],encoding="utf-8")); print("1" if d.get("auto_update", True) else "0")' "$REPO_CACHE/release.json" 2>/dev/null || echo "1")"
    if [[ "$allow" != "1" ]]; then
        log "release.json 中 auto_update=false，暂缓本次升级 ($remote_rev)。"
        report_status "paused" "${local_rev:-unknown}" "$remote_rev" "release.json 暂缓发布，保持旧版运行"
        exit 0
    fi
fi

# 4. 预检：语法编译 + 核心单元测试 + 无头渲染冒烟自检（任何一项失败均不覆盖并上报回执）
if [[ ! -f "$REPO_CACHE/fish.py" || ! -d "$REPO_CACHE/tank" ]]; then
    log "预检失败：仓库根目录缺少 fish.py 或 tank/。"
    report_status "failed_preflight" "${local_rev:-unknown}" "$remote_rev" "预检失败：缺少 fish.py 或 tank/"
    exit 1
fi

if ! /usr/bin/python3 -m py_compile "$REPO_CACHE/fish.py" "$REPO_CACHE"/tank/*.py; then
    log "预检失败：Python 语法检查未通过。"
    report_status "failed_preflight" "${local_rev:-unknown}" "$remote_rev" "预检失败：Python 语法编译未通过"
    exit 1
fi

if [[ -d "$REPO_CACHE/tests" ]]; then
    if ! (cd "$REPO_CACHE" && /usr/bin/python3 -m unittest discover -s tests -p "test_*.py" -q); then
        log "预检失败：核心单元测试未通过。"
        report_status "failed_preflight" "${local_rev:-unknown}" "$remote_rev" "预检失败：核心单元测试未通过"
        exit 1
    fi
fi

if ! (cd "$REPO_CACHE" && SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy /usr/bin/python3 fish.py --self-test | grep -q "SELF_TEST_OK"); then
    log "预检失败：无头渲染冒烟自检未通过。"
    report_status "failed_preflight" "${local_rev:-unknown}" "$remote_rev" "预检失败：无头渲染自检未通过"
    exit 1
fi

log "预检全部通过，备份当前版本并部署新代码（存档保持不动）..."

# 5. 备份当前运行版 -> last-good
if [[ -d "$APP_DIR" ]]; then
    rm -rf "$BACKUP_DIR"
    cp -a "$APP_DIR" "$BACKUP_DIR"
fi

# 6. 部署新代码到 ~/ascii-tank
STAGE_DIR="$HOME/ascii-tank.staging"
rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR"
cp -a "$REPO_CACHE/fish.py" "$STAGE_DIR/fish.py"
cp -a "$REPO_CACHE/tank" "$STAGE_DIR/tank"
printf '%s\n' "$remote_rev" > "$STAGE_DIR/.deployed_rev"

rm -rf "$APP_DIR"
mv "$STAGE_DIR" "$APP_DIR"

# 同步更新本地更新器、存档同步脚本与 timer 定义
if [[ -f "$REPO_CACHE/deploy/ascii-tank-updater.sh" ]]; then
    install -m 755 "$REPO_CACHE/deploy/ascii-tank-updater.sh" "$HOME/.local/bin/ascii-tank-updater.sh"
fi
if [[ -f "$REPO_CACHE/deploy/ascii-tank-state-sync.sh" ]]; then
    install -m 755 "$REPO_CACHE/deploy/ascii-tank-state-sync.sh" "$HOME/.local/bin/ascii-tank-state-sync.sh"
fi
if [[ -f "$REPO_CACHE/deploy/ascii-tank-update.timer" ]]; then
    install -m 644 "$REPO_CACHE/deploy/ascii-tank-update.timer" "$HOME/.config/systemd/user/ascii-tank-update.timer"
    systemctl --user daemon-reload >/dev/null 2>&1 || true
fi

# 7. 平滑重启鱼缸（带 6 秒健康守卫与自动回滚）
NEW_PID=""
launch_fish() {
    local uid runtime sock
    uid="$(id -u)"
    runtime="/run/user/$uid"
    sock="$(find "$runtime" -maxdepth 1 -name 'wayland-*' -type s 2>/dev/null | head -n 1 || true)"
    if [[ -z "$sock" ]]; then
        log "未检测到活跃 Wayland 桌面会话，新版本将在进入桌面时生效。"
        NEW_PID="pending_gui"
        return 0
    fi
    XDG_RUNTIME_DIR="$runtime" WAYLAND_DISPLAY="$(basename "$sock")" SDL_VIDEODRIVER="wayland" \
        nohup /usr/bin/python3 "$HOME/ascii-fish.py" </dev/null >> "$FISH_LOG" 2>&1 &
    local pid=$!
    sleep 6
    if kill -0 "$pid" 2>/dev/null; then
        NEW_PID="$pid"
        log "新版鱼缸已健康启动 (PID=$pid, rev=$remote_rev)。"
        return 0
    fi
    return 1
}

if pgrep -f "$HOME/ascii-fish\.py" >/dev/null 2>&1; then
    pkill -TERM -f "$HOME/ascii-fish\.py" || true
    for _ in 1 2 3 4 5; do
        pgrep -f "$HOME/ascii-fish\.py" >/dev/null 2>&1 || break
        sleep 1
    done
fi

if ! launch_fish; then
    log "严重告警：新版鱼缸启动后 6 秒内异常退出！立即自动回滚至 last-good..."
    if [[ -d "$BACKUP_DIR" ]]; then
        rm -rf "$APP_DIR"
        cp -a "$BACKUP_DIR" "$APP_DIR"
        launch_fish || log "回滚后重新拉起失败，请检查 $FISH_LOG。"
    fi
    report_status "rolled_back" "${local_rev:-unknown}" "$remote_rev" "新版启动 6 秒内异常退出，已自动回滚至旧版"
    exit 1
fi

# 8. 上报更新签收回执到 tank-state 分支（绝不触碰 main 分支！）
report_status "updated" "$remote_rev" "$remote_rev" "新版鱼缸已健康启动 (PID=$NEW_PID)"
