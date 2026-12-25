#!/usr/bin/env bash
# Start on the Ubuntu computer. The second stage runs on the Pi via SSH.
set -euo pipefail

if [[ ${1-} != --on-pi ]]; then
    cd "$(dirname "$0")/.."
    pi="${ASCII_TANK_PI:-pyx@neapolitan.local}"
    tar -cf - fish.py tank button/{install.sh,tank_button.py,ascii-tank-button.service} |
        ssh "$pi" 'mkdir -p ~/.cache/ascii-tank && tar -xf - -C ~/.cache/ascii-tank'
    exec ssh -t "$pi" 'cd ~/.cache/ascii-tank && bash button/install.sh --on-pi'
fi

grep -q 'Raspberry Pi 4 Model B' /proc/device-tree/model || {
    echo "需要在这台鱼缸的 Pi 4B 上运行。" >&2
    exit 1
}
if grep -nE '^[[:space:]]*dtoverlay[[:space:]]*=[[:space:]]*gpio-shutdown([,[:space:]#]|$)' /boot/firmware/config.txt; then
    echo "请先注释上面这条 gpio-shutdown 配置，重启 Pi 后重新安装。否则短按也会请求关机。" >&2
    exit 1
fi
pin=$(pinctrl get 3)
echo "$pin"
if [[ ! $pin =~ :[[:space:]]+ip[[:space:]] || ! $pin =~ \|[[:space:]]+hi ]]; then
    echo "GPIO3 当前不是空闲高电平输入。请松开按键，检查 I²C 和引脚配置，暂勿接线。" >&2
    exit 1
fi
boot=$(rpi-eeprom-config)
if ! grep -Eq '^WAKE_ON_GPIO=1[[:space:]]*(#.*)?$' <<< "$boot"; then
    echo "未确认 WAKE_ON_GPIO=1。请在 Pi 上用 sudo rpi-eeprom-config --edit 设置该项，重启后重新安装。" >&2
    exit 1
fi
echo "已确认 WAKE_ON_GPIO=1。"

if ! /usr/bin/python3 -I -c 'import gpiozero, lgpio'; then
    sudo apt-get update
    sudo apt-get install -y python3-gpiozero python3-lgpio
fi
/usr/bin/python3 -m py_compile fish.py tank/*.py button/tank_button.py

target="$HOME/ascii-fish.py"
app_dir="$HOME/ascii-tank"
if [[ -f $target && ! -e $target.before-button ]]; then
    cp -p "$target" "$target.before-button"
fi

mkdir -p "$app_dir"
rm -rf "$app_dir/tank"
cp -r tank "$app_dir/tank"
install -m644 fish.py "$app_dir/fish.py"

# 保留 ~/ascii-fish.py 作为向后兼容启动壳，无需修改 labwc autostart
cat > "$target" <<'EOF'
#!/usr/bin/env python3
"""向后兼容启动壳：拉起 ~/ascii-tank/fish.py（保持 labwc 自启路径不变）。"""
import os
import sys

APP_DIR = os.path.expanduser("~/ascii-tank")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from fish import main  # noqa: E402

if __name__ == "__main__":
    main()
EOF
chmod 644 "$target"

sudo install -Dm644 button/tank_button.py /usr/local/lib/ascii-tank/tank_button.py
sudo install -m644 button/ascii-tank-button.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl restart ascii-tank-button.service
sudo systemctl enable ascii-tank-button.service
echo "按键服务与新版鱼缸代码已就绪。"
read -r -p "现在正常关闭 Pi 以便接线？输入 y 关机，回车保持运行。" answer
if [[ $answer == y ]]; then
    sudo systemctl poweroff
fi
