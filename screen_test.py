"""Run on the Pi desktop, locally or over SSH. Use --prism for the cube."""

import argparse
import os
from pathlib import Path

import pygame


def main(prism=False):
    if "SSH_CONNECTION" in os.environ:
        # SSH usually has no display selected. Use this user's local Wayland session.
        runtime = Path(f"/run/user/{os.getuid()}")
        sockets = [p for p in runtime.glob("wayland-*") if p.is_socket()]
        if len(sockets) != 1:
            raise SystemExit("未找到唯一的 Wayland 桌面。请在树莓派桌面终端运行 python3 ~/screen_test.py")
        os.environ.update(
            XDG_RUNTIME_DIR=str(runtime), WAYLAND_DISPLAY=sockets[0].name, SDL_VIDEODRIVER="wayland"
        )

    pygame.display.init()
    pygame.font.init()
    display = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
    # Keep drawing in the viewer's coordinates. Only the panel output is inverted.
    screen = pygame.Surface(display.get_size()) if prism else display
    pygame.mouse.set_visible(False)
    w, h = screen.get_size()
    box = pygame.Rect(0, 0, 450, 450)
    box.center = screen.get_rect().center
    mode = "分光镜模式，画面已上下翻转" if prism else "直视模式，轻触屏幕测试坐标"
    print(f"桌面分辨率 {w} x {h}，显示驱动 {pygame.display.get_driver()}。{mode}。", flush=True)

    def label(text, size, color, dy):
        font = pygame.font.SysFont("dejavusansmono", size)
        image = font.render(text, True, color)
        screen.blit(image, image.get_rect(center=(box.centerx, box.centery + dy)))

    cyan = "#56eee5"
    screen.fill("black")
    pygame.draw.rect(screen, "#267d82", box, 1)
    for x, dx in [(box.left + 1, 1), (box.right - 2, -1)]:
        for y, dy in [(box.top + 1, 1), (box.bottom - 2, -1)]:
            pygame.draw.lines(screen, cyan, False, [(x + dx * 18, y), (x, y), (x, y + dy * 18)], 3)
    label("450 x 450 px", 17, cyan, -185)
    for dx, color in zip((-36, 0, 36), ("#ff5252", "#67ed84", "#449fff")):
        pygame.draw.circle(screen, color, (box.centerx + dx, box.centery - 74), 10)
    label(f"{w} x {h}", 50, "white", -11)
    label("Tap to test", 22, cyan, 51)
    label("Esc to exit", 16, "#88a5aa", 174)
    background = screen.copy()
    bar = pygame.Rect(box.left + 35, box.bottom - 27, box.width - 70, 3)

    clock = pygame.time.Clock()
    start = pygame.time.get_ticks()
    point = None
    while (elapsed := pygame.time.get_ticks() - start) < 20_000:
        for event in pygame.event.get():
            if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
                return
            if event.type == pygame.FINGERDOWN:
                point = round(event.x * (w - 1)), round(event.y * (h - 1))
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and not event.touch:
                point = event.pos
            else:
                continue
            if prism:
                point = point[0], h - 1 - point[1]
            print(f"点击 {point}", flush=True)
            screen.blit(background, (0, 0))
            label(f"X {point[0]}   Y {point[1]}", 20, "white", 100)
            pygame.draw.circle(screen, cyan, point, 17, 3)
            pygame.draw.circle(screen, "white", point, 3)

        pygame.draw.rect(screen, "#17383b", bar)
        remaining = round(bar.width * (1 - elapsed / 20_000))
        pygame.draw.rect(screen, cyan, (bar.x, bar.y, remaining, bar.height))
        if prism:
            display.blit(pygame.transform.flip(screen, False, True), (0, 0))
        pygame.display.flip()
        clock.tick(30)
    if point is None:
        print("本次没有收到触摸或鼠标点击。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="测试小屏的分辨率、颜色、触摸与分光镜方向")
    parser.add_argument("--prism", action="store_true", help="上下翻转画面，供分光立方体正面观看")
    args = parser.parse_args()
    try:
        main(args.prism)
    finally:
        pygame.quit()
