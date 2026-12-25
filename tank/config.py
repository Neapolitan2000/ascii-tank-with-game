"""ASCII Tank 隐性养成 v2（A 方案 · 30 粒 / 超线性食量）全局参数常量表。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FishStageVisual:
    stage: int
    body_right: str       # 从尾到头
    body_left: str        # 从尾到头（绘制时乘 direction=-1，屏幕呈现为镜像）
    mouth_open_right: str
    mouth_open_left: str
    turn_right: str
    turn_left: str
    font_sizes: tuple[int, ...]
    nose: float
    edge: float
    bubble_min: float
    bubble_max: float
    wave_scale: float


@dataclass(frozen=True)
class CareConfig:
    # 画布与基础配色（全缸统一电光青）
    size: int = 450
    cyan: str = "#25eaff"
    blue: str = "#12bbff"
    mint: str = "#16ffbd"
    gold: str = "#ffdf67"
    egg_color: str = "#c4f6ff"

    # 投喂与物理下沉
    flakes_per_press: int = 30
    edible_per_press: int = 27
    sink_guaranteed_per_press: int = 3
    flake_terminal_vy: float = 26.0
    flake_vy_damping: float = 1.3
    flake_flight_estimate_sec: float = 13.0

    # 连续时间吞咽令牌桶
    single_fish_burst_cap: float = 42.0
    tank_burst_cap: float = 55.0
    burst_hold_sec: float = 2.0
    single_fish_recover_per_sec: float = 5.0
    tank_recover_per_sec: float = 6.5

    # 鱼 5 阶数值（索引 0..4 对应 1..5 阶）
    flakes_per_bar: tuple[int, ...] = (1, 2, 3, 4, 6)
    max_bars: float = 10.0
    guard_energy: tuple[float, ...] = (10.0, 10.0, 10.0, 9.0, 7.0)
    growth_hours: tuple[float, ...] = (2.5, 4.0, 5.5, 7.0, float("inf"))
    high_energy_threshold: float = 8.0      # 严格大于 8.0（即 9~10 格）
    low_energy_threshold: float = 1.0       # 小于等于 1.0（即 0~1 格）
    stage_up_min_energy: float = 6.0        # 升级保底饱腹，根除 1->2 阶当晚饿退

    # 消化与随饥饿动态悬停
    digest_eq_minutes: float = 110.0
    rest_digest_multiplier: float = 0.10
    # 对应离散饱腹档: (4..10, 2..3, 1, 0)
    hover_shares: tuple[float, float, float, float] = (0.15, 0.25, 0.45, 0.65)
    rest_seconds_ranges: tuple[tuple[float, float], ...] = (
        (3.0, 5.0),
        (5.0, 7.0),
        (7.0, 11.0),
        (10.0, 16.0),
    )

    # 缩小与消失
    shrink_first_hours: float = 16.0
    shrink_next_hours: float = 24.0
    vanish_zero_hours: float = 48.0
    vanish_low_hours: float = 72.0

    # 产卵与孵化
    egg_required_hours: float = 20.0
    egg_gain_per_hour: float = 1.0
    egg_decay_per_hour: float = 0.45
    egg_hatch_hours: float = 24.0
    egg_hatch_prob: float = 0.70
    max_fish_and_eggs: int = 5
    newborn_energy: float = 5.0

    # 初始开局
    initial_fish_stage: int = 5
    initial_fish_energy: float = 7.0
    initial_plant_stage: int = 2
    initial_plant_hp: int = 8

    # 水草 4 阶（固定位置与新增顺序：左内124 -> 右内316 -> 右外384 -> 左外60）
    plant_roots_order: tuple[int, ...] = (124, 316, 384, 60)
    # 按 x 升序 (60, 124, 316, 384) 对应的各阶高度（0 表示未长出）
    plant_heights_by_stage: tuple[tuple[int, int, int, int], ...] = (
        (0, 2, 0, 0),  # 1 阶
        (0, 3, 2, 0),  # 2 阶（开局）
        (0, 4, 3, 2),  # 3 阶
        (2, 5, 4, 3),  # 4 阶（最大）
    )
    plant_x_positions: tuple[int, int, int, int] = (60, 124, 316, 384)
    plant_hp_caps: tuple[int, ...] = (4, 8, 12, 16)
    plant_food_caps: tuple[int, ...] = (6, 20, 32, 44)
    plant_digest_hours_per_flake: float = 1.0
    plant_grow_full_hours: float = 2.5
    plant_min_hp: int = 1
    # 受损未退阶时最高草顶节 alpha（损 0/1/2/3 点）
    plant_damage_alphas: tuple[int, int, int, int] = (255, 195, 145, 100)

    # 饿鱼啃草
    graze_first_zero_hours: float = 10.0
    graze_retry_hours: float = 6.0
    graze_prob: float = 0.30
    graze_global_cd_hours: float = 12.0
    graze_energy_gain: float = 1.0
    graze_plant_damage: int = 1


# 1~5 阶 ASCII 鱼视觉规格（从尾到头编码，每升 1 阶严格 +1 字符）
FISH_VISUALS: dict[int, FishStageVisual] = {
    1: FishStageVisual(
        stage=1,
        body_right=">o>",
        body_left="<o<",
        mouth_open_right=">o<",
        mouth_open_left="<o>",
        turn_right=">o>",
        turn_left="<o<",
        font_sizes=(21, 19, 21),
        nose=14.0,
        edge=36.0,
        bubble_min=10.0,
        bubble_max=16.0,
        wave_scale=0.38,
    ),
    2: FishStageVisual(
        stage=2,
        body_right="><o>",
        body_left="<>o<",
        mouth_open_right="><o<",
        mouth_open_left="<>o>",
        turn_right=">|o>",
        turn_left="<|o<",
        font_sizes=(22, 22, 21, 22),
        nose=24.0,
        edge=42.0,
        bubble_min=12.0,
        bubble_max=20.0,
        wave_scale=0.52,
    ),
    3: FishStageVisual(
        stage=3,
        body_right="><(o>",
        body_left="<>)o<",
        mouth_open_right="><(o<",
        mouth_open_left="<>)o>",
        turn_right="><|o>",
        turn_left="<>|o<",
        font_sizes=(25, 25, 31, 24, 26),
        nose=37.0,
        edge=55.0,
        bubble_min=13.0,
        bubble_max=25.0,
        wave_scale=0.68,
    ),
    4: FishStageVisual(
        stage=4,
        body_right="><((o>",
        body_left="<>))o<",
        mouth_open_right="><((o<",
        mouth_open_left="<>))o>",
        turn_right="><||o>",
        turn_left="<>||o<",
        font_sizes=(29, 29, 34, 36, 27, 29),
        nose=50.0,
        edge=68.0,
        bubble_min=15.0,
        bubble_max=30.0,
        wave_scale=0.84,
    ),
    5: FishStageVisual(
        stage=5,
        body_right="><(((o>",
        body_left="<>)))o<",
        mouth_open_right="><(((o<",
        mouth_open_left="<>)))o>",
        turn_right="><|||o>",
        turn_left="<>|||o<",
        font_sizes=(32, 32, 33, 40, 34, 30, 32),
        nose=62.0,
        edge=83.0,
        bubble_min=16.0,
        bubble_max=35.0,
        wave_scale=1.0,
    ),
}

CARE_CONFIG = CareConfig()
