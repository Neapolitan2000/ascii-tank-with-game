#!/usr/bin/env bash
# ASCII Tank 每周一次 GitHub 自动更新脚本（防变砖 + 零存档破坏 + 崩溃自动回滚）
set -euo pipefail

CONF_FILE="$HOME/.config/ascii-tank/updater.conf"
APP_DIR="$HOME/ascii-tank"
BACKUP_DIR="$HOME/ascii-tank.last-good"
REPO_CACHE="$HOME/.local/share/ascii-tank/repo"
LOG_FILE="$HOME/.local/share/ascii-tank/updater.log"
FISH_LOG="$HOME/ascii-fish.log"

mkdir -p "$(dirname "$LOG_FILE")" "$(dirname "$REPO_CACHE")"

log() {
    printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG_FILE"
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

# 1. 等待网络就绪（开机后 Wi-Fi 可能需 10~45 秒连上；若直连不通但本机开着 Clash Verge 7897 端口则自动借用）
net_ok=0
for _ in 1 2 3 4 5 6; do
    if git ls-remote --heads "$REPO_URL" "$BRANCH" >/dev/null 2>&1; then
        net_ok=1
        break
    fi
    if [[ -z "${https_proxy:-}" ]] && (exec 3<>/dev/tcp/127.0.0.1/7897) 2>/dev/null; then
        exec 3>&-
        export http_proxy="http://127.0.0.1:7897" https_proxy="http://127.0.0.1:7897"
        if git ls-remote --heads "$REPO_URL" "$BRANCH" >/dev/null 2>&1; then
            net_ok=1
            break
        fi
    fi
    sleep 10
done

if [[ $net_ok -ne 1 ]]; then
    log "无法访问远端仓库 $REPO_URL（可能当前离线），静默退出，保持现有鱼缸不变。"
    exit 0
fi

# 2. 首次克隆或增量拉取到独立缓存仓库
if [[ ! -d "$REPO_CACHE/.git" ]]; then
    log "首次克隆仓库 $REPO_URL ($BRANCH) ..."
    rm -rf "$REPO_CACHE"
    git clone --depth 1 --branch "$BRANCH" "$REPO_URL" "$REPO_CACHE"
    remote_rev="$(git -C "$REPO_CACHE" rev-parse HEAD)"
    local_rev=""
else
    local_rev="$(cat "$APP_DIR/.deployed_rev" 2>/dev/null || true)"
    git -C "$REPO_CACHE" fetch --depth 1 origin "$BRANCH"
    remote_rev="$(git -C "$REPO_CACHE" rev-parse FETCH_HEAD)"
    if [[ -n "$local_rev" && "$local_rev" == "$remote_rev" ]]; then
        log "当前已是最新版本 ($local_rev)，无需更新。"
        exit 0
    fi
    git -C "$REPO_CACHE" checkout -q -f FETCH_HEAD
fi

log "发现新版本：$remote_rev（旧版本：${local_rev:-unknown}），开始预检..."

# 3. 预检：语法编译 + 核心单元测试 + 无头自检（任何一项失败立刻中止，绝不破坏现网！）
if [[ ! -f "$REPO_CACHE/fish.py" || ! -d "$REPO_CACHE/tank" ]]; then
    log "预检失败：仓库根目录缺少 fish.py 或 tank/，中止更新。"
    exit 1
fi

if ! /usr/bin/python3 -m py_compile "$REPO_CACHE/fish.py" "$REPO_CACHE"/tank/*.py; then
    log "预检失败：Python 语法检查未通过，中止更新。"
    exit 1
fi

if [[ -d "$REPO_CACHE/tests" ]]; then
    if ! (cd "$REPO_CACHE" && /usr/bin/python3 -m unittest discover -s tests -p "test_*.py" -q); then
        log "预检失败：核心单元测试未通过，中止更新。"
        exit 1
    fi
fi

if ! (cd "$REPO_CACHE" && SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy /usr/bin/python3 fish.py --self-test | grep -q "SELF_TEST_OK"); then
    log "预检失败：无头渲染冒烟自检未通过，中止更新。"
    exit 1
fi

log "预检全部通过，备份当前版本并部署新代码（存档 ~/.local/share/ascii-tank/state.json 保持不动）..."

# 4. 备份当前运行版 -> last-good
if [[ -d "$APP_DIR" ]]; then
    rm -rf "$BACKUP_DIR"
    cp -a "$APP_DIR" "$BACKUP_DIR"
fi

# 5. 部署新代码到 ~/ascii-tank（使用临时目录切换，降低半写风险）
STAGE_DIR="$HOME/ascii-tank.staging"
rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR"
cp -a "$REPO_CACHE/fish.py" "$STAGE_DIR/fish.py"
cp -a "$REPO_CACHE/tank" "$STAGE_DIR/tank"
printf '%s\n' "$remote_rev" > "$STAGE_DIR/.deployed_rev"

rm -rf "$APP_DIR"
mv "$STAGE_DIR" "$APP_DIR"

# 同步更新本地 updater 与每日存档同步脚本（若仓库里有新版）
if [[ -f "$REPO_CACHE/deploy/ascii-tank-updater.sh" ]]; then
    install -m 755 "$REPO_CACHE/deploy/ascii-tank-updater.sh" "$HOME/.local/bin/ascii-tank-updater.sh"
fi
if [[ -f "$REPO_CACHE/deploy/ascii-tank-state-sync.sh" ]]; then
    install -m 755 "$REPO_CACHE/deploy/ascii-tank-state-sync.sh" "$HOME/.local/bin/ascii-tank-state-sync.sh"
fi

# 6. 寻找 Wayland 桌面会话并平滑重启鱼缸（带 6 秒健康守卫与自动回滚）
launch_fish() {
    local uid runtime sock
    uid="$(id -u)"
    runtime="/run/user/$uid"
    sock="$(find "$runtime" -maxdepth 1 -name 'wayland-*' -type s 2>/dev/null | head -n 1 || true)"
    if [[ -z "$sock" ]]; then
        log "未检测到活跃 Wayland 桌面会话，新版本将在下次开机进入桌面时自动生效。"
        return 0
    fi
    XDG_RUNTIME_DIR="$runtime" WAYLAND_DISPLAY="$(basename "$sock")" SDL_VIDEODRIVER="wayland" \
        nohup /usr/bin/python3 "$HOME/ascii-fish.py" </dev/null >> "$FISH_LOG" 2>&1 &
    local pid=$!
    sleep 6
    if kill -0 "$pid" 2>/dev/null; then
        log "新版鱼缸已健康启动 (PID=$pid, rev=$remote_rev)。"
        return 0
    fi
    return 1
}

# 先发 SIGTERM 让旧鱼缸优雅原子落盘退出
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
    exit 1
fi
