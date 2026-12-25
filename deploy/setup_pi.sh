#!/usr/bin/env bash
# 一键部署 ASCII Tank v2 到树莓派（含隐性养成引擎、按键关机协同、每周拉代码 + 每日传存档 timer）
# 用法（在 Ubuntu 开发机项目根目录执行）：
#   bash deploy/setup_pi.sh
#   bash deploy/setup_pi.sh --host pyx@192.168.1.110
set -euo pipefail

HOST="${ASCII_TANK_PI:-pyx@neapolitan.local}"
REPO_URL="https://github.com/Neapolitan2000/ascii-tank-with-game.git"
PUSH_URL="git@github.com:Neapolitan2000/ascii-tank-with-game.git"
BRANCH="main"
STATE_BRANCH="tank-state"
ON_PI=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --on-pi) ON_PI=1; shift ;;
        --host) HOST="$2"; shift 2 ;;
        --repo) REPO_URL="$2"; shift 2 ;;
        --push-url) PUSH_URL="$2"; shift 2 ;;
        --branch) BRANCH="$2"; shift 2 ;;
        --state-branch) STATE_BRANCH="$2"; shift 2 ;;
        *) echo "未知参数: $1" >&2; exit 2 ;;
    esac
done

if [[ $ON_PI -eq 0 ]]; then
    cd "$(dirname "$0")/.."
    echo ">>> 正在打包并同步 ASCII Tank v2 到 $HOST ..."
    tar -cf - fish.py tank tests button/{tank_button.py,ascii-tank-button.service} deploy/ |
        ssh "$HOST" 'mkdir -p ~/.cache/ascii-tank-deploy && tar -xf - -C ~/.cache/ascii-tank-deploy'
    exec ssh -t "$HOST" "cd ~/.cache/ascii-tank-deploy && bash deploy/setup_pi.sh --on-pi --repo '$REPO_URL' --push-url '$PUSH_URL' --branch '$BRANCH' --state-branch '$STATE_BRANCH'"
fi

echo ">>> [Pi] 1/6 预检语法与单元测试..."
/usr/bin/python3 -m py_compile fish.py tank/*.py button/tank_button.py
/usr/bin/python3 -m unittest discover -s tests -p "test_*.py" -q
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy /usr/bin/python3 fish.py --self-test | grep -q "SELF_TEST_OK"
echo ">>> [Pi] 预检全部通过！"

echo ">>> [Pi] 2/6 安装鱼缸主程序到 ~/ascii-tank 并保留 ~/ascii-fish.py 自启兼容壳..."
APP_DIR="$HOME/ascii-tank"
BACKUP_DIR="$HOME/ascii-tank.last-good"
if [[ -d "$APP_DIR" ]]; then
    rm -rf "$BACKUP_DIR"
    cp -a "$APP_DIR" "$BACKUP_DIR"
fi
mkdir -p "$APP_DIR"
rm -rf "$APP_DIR/tank"
cp -a fish.py "$APP_DIR/fish.py"
cp -a tank "$APP_DIR/tank"

if [[ -f "$HOME/ascii-fish.py" && ! -e "$HOME/ascii-fish.py.before-v2" ]]; then
    cp -p "$HOME/ascii-fish.py" "$HOME/ascii-fish.py.before-v2"
fi

cat > "$HOME/ascii-fish.py" <<'EOF'
#!/usr/bin/env python3
"""向后兼容启动壳：拉起 ~/ascii-tank/fish.py（保持 labwc 自启配置不变）。"""
import os
import sys

APP_DIR = os.path.expanduser("~/ascii-tank")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from fish import main  # noqa: E402

if __name__ == "__main__":
    main()
EOF
chmod 644 "$HOME/ascii-fish.py"

echo ">>> [Pi] 3/6 更新按键关机协同服务..."
if systemctl list-unit-files ascii-tank-button.service >/dev/null 2>&1 || [[ -f /usr/local/lib/ascii-tank/tank_button.py ]]; then
    sudo install -Dm644 button/tank_button.py /usr/local/lib/ascii-tank/tank_button.py
    sudo install -m644 button/ascii-tank-button.service /etc/systemd/system/
    sudo systemctl daemon-reload
    sudo systemctl restart ascii-tank-button.service || true
    echo "    按键服务已同步更新。"
fi

echo ">>> [Pi] 4/6 生成/检查 GitHub 专用 SSH Deploy Key（走 443 端口抗封锁）..."
mkdir -p "$HOME/.ssh"
chmod 700 "$HOME/.ssh"
SSH_KEY="$HOME/.ssh/id_ed25519_ascii_tank"
if [[ ! -f "$SSH_KEY" ]]; then
    ssh-keygen -t ed25519 -N "" -C "ascii-tank-pi" -f "$SSH_KEY" >/dev/null
fi
if ! grep -q "Host github.com" "$HOME/.ssh/config" 2>/dev/null; then
    cat >> "$HOME/.ssh/config" <<'SSHCONF'

Host github.com
    HostName ssh.github.com
    Port 443
    User git
    IdentityFile ~/.ssh/id_ed25519_ascii_tank
    IdentitiesOnly yes
SSHCONF
    chmod 600 "$HOME/.ssh/config"
fi
echo "    Pi 专用 Deploy Key 公钥："
cat "${SSH_KEY}.pub"

echo ">>> [Pi] 5/6 安装每周代码自动更新 + 每日存档自动上传 timer..."
mkdir -p "$HOME/.local/bin" "$HOME/.config/ascii-tank" "$HOME/.config/systemd/user"
install -m 755 deploy/ascii-tank-updater.sh "$HOME/.local/bin/ascii-tank-updater.sh"
install -m 755 deploy/ascii-tank-state-sync.sh "$HOME/.local/bin/ascii-tank-state-sync.sh"
install -m 644 deploy/ascii-tank-update.service "$HOME/.config/systemd/user/ascii-tank-update.service"
install -m 644 deploy/ascii-tank-update.timer "$HOME/.config/systemd/user/ascii-tank-update.timer"
install -m 644 deploy/ascii-tank-state-sync.service "$HOME/.config/systemd/user/ascii-tank-state-sync.service"
install -m 644 deploy/ascii-tank-state-sync.timer "$HOME/.config/systemd/user/ascii-tank-state-sync.timer"

cat > "$HOME/.config/ascii-tank/updater.conf" <<EOF
# ASCII Tank 每周拉代码 + 每日传存档配置
REPO_URL="${REPO_URL}"
BRANCH="${BRANCH}"
PUSH_URL="${PUSH_URL}"
STATE_BRANCH="${STATE_BRANCH}"
EOF

systemctl --user daemon-reload
systemctl --user enable --now ascii-tank-update.timer
systemctl --user enable --now ascii-tank-state-sync.timer
systemctl --user list-timers 'ascii-tank-*.timer' --no-pager || true

echo ">>> [Pi] 6/6 检查并平滑保持鱼缸运行..."
if ! pgrep -f "$HOME/ascii-fish\.py" >/dev/null 2>&1; then
    RUNTIME="/run/user/$(id -u)"
    SOCK="$(find "$RUNTIME" -maxdepth 1 -name 'wayland-*' -type s 2>/dev/null | head -n 1 || true)"
    if [[ -n "$SOCK" ]]; then
        XDG_RUNTIME_DIR="$RUNTIME" WAYLAND_DISPLAY="$(basename "$SOCK")" SDL_VIDEODRIVER="wayland" \
            nohup /usr/bin/python3 "$HOME/ascii-fish.py" </dev/null > "$HOME/ascii-fish.log" 2>&1 &
        sleep 3
    fi
fi
pgrep -af "$HOME/ascii-fish\.py" || true
echo ">>> 全部配置完成！"
