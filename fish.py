"""ASCII Tank: 隐性养成版多鱼、水草与鱼卵生态，透过 50mm 分光立方体观看。"""

from __future__ import annotations

import argparse
import os
import select
import signal
import socket
import sys
import termios
import tty
from dataclasses import dataclass
from functools import cache
from math import cos, degrees, exp, hypot, pi, sin
from pathlib import Path
from random import choice, uniform
from time import monotonic

os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
import pygame as pg

from tank.config import CARE_CONFIG, FISH_VISUALS
from tank.engine import (
    advance_online,
    apply_feed,
    settle_flake_bottom,
    settle_flake_eaten,
)
from tank.model import EggState, FishState, TankWorldState
from tank.storage import ClockManager, DEFAULT_STATE_PATH, load_world, save_world_atomic

SIZE = CARE_CONFIG.size
TURN = 0.18
RELAX = 0.30
GLIDE = 2.1
FULL_STROKE_SPEED = 56.0
CYAN = CARE_CONFIG.cyan
BLUE = CARE_CONFIG.blue
MINT = CARE_CONFIG.mint
GOLD = CARE_CONFIG.gold
EGG_COLOR = CARE_CONFIG.egg_color


@cache
def glyph(text: str, size: int, color: str) -> pg.Surface:
    """缓存字符字形与柔光晕（气泡与鱼卵使用 DejaVu Sans，其余使用 DejaVu Sans Mono 粗体）。"""
    round_glyph = color in (BLUE, EGG_COLOR)
    font = pg.font.SysFont("dejavusans" if round_glyph else "dejavusansmono", size, bold=not round_glyph)
    ink = font.render(text, True, color)
    bounds = ink.get_bounding_rect()
    if bounds.width > 0 and bounds.height > 0:
        ink = ink.subsurface(bounds)
    if color == BLUE and text == "o":
        ink = pg.transform.smoothscale(ink, (ink.get_height(),) * 2)
    w, h = ink.get_size()
    pad = 24
    stamp = pg.Surface((w + pad, h + pad))
    stamp.blit(ink, (pad // 2, pad // 2))
    small = pg.transform.smoothscale(stamp, (max(1, (w + pad) // 7), max(1, (h + pad) // 7)))
    glow = pg.transform.smoothscale(small, stamp.get_size())
    glow.fill((80, 100, 240), special_flags=pg.BLEND_RGB_MULT)
    stamp.blit(glow, (0, 0), special_flags=pg.BLEND_RGB_ADD)
    return stamp


def write(
    screen: pg.Surface,
    text: str,
    size: int,
    color: str,
    x: float,
    y: float,
    alpha: int = 255,
    angle: float = 0.0,
) -> None:
    if alpha <= 0:
        return
    image = glyph(text, size, color)
    if angle:
        image = pg.transform.rotozoom(image, angle, 1)
    if alpha < 255:
        image = image.copy()
        image.fill((alpha,) * 3, special_flags=pg.BLEND_RGB_MULT)
    rect = image.get_rect(center=(round(x), round(y)))
    screen.blit(image, rect, special_flags=pg.BLEND_RGB_ADD)


@dataclass
class VisualFlake:
    flake_id: int
    owner_fish_id: int | None
    x: float
    y: float
    vx: float
    vy: float
    mark: str
    settled: bool = False


@dataclass
class VisualPlant:
    root: int
    height: int
    phase: float
    rate: float = 0.8

    def update(self, dt: float, strongest_proximity_drive: float) -> None:
        target = 0.8 + 3.8 * strongest_proximity_drive
        self.rate += (target - self.rate) * (1 - exp(-4 * dt))
        self.phase += self.rate * dt

    def draw(self, screen: pg.Surface, top_alpha: int = 255) -> None:
        x = float(self.root)
        for i in range(self.height):
            angle = 0.24 * sin(self.phase - i * 0.92)
            dx = 21.0 * sin(angle)
            right = (i + self.height) % 2
            cx = x + dx / 2 + (2 if right else -2)
            alpha = top_alpha if i == self.height - 1 else 255
            write(screen, "()"[right], 25, MINT, cx, SIZE - 16 - i * 20, alpha=alpha, angle=-degrees(angle))
            x += dx


@dataclass
class VisualEgg:
    egg_id: int
    x: float
    y: float
    vx: float
    vy: float
    settled: bool
    phase: float


@dataclass
class VisualEffect:
    """微克制无字瞬态效果：啃草绿色碎点 / 孵化微光弧 / 失败卵渐暗消散。"""
    kind: str  # "crumb" | "hatch_arc" | "egg_fade"
    x: float
    y: float
    vx: float
    vy: float
    age: float
    duration: float


class FishActor:
    """单条鱼的 2D 运动与动画表现，绑定到 TankWorldState 中的 FishState。"""

    def __init__(self, state: FishState, x: float | None = None, y: float | None = None, direction: int | None = None):
        self.fish_id = state.fish_id
        vis = FISH_VISUALS[state.stage]
        self.x = float(224.0 if x is None else x)
        self.y = float(265.0 if y is None else y)
        self.x = max(vis.edge, min(SIZE - vis.edge, self.x))
        self.y = max(78.0, min(355.0, self.y))
        self.direction = direction if direction in (-1, 1) else choice((-1, 1))

        self.time = 0.0
        self.phase = uniform(0.0, 2 * pi)
        self.turn = 0.0
        self.bite = 0.0
        self.eat_cd = 0.0
        self.tilt = 0.0
        self.cruise_speed = 46.0
        self.swim_time = uniform(0.0, 12.0)
        self.effort = 1.0
        self.state = "cruise"
        self.state_until = 0.0
        self.rest_duration = 4.0
        self.coast: tuple[float, float] | None = None
        self.push_phase = self.phase
        self.target_speed = 46.0
        self.change_at = 2.0
        self.preferred_y = uniform(120.0, 280.0) if state.stage <= 3 else uniform(170.0, 315.0)
        self.next_bubble = uniform(0.64, 1.5)
        self.graze_anim = 0.0
        self.graze_target: tuple[float, float] | None = None
        self.start_cruise(state, feeding=False)

    def _rest_profile(self, state: FishState) -> tuple[float, tuple[float, float], float]:
        bars = state.discrete_bars
        if bars >= 4:
            idx = 0
            speed_scale = 1.0
        elif bars >= 2:
            idx = 1
            speed_scale = 0.90
        elif bars == 1:
            idx = 2
            speed_scale = 0.72
        else:
            idx = 3
            speed_scale = 0.65
        return CARE_CONFIG.hover_shares[idx], CARE_CONFIG.rest_seconds_ranges[idx], speed_scale

    def start_cruise(self, state: FishState, feeding: bool = False) -> None:
        rest_share, rest_range, speed_scale = self._rest_profile(state)
        mean_rest = sum(rest_range) / 2.0
        mean_cruise = max(RELAX + GLIDE + 1.2, mean_rest * (1.0 - rest_share) / max(0.05, rest_share))
        self.state = "cruise"
        self.state_until = self.time + mean_cruise * uniform(0.75, 1.25)
        self.coast = None
        if self.cruise_speed < 1.0:
            self.cruise_speed = 0.0
            self.push_phase = self.phase + pi
            self.target_speed = FULL_STROKE_SPEED if feeding else uniform(28.0, FULL_STROKE_SPEED) * speed_scale
            self.change_at = self.time + 4.0
        else:
            self.push_phase = self.phase
            self.target_speed = 46.0 * speed_scale
            self.change_at = self.time + uniform(1.5, 3.0)

    def wake_for_food(self, state: FishState) -> None:
        if self.phase < self.push_phase:
            self.target_speed = FULL_STROKE_SPEED
        else:
            self.start_cruise(state, feeding=True)

    def trigger_graze(self, plant_root: float, plant_tip_y: float) -> None:
        self.graze_anim = 1.6
        self.graze_target = (plant_root, max(120.0, plant_tip_y - 8.0))
        self.state = "cruise"
        self.coast = None
        self.effort = 0.85

    def beat_tail(self, dt: float, drive: float) -> None:
        rate = 11.0 if drive == 0.0 else 4.0 + 4.0 * drive
        self.effort += (drive - self.effort) * (1 - exp(-rate * dt))
        self.phase += dt * (1.7 + 6.6 * self.effort)

    def _swim_free(self, dt: float, state: FishState, vis_edge: float, avoid_vy: float) -> tuple[float, float]:
        rest_share, rest_range, speed_scale = self._rest_profile(state)
        if self.state == "rest":
            if self.time < self.state_until:
                self.beat_tail(dt, 0.0)
                phase = 2 * pi * (1 - (self.state_until - self.time) / max(0.1, self.rest_duration))
                return 2.3 * sin(2 * phase), -5.5 * sin(phase) + avoid_vy * 0.3
            self.start_cruise(state)

        remaining = self.state_until - self.time
        if self.coast is not None:
            self.beat_tail(dt, 0.0)
            if remaining <= 0.0:
                self.state = "rest"
                self.rest_duration = uniform(*rest_range)
                self.state_until = self.time + self.rest_duration
                self.coast = None
                self.cruise_speed = 0.0
                return 0.0, 0.0
            u = min(1.0, remaining / GLIDE)
            carry = u**3 * (3.0 - 2.0 * u)
            vx, vy = self.coast
            self.cruise_speed = vx * carry
            self.swim_time += dt * self.cruise_speed / 46.0
            return self.cruise_speed, vy * carry

        if self.time >= self.change_at:
            self.target_speed = uniform(18.0, 76.0) * speed_scale
            self.change_at = self.time + uniform(1.5, 3.6)

        self.beat_tail(dt, min(1.0, self.target_speed / FULL_STROKE_SPEED))
        if self.phase < self.push_phase:
            return 0.0, avoid_vy * 0.2

        thrust = 50.0 * self.effort**2 * (0.85 + 0.15 * cos(2 * self.phase))
        acceleration = min(thrust, max(-55.0, 3.0 * (self.target_speed - self.cruise_speed)))
        self.cruise_speed += acceleration * dt
        self.swim_time += dt * self.cruise_speed / 46.0
        s = self.swim_time
        speed = self.cruise_speed * (1.0 + 0.1 * sin(2.1 * s))

        # 0 格饥饿鱼重心略偏向草尖上方，其余在各自偏好泳层自然巡游
        base_y = self.preferred_y + (28.0 if state.discrete_bars == 0 else 0.0)
        amp_y = 95.0 if state.stage >= 4 else 80.0
        goal = max(85.0, min(352.0, base_y + amp_y * sin(0.35 * s + 0.25) + 8.0 * sin(1.45 * s)))
        vy = max(-speed, min(speed, (goal - self.y) * 1.45 + avoid_vy))

        # 大鱼悬停限在 y <= 335 避开 5 节高草尖叠白
        rest_y_limit = 335.0 if state.stage >= 4 else 355.0
        if remaining <= RELAX + GLIDE and not self.turn:
            travel = RELAX + GLIDE * 7.0 / 20.0
            room = SIZE / 2.0 - vis_edge - (self.x - SIZE / 2.0) * self.direction
            if room > speed * travel + 4.0 and self.y + vy * travel < rest_y_limit:
                self.coast = (speed, vy)
                self.state_until = self.time + RELAX + GLIDE
        return speed, vy

    def update(
        self,
        dt: float,
        state: FishState,
        my_flakes: list[VisualFlake],
        avoid_vy: float,
        world: TankWorldState,
        bubbles: list[list[float]],
        effects: list[VisualEffect],
    ) -> float:
        self.time += dt
        vis = FISH_VISUALS[state.stage]
        nose = vis.nose
        edge = vis.edge

        self.turn = max(0.0, self.turn - dt)
        self.bite = max(0.0, self.bite - dt)
        self.eat_cd = max(0.0, self.eat_cd - dt)
        self.graze_anim = max(0.0, self.graze_anim - dt)

        ready = [f for f in my_flakes if not f.settled and 12.0 < f.y < SIZE - 12.0]
        d = self.direction
        ahead = [f for f in ready if (f.x - self.x) * d > nose - 18.0]
        wall = (self.x - SIZE / 2.0) * d >= SIZE / 2.0 - edge
        passed = bool(ready) and all((self.x - f.x) * d > nose + 8.0 for f in ready)

        if not self.turn and ((wall and not ahead) or passed):
            self.direction = d = -d
            self.turn = TURN
            ahead = []

        if ready:
            self.state = "cruise"
            self.coast = None
            self.beat_tail(dt, 1.0)
            # 紧迫度：若有颗粒临近触底，小幅提速保证自然嘴碰吞咽
            target = min(ahead or ready, key=lambda f: (f.x - self.x) * d + 0.35 * abs(f.y - self.y) - 0.15 * f.y)
            speed = 132.0 if target.y > 320.0 else 108.0
            goal = target.y + 4.0
            if ahead:
                gap = (target.x - self.x) * d - nose
                speed *= min(1.0, max(0.0, gap + 14.0) / max(12.0, abs(goal - self.y)))
            vy = (goal - self.y) * 4.6
        elif self.graze_anim > 0.0 and self.graze_target is not None:
            # 饥饿啃草演出：低头斜潜靠近草尖咬合
            gx, gy = self.graze_target
            want_d = 1 if gx >= self.x else -1
            if want_d != d and abs(gx - self.x) > 12.0 and not self.turn:
                self.direction = d = want_d
                self.turn = TURN
            self.beat_tail(dt, 0.7)
            mouth_x = self.x + d * nose
            dx = gx - mouth_x
            dy = gy - self.y
            speed = min(72.0, abs(dx) * 3.0)
            vy = max(-85.0, min(85.0, dy * 3.2))
            if hypot(dx, dy) < 26.0 and self.bite <= 0.0:
                self.bite = 0.22
                self.graze_anim = 0.0
                for _ in range(2):
                    effects.append(VisualEffect(
                        kind="crumb",
                        x=gx + uniform(-6, 6),
                        y=gy + uniform(-4, 4),
                        vx=uniform(-16, 16),
                        vy=uniform(-22, -8),
                        age=0.0,
                        duration=0.65,
                    ))
        else:
            speed, vy = self._swim_free(dt, state, edge, avoid_vy)

        vy = max(-125.0, min(125.0, vy))
        self.y = max(55.0, min(SIZE - 42.0, self.y + vy * dt))
        self.tilt += (vy * 0.066 - self.tilt) * (1 - exp(-7.0 * dt))
        if not self.turn:
            self.x = max(edge, min(SIZE - edge, self.x + d * speed * dt))

        mouth_x = self.x + d * nose
        mouth_y = self.y + self.tilt

        # 逐口节流吞咽属于自己的颗粒（只撞自己 owner_fish_id）
        if ready and not self.turn and self.eat_cd <= 0.0:
            catch_r = max(24.0, 18.0 + 0.14 * nose)
            in_mouth = [
                f for f in ready
                if (f.x - mouth_x) ** 2 + (f.y - mouth_y) ** 2 <= catch_r ** 2
            ]
            if in_mouth:
                in_mouth.sort(key=lambda f: (f.x - mouth_x) ** 2 + (f.y - mouth_y) ** 2)
                eaten = in_mouth[0]
                eaten.settled = True
                settle_flake_eaten(world, eaten.flake_id, CARE_CONFIG)
                self.bite = 0.16
                self.eat_cd = 0.22
                # 末端顺带收走贴嘴重叠的同一归属临底颗粒
                for extra in in_mouth[1:3]:
                    if extra.y > 350.0:
                        extra.settled = True
                        settle_flake_eaten(world, extra.flake_id, CARE_CONFIG)

        # 气泡大小随鱼阶缩放
        if not self.turn and vy > -45.0 and self.time >= self.next_bubble:
            b_size = uniform(vis.bubble_min, vis.bubble_max)
            b_y = mouth_y - max(10.0, 0.34 * nose)
            bubbles.append([mouth_x + d * 6.0, b_y, uniform(44.0, 58.0), b_size])
            minimum, spread = (0.38, 0.85) if ready else (0.75, 2.5)
            self.next_bubble = self.time + minimum + spread * uniform(0.0, 1.0) ** 3

        return hypot(0.0 if self.turn or wall else speed, vy)

    def draw(self, screen: pg.Surface, state: FishState, alpha: int = 255) -> None:
        vis = FISH_VISUALS[state.stage]
        d = self.direction if self.turn < TURN / 2.0 else -self.direction
        squeeze = sin(pi * self.turn / TURN)
        if squeeze > 0.75:
            body = vis.turn_right if d == 1 else vis.turn_left
        elif self.bite > 0.05:
            body = vis.mouth_open_right if d == 1 else vis.mouth_open_left
        else:
            body = vis.body_right if d == 1 else vis.body_left

        n = len(body)
        denom = max(1, n - 1)
        squeeze_factor = 0.35 if state.stage == 1 else 0.28
        for i, (ch, size) in enumerate(zip(body, vis.font_sizes)):
            u = 2.0 * i / denom - 1.0
            wave = (4.2 - 2.7 * u) * vis.wave_scale * (0.23 + 0.77 * self.effort) * sin(self.phase + 0.83 * i)
            x = self.x + d * u * vis.nose * (1.0 - squeeze_factor * squeeze)
            y = self.y + u * self.tilt + wave
            write(screen, ch, size, CYAN, x, y, alpha=alpha)


class TankApp:
    """将 TankWorldState 养成引擎与 450×450 分光镜渲染动画无缝衔接。"""

    def __init__(self, state_path: Path):
        self.state_path = state_path
        self.world, loaded = load_world(state_path, CARE_CONFIG)
        self.clock_mgr = ClockManager(state_path=state_path, cfg=CARE_CONFIG)
        self.clock_mgr.initialize(self.world, loaded)

        self.start_mono = monotonic()
        self.last_logic_mono = self.start_mono
        self.last_save_mono = self.start_mono
        self.last_sync_poll_mono = self.start_mono
        self.fade_in = 0.0

        self.actors: dict[int, FishActor] = {}
        self.eggs_vis: dict[int, VisualEgg] = {}
        self.plants_vis: dict[int, VisualPlant] = {
            x: VisualPlant(x, 0, uniform(0.0, 2 * pi))
            for x in CARE_CONFIG.plant_x_positions
        }
        self.flakes: list[VisualFlake] = []
        self.effects: list[VisualEffect] = []
        initial_bubbles = [(180, 215, 28), (215, 177, 17), (277, 103, 30), (305, 65, 20)]
        self.bubbles: list[list[float]] = [[x, y, uniform(46, 59), sz] for x, y, sz in initial_bubbles]

        self._sync_actors_from_world(initial=True)
        self._sync_plants_from_world()
        self._sync_eggs_from_world(initial=True)

    def _sync_actors_from_world(self, initial: bool = False) -> None:
        alive_ids = {f.fish_id for f in self.world.fish}
        for fid in list(self.actors):
            if fid not in alive_ids:
                self.actors.pop(fid, None)
        for idx, f in enumerate(self.world.fish):
            if f.fish_id not in self.actors:
                if initial and f.is_initial:
                    x, y, d = 224.0, 265.0, -1
                else:
                    x = uniform(95.0, SIZE - 95.0)
                    y = 120.0 + (idx * 52) % 210
                    d = choice((-1, 1))
                self.actors[f.fish_id] = FishActor(f, x=x, y=y, direction=d)

    def _sync_plants_from_world(self) -> None:
        heights = CARE_CONFIG.plant_heights_by_stage[self.world.plant.stage - 1]
        for x, h in zip(CARE_CONFIG.plant_x_positions, heights):
            self.plants_vis[x].height = h

    def _sync_eggs_from_world(self, initial: bool = False) -> None:
        alive = {e.egg_id for e in self.world.eggs}
        for eid in list(self.eggs_vis):
            if eid not in alive:
                self.eggs_vis.pop(eid, None)
        for e in self.world.eggs:
            if e.egg_id not in self.eggs_vis:
                self.eggs_vis[e.egg_id] = VisualEgg(
                    egg_id=e.egg_id,
                    x=e.x,
                    y=438.0 if (initial or e.settled) else e.y,
                    vx=0.0,
                    vy=0.0 if (initial or e.settled) else 34.0,
                    settled=True if initial else e.settled,
                    phase=uniform(0.0, 2 * pi),
                )

    def save_now(self) -> None:
        online_elapsed = max(0.0, monotonic() - self.start_mono)
        self.clock_mgr.stamp_before_save(self.world, online_elapsed)
        save_world_atomic(self.world, self.state_path)
        self.last_save_mono = monotonic()

    def feed(self, x: float = SIZE / 2.0) -> None:
        self.clock_mgr.record_feed_if_unsynced()
        plan = apply_feed(self.world, CARE_CONFIG)

        pour_x = min(SIZE - 90.0, max(90.0, x))
        fish_by_id = {f.fish_id: f for f in self.world.fish}
        for fid, count in plan.assigned_counts.items():
            if count > 0 and fid in self.actors and fid in fish_by_id:
                self.actors[fid].wake_for_food(fish_by_id[fid])

        # 生成物理颗粒：归属鱼的 27 粒散布在投喂中心，保底 3 粒及溢出的 PLANT 粒自然落向两侧水草外沿
        plant_flakes = [pf for pf in plan.flakes if pf.owner_fish_id is None]
        fish_flakes = [pf for pf in plan.flakes if pf.owner_fish_id is not None]

        for pf in fish_flakes:
            actor = self.actors.get(pf.owner_fish_id)
            bias_x = pour_x if actor is None else (0.72 * pour_x + 0.28 * actor.x)
            fx = max(30.0, min(SIZE - 30.0, bias_x + uniform(-65.0, 65.0)))
            self.flakes.append(VisualFlake(
                flake_id=pf.flake_id,
                owner_fish_id=pf.owner_fish_id,
                x=fx,
                y=uniform(-120.0, 0.0),
                vx=uniform(-68.0, 68.0),
                vy=uniform(110.0, 160.0),
                mark=choice("ooo..*"),
            ))

        for idx, pf in enumerate(plant_flakes):
            if idx < CARE_CONFIG.sink_guaranteed_per_press:
                # 3 粒外沿保底粒散向左右水草外侧
                fx = uniform(38.0, 82.0) if idx % 2 == 0 else uniform(368.0, 412.0)
            else:
                fx = max(28.0, min(SIZE - 28.0, pour_x + uniform(-95.0, 95.0)))
            self.flakes.append(VisualFlake(
                flake_id=pf.flake_id,
                owner_fish_id=None,
                x=fx,
                y=uniform(-120.0, 0.0),
                vx=uniform(-55.0, 55.0),
                vy=uniform(115.0, 165.0),
                mark=choice("o..*"),
            ))

        # 投喂瞬间立刻原子落盘，彻底消除“刚按完就关机丢粮”
        self.save_now()

    def update(self, anim_dt: float) -> None:
        now_m = monotonic()
        real_dt = max(0.0, now_m - self.last_logic_mono)
        self.last_logic_mono = now_m

        # 1. 持续监听树莓派延迟 NTP 校时完成
        if now_m - self.last_sync_poll_mono >= 2.0:
            self.last_sync_poll_mono = now_m
            synced = self.clock_mgr.poll_sync(self.world)
            if synced is not None:
                self.world, offline_gap = synced
                self._sync_actors_from_world(initial=False)
                self._sync_plants_from_world()
                self._sync_eggs_from_world(initial=True)
                if offline_gap > 10.0:
                    self.fade_in = 0.6

        if self.fade_in > 0.0:
            self.fade_in = max(0.0, self.fade_in - anim_dt)

        # 2. 用真实流逝时间推进养成引擎（绝不受 0.05s 动画 dt 钳位影响）
        rest_map = {fid: (actor.state == "rest") for fid, actor in self.actors.items()}
        mother_x_map = {fid: actor.x for fid, actor in self.actors.items()}
        events = advance_online(self.world, real_dt, rest_map, mother_x_map=mother_x_map, cfg=CARE_CONFIG)

        # 处理关键生态事件 -> 触发无字动画与立刻落盘
        if events.laid_eggs:
            for mother_id, egg in events.laid_eggs:
                m_actor = self.actors.get(mother_id)
                if m_actor is not None:
                    vis = FISH_VISUALS[5]
                    start_x = m_actor.x - m_actor.direction * vis.nose * 0.45
                    start_y = min(SIZE - 35.0, m_actor.y + 10.0)
                    vx = m_actor.direction * m_actor.cruise_speed * 0.25
                else:
                    start_x, start_y, vx = egg.x, 260.0, 0.0
                self.eggs_vis[egg.egg_id] = VisualEgg(
                    egg_id=egg.egg_id,
                    x=start_x,
                    y=start_y,
                    vx=vx,
                    vy=34.0,
                    settled=False,
                    phase=0.0,
                )

        if events.hatched_fish:
            for egg, newborn in events.hatched_fish:
                self.eggs_vis.pop(egg.egg_id, None)
                self.actors[newborn.fish_id] = FishActor(newborn, x=egg.x, y=422.0, direction=choice((-1, 1)))
                self.effects.append(VisualEffect("hatch_arc", egg.x, 434.0, 0.0, -6.0, 0.0, 0.55))

        if events.failed_eggs:
            for egg in events.failed_eggs:
                self.eggs_vis.pop(egg.egg_id, None)
                self.effects.append(VisualEffect("egg_fade", egg.x, 438.0, 0.0, -2.0, 0.0, 2.6))

        if events.grazed_fish_ids:
            tallest = max(
                (p for p in self.plants_vis.values() if p.height > 0),
                key=lambda p: p.height,
                default=None,
            )
            if tallest is not None:
                tip_y = SIZE - 16 - (tallest.height - 1) * 20
                tallest.rate = 4.8
                for fid in events.grazed_fish_ids:
                    if fid in self.actors:
                        self.actors[fid].trigger_graze(float(tallest.root), float(tip_y))

        if events.vanished_fish_ids or events.hatched_fish:
            self._sync_actors_from_world(initial=False)
        if events.plant_stage_changed:
            self._sync_plants_from_world()

        if events.has_critical_event or (now_m - self.last_save_mono >= 300.0):
            self.save_now()

        # 3. 更新饲料下落（26 px/s 终端速度 + 1.3 阻尼）
        t_anim = self.world.sim_time
        active_flakes: list[VisualFlake] = []
        for fl in self.flakes:
            if fl.settled:
                continue
            if fl.y < 0.0:
                fl.y += 150.0 * anim_dt
            else:
                # 归属鱼的颗粒若临近底部且尚未被吞，末端轻微向鱼嘴偏置避免画面穿漏
                drift_vx = fl.vx + 7.0 * sin(3.0 * t_anim + fl.y * 0.05)
                if fl.owner_fish_id is not None and fl.y > 315.0:
                    owner = self.actors.get(fl.owner_fish_id)
                    if owner is not None:
                        vis_o = FISH_VISUALS[next((f.stage for f in self.world.fish if f.fish_id == owner.fish_id), 5)]
                        mx = owner.x + owner.direction * vis_o.nose
                        drift_vx += max(-55.0, min(55.0, (mx - fl.x) * 1.6))
                fl.x = max(24.0, min(SIZE - 24.0, fl.x + drift_vx * anim_dt))
                fl.y += fl.vy * anim_dt
                fl.vx *= exp(-1.2 * anim_dt)
                term_vy = CARE_CONFIG.flake_terminal_vy
                fl.vy = term_vy + (fl.vy - term_vy) * exp(-CARE_CONFIG.flake_vy_damping * anim_dt)
            if fl.y >= SIZE:
                fl.settled = True
                settle_flake_bottom(self.world, fl.flake_id, CARE_CONFIG)
            else:
                active_flakes.append(fl)
        self.flakes = active_flakes

        # 4. 更新多鱼运动（带软垂直错层避让防加色叠白）
        fish_map = {f.fish_id: f for f in self.world.fish}
        actor_list = [self.actors[f.fish_id] for f in self.world.fish if f.fish_id in self.actors]
        motions: list[tuple[float, float, float]] = []

        for actor in actor_list:
            f_state = fish_map[actor.fish_id]
            vis = FISH_VISUALS[f_state.stage]
            avoid_vy = 0.0
            for other in actor_list:
                if other.fish_id == actor.fish_id:
                    continue
                o_state = fish_map[other.fish_id]
                o_vis = FISH_VISUALS[o_state.stage]
                if abs(actor.x - other.x) < vis.nose + o_vis.nose + 12.0:
                    dy = actor.y - other.y
                    if abs(dy) < 42.0:
                        push = (42.0 - abs(dy)) * 1.4
                        avoid_vy += push if dy >= 0.0 else -push
            my_flakes = [fl for fl in self.flakes if fl.owner_fish_id == actor.fish_id and not fl.settled]
            speed_m = actor.update(anim_dt, f_state, my_flakes, avoid_vy, self.world, self.bubbles, self.effects)
            motions.append((actor.x, actor.y, speed_m))

        # 5. 更新水草水流摇摆（取附近影响最强的鱼）
        for plant in self.plants_vis.values():
            if plant.height <= 0:
                continue
            tip = SIZE - 6 - 20 * plant.height
            best_drive = 0.0
            for fx, fy, spd in motions:
                dist = hypot(fx - plant.root, max(0.0, tip - fy))
                prox = min(1.0, max(0.0, (220.0 - dist) / 125.0))
                drive = prox * min(1.0, spd / 75.0) ** 2
                if drive > best_drive:
                    best_drive = drive
            plant.update(anim_dt, best_drive)

        # 6. 更新鱼卵下落与静置呼吸
        egg_state_map = {e.egg_id: e for e in self.world.eggs}
        for eid, ve in self.eggs_vis.items():
            es = egg_state_map.get(eid)
            if es is None:
                continue
            if not ve.settled:
                # 轻柔向中区目标 x 归位并缓沉至 y=438
                ve.vx = ve.vx * exp(-1.5 * anim_dt) + (es.x - ve.x) * 0.65 * anim_dt
                ve.x = max(150.0, min(300.0, ve.x + ve.vx * anim_dt))
                ve.y += ve.vy * anim_dt
                if ve.y >= 438.0:
                    ve.y = 438.0
                    ve.x = es.x
                    ve.vx = 0.0
                    ve.vy = 0.0
                    ve.settled = True
                    es.settled = True
            else:
                rem_hatch = max(0.0, es.hatch_at - self.world.sim_time)
                period = 2.5 if rem_hatch <= 7200.0 else 4.5
                ve.phase += (2.0 * pi / period) * anim_dt

        # 7. 更新气泡与瞬态无字特效
        self.bubbles = [[x, y - v * anim_dt, v, sz] for x, y, v, sz in self.bubbles if y > 14.0]
        next_effects: list[VisualEffect] = []
        for ef in self.effects:
            ef.age += anim_dt
            if ef.age < ef.duration:
                ef.x += ef.vx * anim_dt
                ef.y += ef.vy * anim_dt
                next_effects.append(ef)
        self.effects = next_effects

    def draw(self, screen: pg.Surface) -> None:
        screen.fill("black")
        fade_scale = 1.0 if self.fade_in <= 0.0 else max(0.25, 1.0 - self.fade_in / 0.6)

        # 1. 水草（受损未退阶时，最高那根草最顶 1 节阶梯变暗）
        p_state = self.world.plant
        hp_cap = CARE_CONFIG.plant_hp_caps[p_state.stage - 1]
        damage = max(0, min(3, hp_cap - p_state.hp))
        top_dim_alpha = CARE_CONFIG.plant_damage_alphas[damage]
        active_plants = [pl for pl in self.plants_vis.values() if pl.height > 0]
        tallest_root = max(active_plants, key=lambda pl: pl.height).root if active_plants else -1
        for pl in active_plants:
            a = int((top_dim_alpha if pl.root == tallest_root else 255) * fade_scale)
            pl.draw(screen, top_alpha=a)

        # 2. 缸底与下沉中的鱼卵
        for ve in self.eggs_vis.values():
            if ve.settled:
                alpha = int((215 + 30 * sin(ve.phase)) * fade_scale)
            else:
                alpha = int(230 * fade_scale)
            write(screen, "●", 14, EGG_COLOR, ve.x, ve.y, alpha=alpha)

        # 3. 气泡（靠近任意鱼身时礼让淡化）
        fish_map = {f.fish_id: f for f in self.world.fish}
        for bx, by, speed, base_size in self.bubbles:
            x = min(SIZE - 18.0, max(18.0, bx + 6.0 * sin(by * 0.045 + speed)))
            size = max(8, round(base_size + (250.0 - by) * 0.017))
            opacity = min(255, max(0, int((by - 14.0) * 12.0)))
            for fid, actor in self.actors.items():
                st = fish_map.get(fid)
                if st is None:
                    continue
                nose = FISH_VISUALS[st.stage].nose
                if abs(x - actor.x) < nose + 13.0:
                    opacity = min(opacity, max(0, int((abs(by - actor.y) - 15.0) * 18.0)))
            write(screen, "o" if by > 25.0 else "-", size, BLUE, x, by, alpha=int(opacity * fade_scale))

        # 4. 饲料
        for fl in self.flakes:
            if not fl.settled and fl.y >= 0.0:
                write(screen, fl.mark, 18, GOLD, fl.x, fl.y, alpha=int(255 * fade_scale))

        # 5. 所有鱼（全缸统一电光青 #25eaff）
        for f in self.world.fish:
            actor = self.actors.get(f.fish_id)
            if actor is not None:
                actor.draw(screen, f, alpha=int(255 * fade_scale))

        # 6. 极克制无字瞬态效果（啃草碎点、破壳微光弧、失败卵消散）
        for ef in self.effects:
            u = ef.age / max(0.01, ef.duration)
            if ef.kind == "crumb":
                write(screen, ".", 13, MINT, ef.x, ef.y, alpha=int(220 * (1.0 - u)))
            elif ef.kind == "hatch_arc":
                spread = 7.0 + 18.0 * u
                a = int(230 * (1.0 - u))
                write(screen, "(", 18, EGG_COLOR, ef.x - spread, ef.y, alpha=a)
                write(screen, ")", 18, EGG_COLOR, ef.x + spread, ef.y, alpha=a)
            elif ef.kind == "egg_fade":
                write(screen, "●", 14, EGG_COLOR, ef.x, ef.y, alpha=int(200 * (1.0 - u)))


def draw_button_notice(scene: pg.Surface, notice: bytes, age: float) -> None:
    if notice == b"hold" and age < 2.0:
        text = f"OFF IN {2 - int(age)}"
    elif notice == b"off" and age < 10.0:
        text = "SHUTTING DOWN"
    elif notice == b"error" and age < 5.0:
        text = "SHUTDOWN FAILED"
    else:
        return
    label = glyph(text, 24, GOLD)
    scene.blit(label, label.get_rect(center=(SIZE // 2, 40)))


def run_self_test() -> int:
    """无头快速自检（供自动更新脚本部署前验证），不修改正式存档。"""
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pg.display.init()
    pg.font.init()
    try:
        scene = pg.Surface((SIZE, SIZE))
        tmp_state = Path("/tmp/ascii-tank-selftest.json")
        if tmp_state.exists():
            tmp_state.unlink()
        app = TankApp(tmp_state)
        app.feed()
        for _ in range(90):
            app.update(1.0 / 30.0)
            app.draw(scene)
        app.save_now()
        assert tmp_state.exists(), "self-test state file missing"
        tmp_state.unlink(missing_ok=True)
        tmp_state.with_name(tmp_state.name + ".bak").unlink(missing_ok=True)
        print("SELF_TEST_OK")
        return 0
    finally:
        pg.quit()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="ASCII Tank 隐性养成鱼缸")
    parser.add_argument(
        "--state",
        type=Path,
        default=DEFAULT_STATE_PATH,
        help="养成存档文件路径（开发调试请使用独立临时路径）",
    )
    parser.add_argument("--windowed", action="store_true", help="窗口模式运行（默认全屏）")
    parser.add_argument("--self-test", action="store_true", help="无头冒烟自检后立即退出")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.self_test:
        raise SystemExit(run_self_test())

    if "SSH_CONNECTION" in os.environ and not args.windowed:
        runtime = Path(f"/run/user/{os.getuid()}")
        sockets = [p for p in runtime.glob("wayland-*") if p.is_socket()]
        if len(sockets) != 1:
            raise SystemExit("未找到唯一的 Wayland 桌面，请确认树莓派已登录桌面。")
        os.environ.update(
            XDG_RUNTIME_DIR=str(runtime),
            WAYLAND_DISPLAY=sockets[0].name,
            SDL_VIDEODRIVER="wayland",
        )

    stop_requested = False

    def _handle_stop(signum, frame):
        nonlocal stop_requested
        stop_requested = True

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGHUP, _handle_stop)

    pg.display.init()
    pg.font.init()
    if args.windowed:
        display = pg.display.set_mode((640, 480))
    else:
        display = pg.display.set_mode((0, 0), pg.FULLSCREEN)
        pg.mouse.set_visible(False)
    display.fill("black")
    scene = pg.Surface((SIZE, SIZE))
    box = scene.get_rect(center=display.get_rect().center)

    tank = TankApp(args.state)
    clock = pg.time.Clock()
    print("空格或轻触小屏投喂，按 Q 或 Esc 退出回桌面。", flush=True)

    button = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    inputs: list = []
    button_bound = False
    try:
        button.bind(b"\0ascii-tank.button")
        inputs.append(button)
        button_bound = True
    except OSError as exc:
        print(f"提示：未能绑定按键通道（可能已有鱼缸实例在运行）：{exc}", flush=True)

    notice, since = b"", 0.0
    terminal = sys.stdin.isatty()
    saved_tty = None
    if terminal:
        inputs.append(sys.stdin)
        saved_tty = termios.tcgetattr(sys.stdin)
        tty.setcbreak(sys.stdin)

    try:
        while not stop_requested:
            anim_dt = min(clock.tick(60) / 1000.0, 0.05)
            if inputs:
                ready, _, _ = select.select(inputs, [], [], 0)
            else:
                ready = []

            if button_bound and button in ready:
                notice = button.recv(16)
                since = monotonic()
                if notice == b"feed":
                    tank.feed()
                elif notice in (b"hold", b"off"):
                    # 长按提示或关机指令瞬间立即原子落盘，抢在断电前保住状态
                    tank.save_now()

            if terminal and sys.stdin in ready:
                key = os.read(sys.stdin.fileno(), 1)
                if key in (b"", b"q", b"Q", b"\x1b"):
                    break
                if key == b" ":
                    tank.feed()

            for event in pg.event.get():
                if event.type == pg.QUIT:
                    stop_requested = True
                    break
                if event.type == pg.KEYDOWN:
                    if event.key in (pg.K_ESCAPE, pg.K_q):
                        stop_requested = True
                        break
                    if event.key == pg.K_SPACE:
                        tank.feed()
                elif event.type == pg.FINGERDOWN:
                    tank.feed(event.x * display.get_width() - box.left)
                elif event.type == pg.MOUSEBUTTONDOWN and event.button == 1 and not event.touch:
                    tank.feed(event.pos[0] - box.left)

            tank.update(anim_dt)
            tank.draw(scene)
            draw_button_notice(scene, notice, monotonic() - since)
            display.blit(pg.transform.flip(scene, False, True), box)
            pg.display.flip()
    finally:
        tank.save_now()
        button.close()
        if terminal and saved_tty is not None:
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, saved_tty)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(130)
    finally:
        pg.quit()
