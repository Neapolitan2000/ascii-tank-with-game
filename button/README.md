# Pi 4B 鱼缸按键

适用现有的 Pi 4B、微雪 DSI 屏和桌面自启动的小鱼。用一颗常开自复位开关。按下去再松手，每次都应自己弹起。如果要再按一次才弹起，先别接。

## 第一次安装

1. **先不接线。** 让 Pi 和 Ubuntu 电脑连到同一局域网。打开电脑的本地终端运行下面一行。脚本通过 SSH 连接 `pyx@neapolitan.local`，传文件和安装时可能各要输一次 Pi 的密码。

   ```bash
   bash "/home/pyx/文档/ChatGPT/ascii tank/button/install.sh"
   ```

2. 脚本检查 GPIO3 和唤醒配置，缺少 GPIO 库时会通过 apt 联网安装。首次安装会在 Pi 上保留 `~/ascii-fish.py.before-button`，更新 `~/ascii-fish.py`，启用独立的 `ascii-tank-button.service`。原有桌面自启动、屏幕配置和启动固件保持不变。
3. 看到“按键服务已就绪”后输入 `y` 并回车，Pi 会正常关机。SSH 随即断开。等绿色 ACT 灯完成一串短闪，再拔下 USB-C 电源。红灯可能一直亮。不要只凭黑屏判断关机完成。
4. **断电接线。** 如果已经装壳，先拿下玻璃棱镜再翻转机身。看插针伸出的一面，按下图找到从左数第三列。将图中绿黑线的 `POWER SW` 两孔插头跨两排，插在物理 5 和 6 脚上。两线无极性。红白线 `POWER LED` 悬空固定，不接任何针脚。不要把商品页的电源正极接进 GPIO。

   ![Pi 4B 按键接线](pi4-power-sw.png)

5. 接回 USB-C，等小鱼自动出现。先不锁盖，依次试下面四个操作，确认实体按键和开机唤醒都正常。

| 操作 | 应看到的结果 |
| --- | --- |
| 轻按一下，1 秒内松手 | 松手时投喂一次 |
| 按到出现 `OFF IN 2`，在 3 秒前松手 | 倒计时消失，不投喂也不关机 |
| 一直按满 3 秒再松手 | Pi 开始正常关机。若看到 `SHUTDOWN FAILED`，保持供电并查看日志 |
| 关机完成后保持 USB-C 连接，再按一下就松手 | Pi 重新启动，小鱼自动出现 |

小鱼程序关闭时，独立服务仍能处理长按关机。拔了电源就无法用按键唤醒，接回电源会自动启动。

## 如果安装中止

先不要接线。以下命令在 **Pi 终端**执行。从电脑登录可用 `ssh pyx@neapolitan.local`。处理后回到 Ubuntu 本地终端重新执行安装命令。

- 提示 `gpio-shutdown` 冲突时，用 `sudo nano /boot/firmware/config.txt` 在之前为按键添加的 `dtoverlay=gpio-shutdown` 行首加 `#`，保存后运行 `sudo reboot`。保留原来的微雪屏幕配置。这个简易关机功能会占用按键，短按也可能触发关机。
- 提示 GPIO3 异常时，用 `pinctrl get 3` 查看。未按下时应为输入 `ip` 且为高电平 `hi`。若为 `SCL1`，GPIO3 正用作 I²C 时钟。先确认是否还有其他设备在用这条总线。
- 提示唤醒未启用时，先用 `rpi-eeprom-config` 核对。若 `WAKE_ON_GPIO` 为 0 或缺失，在稳定供电下运行 `sudo rpi-eeprom-config --edit`，将对应设置改为 `WAKE_ON_GPIO=1`，缺失时在 `[all]` 下添加。保存后执行 `sudo reboot`，等更新、重启完成再操作。这是启动固件设置，不写入屏幕的配置文件。
- 服务异常时，在 Pi 上执行 `sudo journalctl -b -u ascii-tank-button.service -n 40 --no-pager`。若没有出现小鱼，再看 `cat ~/ascii-fish.log`。

若需恢复原版，在 Pi 终端执行以下命令。重启后保留原来的小鱼自启动，按键服务停用。GPIO3 的硬件唤醒能力不受此操作影响。

```bash
sudo systemctl disable --now ascii-tank-button.service &&
cp ~/ascii-fish.py.before-button ~/ascii-fish.py &&
sudo reboot
```

树莓派官方资料涵盖 [40 针排针与电压](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#pin-layout)、[GPIO3 唤醒](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#WAKE_ON_GPIO) 和 [ACT 关机提示](https://www.raspberrypi.com/documentation/computers/configuration.html#led-behaviour)。
