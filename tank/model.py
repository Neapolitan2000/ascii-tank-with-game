"""ASCII Tank 隐性养成数据结构与安全序列化模型。"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Optional

from .config import CARE_CONFIG, CareConfig

SCHEMA_VERSION = 2


def _clamp_float(val: Any, lo: float, hi: float, default: float) -> float:
    try:
        x = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(x):
        return default
    return max(lo, min(hi, x))


def _clamp_int(val: Any, lo: int, hi: int, default: int) -> int:
    try:
        x = int(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, x))


@dataclass
class FishState:
    fish_id: int
    is_initial: bool
    stage: int = 5
    energy: float = 7.0                # 精确颗粒槽 E ∈ [0.0, 10.0]
    grow_sec: float = 0.0              # 本阶累计高饱腹(E>8)秒数
    egg_sec: float = 0.0               # 5阶产卵进度秒数（非5阶恒为0）
    egg_ready_at: Optional[float] = None  # 首次满产卵进度时的世界仿真秒
    low_sec: float = 0.0               # 连续处于 E<=1.0 秒数（降阶用）
    has_shrunk_in_streak: bool = False
    zero_sec: float = 0.0              # 连续处于 E==0 秒数（啃草与1阶48h消失用）
    low_stage1_sec: float = 0.0        # 1阶连续 E<=1.0 秒数（72h防啃草续命用）
    next_graze_zero_sec: float = 10.0 * 3600.0
    burst_rem: float = 42.0            # 单鱼令牌桶剩余拦截额度
    born_at: float = 0.0

    @property
    def discrete_bars(self) -> int:
        if self.energy <= 1e-9:
            return 0
        return min(10, int(math.ceil(self.energy - 1e-9)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "fish_id": self.fish_id,
            "is_initial": self.is_initial,
            "stage": self.stage,
            "energy": round(self.energy, 6),
            "grow_sec": round(self.grow_sec, 3),
            "egg_sec": round(self.egg_sec, 3),
            "egg_ready_at": None if self.egg_ready_at is None else round(self.egg_ready_at, 3),
            "low_sec": round(self.low_sec, 3),
            "has_shrunk_in_streak": self.has_shrunk_in_streak,
            "zero_sec": round(self.zero_sec, 3),
            "low_stage1_sec": round(self.low_stage1_sec, 3),
            "next_graze_zero_sec": round(self.next_graze_zero_sec, 3),
            "burst_rem": round(self.burst_rem, 4),
            "born_at": round(self.born_at, 3),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], cfg: CareConfig = CARE_CONFIG) -> FishState:
        stage = _clamp_int(data.get("stage"), 1, 5, 5)
        energy = _clamp_float(data.get("energy"), 0.0, cfg.max_bars, 7.0)
        egg_sec = _clamp_float(data.get("egg_sec"), 0.0, cfg.egg_required_hours * 3600.0, 0.0) if stage == 5 else 0.0
        egg_ready = data.get("egg_ready_at")
        egg_ready_at = None if (egg_ready is None or stage != 5) else _clamp_float(egg_ready, 0.0, 1e13, 0.0)
        return cls(
            fish_id=_clamp_int(data.get("fish_id"), 1, 10**9, 1),
            is_initial=bool(data.get("is_initial", False)),
            stage=stage,
            energy=energy,
            grow_sec=_clamp_float(data.get("grow_sec"), 0.0, 1e9, 0.0) if stage < 5 else 0.0,
            egg_sec=egg_sec,
            egg_ready_at=egg_ready_at,
            low_sec=_clamp_float(data.get("low_sec"), 0.0, 1e9, 0.0),
            has_shrunk_in_streak=bool(data.get("has_shrunk_in_streak", False)),
            zero_sec=_clamp_float(data.get("zero_sec"), 0.0, 1e9, 0.0),
            low_stage1_sec=_clamp_float(data.get("low_stage1_sec"), 0.0, 1e9, 0.0),
            next_graze_zero_sec=_clamp_float(
                data.get("next_graze_zero_sec"),
                0.0,
                1e9,
                cfg.graze_first_zero_hours * 3600.0,
            ),
            burst_rem=_clamp_float(data.get("burst_rem"), 0.0, cfg.single_fish_burst_cap, cfg.single_fish_burst_cap),
            born_at=_clamp_float(data.get("born_at"), 0.0, 1e13, 0.0),
        )


@dataclass
class EggState:
    egg_id: int
    laid_at: float
    hatch_at: float
    x: float
    y: float = 438.0
    settled: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "egg_id": self.egg_id,
            "laid_at": round(self.laid_at, 3),
            "hatch_at": round(self.hatch_at, 3),
            "x": round(self.x, 2),
            "y": round(self.y, 2),
            "settled": self.settled,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EggState:
        laid = _clamp_float(data.get("laid_at"), 0.0, 1e13, 0.0)
        hatch = _clamp_float(data.get("hatch_at"), laid, 1e13, laid + 86400.0)
        return cls(
            egg_id=_clamp_int(data.get("egg_id"), 1, 10**9, 1),
            laid_at=laid,
            hatch_at=hatch,
            x=_clamp_float(data.get("x"), 140.0, 310.0, 225.0),
            y=_clamp_float(data.get("y"), 100.0, 444.0, 438.0),
            settled=bool(data.get("settled", True)),
        )


@dataclass
class PlantState:
    stage: int = 2
    hp: int = 8
    food: int = 0
    digest_sec: float = 0.0
    full_sec: float = 0.0
    graze_cd_until: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "hp": self.hp,
            "food": self.food,
            "digest_sec": round(self.digest_sec, 3),
            "full_sec": round(self.full_sec, 3),
            "graze_cd_until": round(self.graze_cd_until, 3),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], cfg: CareConfig = CARE_CONFIG) -> PlantState:
        stage = _clamp_int(data.get("stage"), 1, 4, cfg.initial_plant_stage)
        hp_cap = cfg.plant_hp_caps[stage - 1]
        food_cap = cfg.plant_food_caps[stage - 1]
        return cls(
            stage=stage,
            hp=_clamp_int(data.get("hp"), cfg.plant_min_hp, hp_cap, hp_cap),
            food=_clamp_int(data.get("food"), 0, food_cap, 0),
            digest_sec=_clamp_float(data.get("digest_sec"), 0.0, cfg.plant_digest_hours_per_flake * 3600.0, 0.0),
            full_sec=_clamp_float(data.get("full_sec"), 0.0, cfg.plant_grow_full_hours * 3600.0, 0.0),
            graze_cd_until=_clamp_float(data.get("graze_cd_until"), 0.0, 1e13, 0.0),
        )


@dataclass
class PendingFlake:
    """在途已绑定归属的饲料，确保刚投喂即关机也能在离线推进中精确结算一次。"""
    flake_id: int
    owner_fish_id: Optional[int]   # None 表示直沉底喂草（PLANT）
    settle_at: float               # 离线预计结算的世界仿真秒
    stage_snapshot: int = 5        # 绑定时鱼的阶数（用于颗粒换算）

    def to_dict(self) -> dict[str, Any]:
        return {
            "flake_id": self.flake_id,
            "owner_fish_id": self.owner_fish_id,
            "settle_at": round(self.settle_at, 3),
            "stage_snapshot": self.stage_snapshot,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PendingFlake:
        owner = data.get("owner_fish_id")
        return cls(
            flake_id=_clamp_int(data.get("flake_id"), 1, 10**9, 1),
            owner_fish_id=None if owner is None else _clamp_int(owner, 1, 10**9, 1),
            settle_at=_clamp_float(data.get("settle_at"), 0.0, 1e13, 0.0),
            stage_snapshot=_clamp_int(data.get("stage_snapshot"), 1, 5, 5),
        )


@dataclass
class TankWorldState:
    schema_version: int = SCHEMA_VERSION
    world_seed: int = 20261224
    sim_time: float = 0.0               # 逻辑仿真累计秒数（单调递增）
    last_trusted_utc: Optional[float] = None
    next_fish_id: int = 2
    next_egg_id: int = 1
    next_flake_id: int = 1
    graze_roll_seq: int = 0             # 确定性啃草判定序列号
    tank_burst_rem: float = 55.0
    last_feed_sim_time: float = -1e9
    fish: list[FishState] = field(default_factory=list)
    eggs: list[EggState] = field(default_factory=list)
    plant: PlantState = field(default_factory=PlantState)
    pending_flakes: list[PendingFlake] = field(default_factory=list)
    # 离线未校时期间缓存的相对投喂事件（秒偏移），待联网校时后回填
    unsynced_elapsed_sec: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "world_seed": self.world_seed,
            "sim_time": round(self.sim_time, 3),
            "last_trusted_utc": None if self.last_trusted_utc is None else round(self.last_trusted_utc, 3),
            "next_fish_id": self.next_fish_id,
            "next_egg_id": self.next_egg_id,
            "next_flake_id": self.next_flake_id,
            "graze_roll_seq": self.graze_roll_seq,
            "tank_burst_rem": round(self.tank_burst_rem, 4),
            "last_feed_sim_time": round(self.last_feed_sim_time, 3),
            "fish": [f.to_dict() for f in self.fish],
            "eggs": [e.to_dict() for e in self.eggs],
            "plant": self.plant.to_dict(),
            "pending_flakes": [pf.to_dict() for pf in self.pending_flakes],
            "unsynced_elapsed_sec": round(self.unsynced_elapsed_sec, 3),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], cfg: CareConfig = CARE_CONFIG) -> TankWorldState:
        if not isinstance(data, dict):
            raise ValueError("存档根对象不是字典")
        sim_time = _clamp_float(data.get("sim_time"), 0.0, 1e13, 0.0)
        raw_utc = data.get("last_trusted_utc")
        last_utc = None if raw_utc is None else _clamp_float(raw_utc, 1_577_836_800.0, 4_102_444_800.0, 0.0)
        if last_utc == 0.0:
            last_utc = None

        fish_raw = data.get("fish")
        if not isinstance(fish_raw, list) or not fish_raw:
            raise ValueError("存档缺少鱼列表")
        fish = [FishState.from_dict(item, cfg) for item in fish_raw[: cfg.max_fish_and_eggs] if isinstance(item, dict)]
        if not fish:
            raise ValueError("存档鱼数据无效")
        # 保证恰有一条初始鱼
        if not any(f.is_initial for f in fish):
            fish[0].is_initial = True

        eggs_raw = data.get("eggs", [])
        eggs = [EggState.from_dict(item) for item in eggs_raw if isinstance(item, dict)]
        max_eggs = max(0, cfg.max_fish_and_eggs - len(fish))
        eggs = eggs[:max_eggs]

        plant_raw = data.get("plant", {})
        plant = PlantState.from_dict(plant_raw if isinstance(plant_raw, dict) else {}, cfg)

        pending_raw = data.get("pending_flakes", [])
        pending = [PendingFlake.from_dict(item) for item in pending_raw if isinstance(item, dict)]

        max_fid = max(f.fish_id for f in fish)
        max_eid = max((e.egg_id for e in eggs), default=0)
        max_flid = max((pf.flake_id for pf in pending), default=0)

        return cls(
            schema_version=SCHEMA_VERSION,
            world_seed=_clamp_int(data.get("world_seed"), 1, 2**31 - 1, 20261224),
            sim_time=sim_time,
            last_trusted_utc=last_utc,
            next_fish_id=max(_clamp_int(data.get("next_fish_id"), 2, 10**9, max_fid + 1), max_fid + 1),
            next_egg_id=max(_clamp_int(data.get("next_egg_id"), 1, 10**9, max_eid + 1), max_eid + 1),
            next_flake_id=max(_clamp_int(data.get("next_flake_id"), 1, 10**9, max_flid + 1), max_flid + 1),
            graze_roll_seq=_clamp_int(data.get("graze_roll_seq"), 0, 10**9, 0),
            tank_burst_rem=_clamp_float(data.get("tank_burst_rem"), 0.0, cfg.tank_burst_cap, cfg.tank_burst_cap),
            last_feed_sim_time=_clamp_float(data.get("last_feed_sim_time"), -1e9, sim_time, -1e9),
            fish=fish,
            eggs=eggs,
            plant=plant,
            pending_flakes=pending,
            unsynced_elapsed_sec=_clamp_float(data.get("unsynced_elapsed_sec"), 0.0, 1e9, 0.0),
        )
