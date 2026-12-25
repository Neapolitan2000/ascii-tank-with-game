"""Pi 4B, normally-open POWER SW across GPIO3 and GND (header pins 5–6)."""

import argparse
import os
import socket
import subprocess
import time

from gpiozero import Button

# 长按满 3 秒后，先通知鱼缸原子落盘并最多等待 0.25 秒，再发起系统关机。
# 绝不无限阻塞，保证鱼缸卡死时物理电源键依旧可靠。
SHUTDOWN_NOTIFY_GRACE_SEC = 0.25


def presses(button):
    # The user may still be holding the button that woke the Pi.
    button.wait_for_release()
    while True:
        button.wait_for_press()
        if button.wait_for_release(timeout=1):
            yield b"feed"
        else:
            yield b"hold"
            if button.wait_for_release(timeout=2):
                yield b"cancel"
            else:
                yield b"off"
                button.wait_for_release()


def notify(tank, event):
    try:
        tank.sendto(event, b"\0ascii-tank.button")
        return True
    except (ConnectionRefusedError, BlockingIOError) as exc:
        # The fish may be closed or frozen. The physical power key must still work.
        print(f"小鱼未接收 {event.decode()}，{exc}")
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="启用投喂和系统关机，默认只测试按键")
    args = parser.parse_args()
    with (
        Button(3, pull_up=True, bounce_time=0.04) as button,
        socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as tank,
    ):
        if "NOTIFY_SOCKET" in os.environ:
            tank.sendto(b"READY=1", os.environ["NOTIFY_SOCKET"].replace("@", "\0", 1))
        tank.setblocking(False)
        print("GPIO3 已就绪" if args.live else "测试模式，不会关机。请短按，再按住 3 秒，Ctrl+C 退出。")
        for event in presses(button):
            if not args.live:
                print(event.decode())
                continue
            if event == b"off":
                # 先通知鱼缸显示 SHUTTING DOWN 并执行原子落盘，留出极短宽限后再关机
                if notify(tank, b"off"):
                    time.sleep(SHUTDOWN_NOTIFY_GRACE_SEC)
                result = subprocess.run(["/usr/bin/systemctl", "poweroff"])
                if result.returncode:
                    print(f"系统关机请求失败，退出码 {result.returncode}")
                    notify(tank, b"error")
                continue
            notify(tank, event)


if __name__ == "__main__":
    main()
