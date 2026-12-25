# Pi 4B 第一次开机

适用组合为 Raspberry Pi 4 Model B、64 GB microSD（TF）卡、微雪 **3.5inch DSI LCD (E) 640×480**。目标是让小屏显示桌面，轻触左上角能打开菜单。可以全程在 Pi 上本地操作。

## 1　准备

- **电脑**负责把系统写入卡里。准备能读 microSD 的读卡器或卡槽。下载系统时电脑要能上网，卡写好后 Pi 可以离线启动。
- **TF 卡**相当于这台小电脑的硬盘，系统、软件和个人文件都能放在上面。写镜像会清空整张卡，先备份需要的内容。
- **电源**用稳定的 USB-C 5 V / 3 A 电源，优先用 [Pi 4 官方 5.1 V / 3 A 电源](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#power-supply)。先不要插电。
- **键鼠可选**。在写卡时预设好账号，就可以先不接键鼠看能否显示桌面。准备一套 USB 键鼠，初次输入文字和排错会方便很多。无需另外接 HDMI 显示器或给这块屏单独供电。

## 2　在 Ubuntu 电脑上写系统

1. 到 [树莓派官网](https://www.raspberrypi.com/software/) 点 **Download for Linux (x86_64)**，把下载好的 AppImage 放到“下载”目录并重命名为 `imager.AppImage`。在 Ubuntu 按 `Ctrl+Alt+T`，执行下面三行。输入 sudo 密码时终端不会显示星号，输入完按回车即可。

   ```bash
   cd "$(xdg-user-dir DOWNLOAD)"
   chmod +x imager.AppImage
   sudo ./imager.AppImage
   ```

   如果提示找不到 `libfuse.so.2`，Ubuntu 24.04 可先运行 `sudo apt install libfuse2t64`，再执行上一条启动命令。[Imager 官方说明](https://www.raspberrypi.com/documentation/computers/imager.html) · [AppImage 排错](https://docs.appimage.org/user-guide/troubleshooting/fuse.html)

2. 把 TF 卡放进读卡器，插到 Ubuntu 电脑上。无需预先格式化。在 Imager 里依次选择以下项目。

   | 项目 | 选择 |
   |---|---|
   | Device / 设备 | Raspberry Pi 4 |
   | OS / 系统 | **Raspberry Pi OS (64-bit)**，带桌面的标准版，当前为 Trixie。Lite 只有命令行 |
   | Storage / 存储 | 核对读卡器和 64 GB 卡，可能显示约 59.6 GiB。保持“排除系统盘”开启，别选电脑上的 1 TB 硬盘 |
   | Hostname / 主机名 | 例如 `tank` |
   | Localisation / 地区 | 按所在地选时区和键盘布局，国内可选上海时区 |
   | User / 用户 | 例如 `pyx`，自设并记好密码 |
   | Wi-Fi / SSH / Raspberry Pi Connect | 只想点亮可以都跳过。若想留一个黑屏时的排查入口，见第 6 节 |

3. 确认目标确实是 TF 卡，再点写入。等写入和校验都完成，关闭 Imager。若卡已自动弹出，拔插一次读卡器。打开 Ubuntu 的“文件”，在侧栏点 **bootfs**。看到 `config.txt` 和 `overlays` 文件夹就找对了。[官方写卡步骤](https://www.raspberrypi.com/documentation/computers/getting-started.html#install-using-imager)

## 3　给 E 版屏幕加配置

1. 把这份清单旁边的 **`waveshare_35DSI.dtbo`** 复制到卡的 **`bootfs → overlays`** 文件夹里。如果另行[从微雪下载原文件](https://www.waveshare.net/w/upload/4/45/Waveshare_35DSI.dtbo)，把开头的 W 改为小写，和下面的配置保持一致。
2. 用文本编辑器打开 **bootfs 根目录**里的 `config.txt`，保留原有内容。先查找 `dtoverlay=vc4-kms-v3d`。如果已有这行且行首没有 `#`，就保留一处。在文件末尾的 `[all]` 下面另起一行加入以下内容。如果没有 `[all]`，先在末尾单独写一行 `[all]`。

   ```ini
   dtoverlay=waveshare_35DSI,35E,dsi1
   ```

   如果原文件里没有启用 `dtoverlay=vc4-kms-v3d`，就在刚加的那行上方补一行 `dtoverlay=vc4-kms-v3d`。不用改 `cmdline.txt`。保存，关闭编辑器，安全弹出卡。

以上是[微雪给这块屏的 Trixie / Bookworm 配置](https://docs.waveshare.net/3.5inch_DSI_LCD_E_/Instructions-For-Use/)。电脑上看到的 bootfs 根目录，在 Pi 启动后对应 [`/boot/firmware/`](https://www.raspberrypi.com/documentation/computers/configuration.html#device-trees-overlays-and-parameters)。

## 4　断电接线，最后再通电

对照[微雪 Pi 4B 接线实拍图，重点看底下两个圆圈](https://docs.waveshare.net/assets/images/3.5inch-DSI-LCD-E-details-3-2-d21c25b45fc38a2b97931252d86667d0.webp)。以下位置按你发来的照片描述。

1. 拔掉 Pi 的 USB-C 电源。把主板和屏放在干燥、绝缘的桌面上，拿开散落的铜柱和螺丝。先用两端等宽、各 **15 个触点**的排线。桌上摊开测试可用白色长线，背靠背安装可用图中间的短金色线。两端宽度不同的转接线留给 Pi 5。
2. **Pi 端**接绿色板子最上边、树莓标志上方写着 `DISPLAY` 的座子。靠近音频口的 `CAMERA` 留空。两边均匀轻提活动卡扣，排线垂直插到底，**裸露金属触点朝 USB 和网口那一侧**，即照片下方。按回卡扣。[树莓派官方的主板端方向说明](https://www.raspberrypi.com/documentation/accessories/display.html#connect-the-ffc-to-the-raspberry-pi)
3. **屏幕端**接蓝板最右边竖着的空白色插座。中间和左边已经接好的棕色排线不要动。先解锁，再让排线的裸露触点对准插座内的金属弹片，平直插入并锁好。看不清接触面时先对照实拍图，不要硬推或把锁扣拔下来。
4. 将卡插进 Pi 背面的 microSD 卡槽，金属触点朝向主板。需要用键鼠就在这时插好。确保两块板没有直接叠在一起碰到焊点，最后把 USB-C 电源接到 Pi。Pi 4B 接电即启动。

## 5　看到什么算成功

正常情况下红色电源灯亮起，绿色 ACT 灯会随读卡闪烁。首次启动留出几分钟，中间可能黑屏或重启。看到桌面或首次设置向导，显示就已经正常了。进入桌面后轻点左上角菜单，再确认触摸是否正常。

- **一直黑屏**。先看电源和读卡灯。若系统可能在运行，优先通过已开启的 SSH 正常关机。有备用显示器时也可在断电状态下接靠近 USB-C 的 micro-HDMI 口排查。重新插拔排线或 TF 卡前务必断电。重点复查 `DISPLAY`、插入方向、`bootfs/overlays/waveshare_35DSI.dtbo` 和配置中的 `35E,dsi1`。
- **能显示但不能触摸**。先用 USB 鼠标操作，在 Trixie 的 Preferences → Control Center → Screens 里找到实际的 DSI 屏，在 Touchscreen 中选择 Goodix 触摸设备并应用。
- **正常关机**。用桌面菜单选择关机，或在 Pi 的终端运行 `sudo poweroff`。等系统完成关机、绿色 ACT 灯停止活动后再拔电。红灯可能仍亮。重启可运行 `sudo reboot`。

## 6　可选的远程终端和第一次运行程序

SSH 可以让你在 Ubuntu 的大键盘上输入命令，由 Pi 执行。它不负责显示小屏画面。需要时再开启也可以，无需重写卡。[树莓派官方 SSH 说明](https://www.raspberrypi.com/documentation/computers/remote-access.html#ssh)

- 写卡时填好 Wi-Fi，或用网线把 Pi 接入同一路由器。在 Remote access 启用 SSH，选密码认证。已开机也可以在 Pi 终端执行 `sudo raspi-config`，选 Interface Options → SSH → Yes。
- 电脑和 Pi 要能在局域网内互相访问。按上面的示例账号和主机名，在 **Ubuntu 电脑**终端输入 `ssh pyx@tank.local`。首次确认是自己的 Pi 后输入 `yes`，再输入 Pi 账号的密码。如果名字找不到，在 Pi 终端用 `hostname -I` 查看局域网 IP，替换命令中的 `tank.local`。输入 `exit` 结束远程会话，Pi 会继续运行。

Pi 上运行的是带桌面的 Linux。点开 **Pi 桌面的终端**或连上 SSH 后，可以逐行试下面的命令。

```bash
cat /proc/device-tree/model && echo
python3 --version
echo 'print("Hello, Pi 4!")' > ~/hello_pi4.py
python3 ~/hello_pi4.py
```

看到 `Hello, Pi 4!` 就说明 Python 能正常运行。以后可以直接在 Pi 上编辑程序，或用 `scp` 从电脑复制文件。修改程序不用重新烧录系统。
