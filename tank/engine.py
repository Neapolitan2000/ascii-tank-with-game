"""ASCII Tank 隐性养成核心引擎（v2 A 方案，在线与离线 100% 同源）。"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from typing import Mapping, Optional

from .config import CARE_CONFIG, CareConfig
from .model import EggState, FishState, PendingFlake, PlantState, TankWorldState

EPS = 1e-9


@dataclass
class FeedPlan:
    """单次按键投喂的确定性归属计划，供画面生成对应物理颗粒与追食目标。"""
    flakes: list[PendingFlake]
    assigned_counts: dict[int, int]
    bottom_count: int


@dataclass
class StepEvents:
    """一次推进产生的关键生态事件，驱动视觉动画与即时存档。"""
    laid_eggs: list[tuple[int, EggState]] = field(default_factory=list)    # (mother_fish_id, egg)
    hatched_fish: list[tuple[EggState, FishState]] = field(default_factory=list)
    failed_eggs: list[EggState] = field(default_factory=list)
    grazed_fish_ids: list[int] = field(default_factory=list)
    stage_changed_fish_ids: list[int] = field(default_factory=list)
    plant_stage_changed: bool = False
    vanished_fish_ids: list[int] = field(default_factory=list)

    @property
    def has_critical_event(self) -> bool:
        return bool(
            self.laid_eggs
            or self.hatched_fish
            or self.failed_eggs
            or self.grazed_fish_ids
            or self.stage_changed_fish_ids
            or self.plant_stage_changed
            or self.vanished_fish_ids
        )


def _deterministic_u01(world_seed: int, tag: str, seq: int) -> float:
    """确定性 [0, 1) 伪随机数：防重启 SL 重抽孵化与离线啃草结果。"""
    digest = hashlib.sha256(f"{world_seed}:{tag}:{seq}".encode("ascii")).digest()
    val = int.from_bytes(digest[:8], "big")
    return val / float(1 << 64)


def egg_will_hatch(world_seed: int, egg_id: int, cfg: CareConfig = CARE_CONFIG) -> bool:
    return _deterministic_u01(world_seed, "egg_hatch", egg_id) < cfg.egg_hatch_prob


def create_initial_world(
    now_utc: Optional[float] = None,
    world_seed: int = 20261224,
    cfg: CareConfig = CARE_CONFIG,
) -> TankWorldState:
    init_fish = FishState(
        fish_id=1,
        is_initial=True,
        stage=cfg.initial_fish_stage,
        energy=cfg.initial_fish_energy,
        next_graze_zero_sec=cfg.graze_first_zero_hours * 3600.0,
        burst_rem=cfg.single_fish_burst_cap,
        born_at=0.0,
    )
    return TankWorldState(
        world_seed=world_seed,
        sim_time=0.0,
        last_trusted_utc=now_utc,
        next_fish_id=2,
        next_egg_id=1,
        next_flake_id=1,
        graze_roll_seq=0,
        tank_burst_rem=cfg.tank_burst_cap,
        last_feed_sim_time=-1e9,
        fish=[init_fish],
        eggs=[],
        plant=PlantState(
            stage=cfg.initial_plant_stage,
            hp=cfg.initial_plant_hp,
            food=0,
        ),
        pending_flakes=[],
    )


def _recover_burst_tokens(world: TankWorldState, cfg: CareConfig) -> None:
    dt = world.sim_time - world.last_feed_sim_time
    if dt > cfg.burst_hold_sec:
        rec = dt - cfg.burst_hold_sec
        world.tank_burst_rem = min(cfg.tank_burst_cap, world.tank_burst_rem + rec * cfg.tank_recover_per_sec)
        for f in world.fish:
            f.burst_rem = min(cfg.single_fish_burst_cap, f.burst_rem + rec * cfg.single_fish_recover_per_sec)


def _projected_energy(world: TankWorldState, fish: FishState, cfg: CareConfig) -> float:
    """计算鱼当前能量加上已在途未吞咽颗粒的预计能量，防止连按重复占胃。"""
    c_s = cfg.flakes_per_bar[fish.stage - 1]
    in_flight = sum(1 for pf in world.pending_flakes if pf.owner_fish_id == fish.fish_id)
    return min(cfg.max_bars, fish.energy + in_flight / float(c_s))


def apply_feed(world: TankWorldState, cfg: CareConfig = CARE_CONFIG) -> FeedPlan:
    """
    按下一次投喂（30 粒 = 27 可追 + 3 外沿必沉底），按三段确定性协议立刻绑定每粒归属：
    1. 初始鱼补足 guard_E[stage]
    2. 全缸未达 7.0 格的鱼按 E 最低优先 -> 低阶优先 -> 出生顺序补足
    3. 盈余优先供给成长期幼鱼(1~4阶)吃满，再供给5阶成鱼吃满；未分完的全部沉底喂草
    """
    _recover_burst_tokens(world, cfg)

    proj: dict[int, float] = {f.fish_id: _projected_energy(world, f, cfg) for f in world.fish}
    assigned: dict[int, int] = {f.fish_id: 0 for f in world.fish}
    avail = cfg.edible_per_press

    def can_take(f: FishState) -> bool:
        return (
            avail >= 1
            and world.tank_burst_rem >= 1.0 - EPS
            and f.burst_rem >= 1.0 - EPS
            and proj[f.fish_id] < cfg.max_bars - EPS
        )

    def give_one(f: FishState) -> bool:
        nonlocal avail
        if not can_take(f):
            return False
        c_s = cfg.flakes_per_bar[f.stage - 1]
        avail -= 1
        world.tank_burst_rem = max(0.0, world.tank_burst_rem - 1.0)
        f.burst_rem = max(0.0, f.burst_rem - 1.0)
        proj[f.fish_id] = min(cfg.max_bars, proj[f.fish_id] + 1.0 / float(c_s))
        assigned[f.fish_id] += 1
        return True

    # 第一段：初始鱼保底档（留 0.02 格慢按餐内消化容差，防止因 15 秒间隔微消化多抢 1 粒挤占第 2 条鱼）
    init_fish = next((f for f in world.fish if f.is_initial), None)
    if init_fish is not None:
        guard = cfg.guard_energy[init_fish.stage - 1]
        while proj[init_fish.fish_id] < guard - 0.02:
            if not give_one(init_fish):
                break

    # 第二段：全缸生存档（< 7.0 格）
    while avail >= 1 and world.tank_burst_rem >= 1.0 - EPS:
        cands = [f for f in world.fish if proj[f.fish_id] < 7.0 - EPS and can_take(f)]
        if not cands:
            break
        cands.sort(key=lambda f: (round(proj[f.fish_id], 6), f.stage, f.fish_id))
        if not give_one(cands[0]):
            break

    # 第三段：成长/盈余档（先成长期幼鱼 1~4 阶，再 5 阶成鱼）
    while avail >= 1 and world.tank_burst_rem >= 1.0 - EPS:
        young = [f for f in world.fish if f.stage < 5 and can_take(f)]
        cands = young if young else [f for f in world.fish if can_take(f)]
        if not cands:
            break
        cands.sort(key=lambda f: (round(proj[f.fish_id], 6), f.stage, f.fish_id))
        if not give_one(cands[0]):
            break

    # 刷新冻结时间戳
    world.last_feed_sim_time = world.sim_time

    # 生成在途颗粒列表
    new_flakes: list[PendingFlake] = []
    # 鱼归属颗粒（按预计吞咽顺序错开离线结算时间 2.5s ~ 11.5s）
    fish_by_id = {f.fish_id: f for f in world.fish}
    eat_idx = 0
    total_eaten = sum(assigned.values())
    for fid, count in assigned.items():
        if count <= 0:
            continue
        f_obj = fish_by_id[fid]
        for _ in range(count):
            frac = eat_idx / max(1, total_eaten)
            eat_idx += 1
            pf = PendingFlake(
                flake_id=world.next_flake_id,
                owner_fish_id=fid,
                settle_at=world.sim_time + 2.5 + 8.5 * frac,
                stage_snapshot=f_obj.stage,
            )
            world.next_flake_id += 1
            new_flakes.append(pf)

    # 外沿保底沉底 + 未分完余粮，全部标为 PLANT (owner_fish_id=None)
    bottom_count = cfg.sink_guaranteed_per_press + avail
    for i in range(bottom_count):
        pf = PendingFlake(
            flake_id=world.next_flake_id,
            owner_fish_id=None,
            settle_at=world.sim_time + cfg.flake_flight_estimate_sec + 0.05 * i,
            stage_snapshot=0,
        )
        world.next_flake_id += 1
        new_flakes.append(pf)

    world.pending_flakes.extend(new_flakes)
    return FeedPlan(flakes=new_flakes, assigned_counts=assigned, bottom_count=bottom_count)


def _apply_flake_to_fish(fish: FishState, stage_snapshot: int, cfg: CareConfig) -> None:
    # 优先使用鱼当前阶数；仅当升阶刚发生但颗粒在途时也不超出满胃
    c_s = cfg.flakes_per_bar[fish.stage - 1]
    fish.energy = min(cfg.max_bars, fish.energy + 1.0 / float(c_s))
    if fish.energy > cfg.low_energy_threshold + EPS:
        fish.low_sec = 0.0
        fish.low_stage1_sec = 0.0
        fish.has_shrunk_in_streak = False
    if fish.energy > EPS:
        fish.zero_sec = 0.0
        fish.next_graze_zero_sec = cfg.graze_first_zero_hours * 3600.0


def _apply_flake_to_plant(plant: PlantState, cfg: CareConfig) -> None:
    cap_food = cfg.plant_food_caps[plant.stage - 1]
    cap_hp = cfg.plant_hp_caps[plant.stage - 1]
    was_empty = plant.food == 0

    # 残血救急保护：若处于 2+ 阶合法濒危残血（距退阶线仅差 1 HP，如 2 阶 5 HP）且之前空槽，
    # 首粒沉底立即触发 1 点应急回血，防止 1h 消化空窗内被瞬啃退阶。
    if was_empty and plant.stage > 1 and plant.hp == cfg.plant_hp_caps[plant.stage - 2] + 1:
        plant.hp = min(cap_hp, plant.hp + 1)
        plant.digest_sec = 0.0
        return

    plant.food = min(cap_food, plant.food + 1)
    if was_empty or plant.food >= cap_food:
        plant.digest_sec = 0.0


def settle_flake_eaten(world: TankWorldState, flake_id: int, cfg: CareConfig = CARE_CONFIG) -> bool:
    """画面鱼嘴吞下指定颗粒时调用，严格仅结算一次。"""
    for idx, pf in enumerate(world.pending_flakes):
        if pf.flake_id == flake_id:
            world.pending_flakes.pop(idx)
            if pf.owner_fish_id is not None:
                fish = next((f for f in world.fish if f.fish_id == pf.owner_fish_id), None)
                if fish is not None:
                    _apply_flake_to_fish(fish, pf.stage_snapshot, cfg)
                    return True
            _apply_flake_to_plant(world.plant, cfg)
            return True
    return False


def settle_flake_bottom(world: TankWorldState, flake_id: int, cfg: CareConfig = CARE_CONFIG) -> bool:
    """画面颗粒触底时调用：归属鱼的保底粒若因极端动画偏差未能嘴碰，仍按 owner 结算；PLANT 粒入水草。"""
    for idx, pf in enumerate(world.pending_flakes):
        if pf.flake_id == flake_id:
            world.pending_flakes.pop(idx)
            if pf.owner_fish_id is not None:
                fish = next((f for f in world.fish if f.fish_id == pf.owner_fish_id), None)
                if fish is not None:
                    _apply_flake_to_fish(fish, pf.stage_snapshot, cfg)
                    return True
            _apply_flake_to_plant(world.plant, cfg)
            return True
    return False


def _pick_egg_x(world: TankWorldState, mother_x: Optional[float] = None) -> float:
    """在缸底中央空地 [165, 285] 选一个不与已有卵重叠（间距 >= 18px）的横坐标。"""
    candidates = []
    if mother_x is not None:
        base = max(165.0, min(285.0, mother_x))
        candidates.append(base)
    # 确定性备选槽位（围绕中区均匀错开）
    for offset in (0.0, -24.0, 24.0, -48.0, 48.0, -12.0, 12.0, -36.0, 36.0):
        candidates.append(225.0 + offset)
    for cx in candidates:
        if all(abs(cx - e.x) >= 18.0 for e in world.eggs):
            return cx
    return 165.0 + ((world.next_egg_id * 29) % 120)


def _mean_eq_swim_rate(energy: float, cfg: CareConfig) -> float:
    if energy > 3.0 + EPS:
        r = cfg.hover_shares[0]
    elif energy > 1.0 + EPS:
        r = cfg.hover_shares[1]
    elif energy > EPS:
        r = cfg.hover_shares[2]
    else:
        r = cfg.hover_shares[3]
    return (1.0 - r) + cfg.rest_digest_multiplier * r


def _step_core(
    world: TankWorldState,
    dt: float,
    eq_swim_rates: Optional[Mapping[int, float]],
    events: StepEvents,
    cfg: CareConfig,
    mother_x_map: Optional[Mapping[int, float]] = None,
    force_graze_hit: bool = False,
) -> None:
    """
    推进一个固定小步长 dt 秒，严格遵循同刻优先级：
    1. 水草满血满腹升阶 & 整点离散消化回血
    2. 鱼高饱腹升阶 / 产卵进度积累 / 低饱腹产卵倒退
    3. 卵到期孵化/失败 & 幼鱼 1 阶 48h/72h 消失（先释放鱼位）
    4. 满进度成鱼排卵（含憋卵腾位排出）
    5. 鱼消化扣格 -> 连续低饱腹降阶（降入 1 阶重置消失计时）
    6. 饿鱼啃草判定与水草退阶
    """
    if dt <= 0.0:
        return

    world.sim_time += dt
    t = world.sim_time
    tau_sec = cfg.digest_eq_minutes * 60.0
    egg_req_sec = cfg.egg_required_hours * 3600.0
    shrink_first_sec = cfg.shrink_first_hours * 3600.0
    shrink_next_sec = cfg.shrink_next_hours * 3600.0
    vanish_zero_sec = cfg.vanish_zero_hours * 3600.0
    vanish_low_sec = cfg.vanish_low_hours * 3600.0
    plant_dig_sec = cfg.plant_digest_hours_per_flake * 3600.0
    plant_grow_sec = cfg.plant_grow_full_hours * 3600.0

    # --- 1. 水草满血满腹生长 & 整点离散消化回血 ---
    p = world.plant
    cap_food = cfg.plant_food_caps[p.stage - 1]
    cap_hp = cfg.plant_hp_caps[p.stage - 1]
    if p.stage < 4 and p.food >= cap_food and p.hp >= cap_hp:
        p.full_sec += dt
        if p.full_sec >= plant_grow_sec - EPS:
            p.stage += 1
            p.hp = min(cfg.plant_hp_caps[p.stage - 1], p.hp + 4)
            p.full_sec = 0.0
            events.plant_stage_changed = True
    if p.food > 0:
        p.digest_sec += dt
        while p.digest_sec >= plant_dig_sec - EPS and p.food > 0:
            p.digest_sec = max(0.0, p.digest_sec - plant_dig_sec)
            p.food -= 1
            cur_hp_cap = cfg.plant_hp_caps[p.stage - 1]
            if p.hp < cur_hp_cap:
                p.hp += 1
        if p.food == 0:
            p.digest_sec = 0.0
    else:
        p.digest_sec = 0.0

    # --- 2. 鱼高饱腹升阶 & 产卵进度增减 ---
    for f in world.fish:
        if f.energy > cfg.high_energy_threshold + EPS:
            if f.stage < 5:
                f.grow_sec += dt
                need_sec = cfg.growth_hours[f.stage - 1] * 3600.0
                if f.grow_sec >= need_sec - EPS:
                    old_stage = f.stage
                    f.stage += 1
                    f.grow_sec = 0.0
                    f.egg_sec = 0.0
                    f.egg_ready_at = None
                    conv = f.energy * (cfg.flakes_per_bar[old_stage - 1] / float(cfg.flakes_per_bar[f.stage - 1]))
                    f.energy = min(cfg.max_bars, max(cfg.stage_up_min_energy, conv))
                    events.stage_changed_fish_ids.append(f.fish_id)
            else:
                if f.egg_sec < egg_req_sec - EPS:
                    f.egg_sec = min(egg_req_sec, f.egg_sec + dt * cfg.egg_gain_per_hour)
                    if f.egg_sec >= egg_req_sec - EPS and f.egg_ready_at is None:
                        f.egg_ready_at = t
        elif f.stage == 5 and f.energy <= cfg.low_energy_threshold + EPS and f.egg_sec > 0.0:
            f.egg_sec = max(0.0, f.egg_sec - dt * cfg.egg_decay_per_hour)
            if f.egg_sec < egg_req_sec - EPS:
                f.egg_ready_at = None

    # --- 3. 卵到期孵化 / 失败（先释放名额） ---
    remaining_eggs: list[EggState] = []
    for egg in world.eggs:
        if t >= egg.hatch_at - EPS:
            if egg_will_hatch(world.world_seed, egg.egg_id, cfg) and len(world.fish) < cfg.max_fish_and_eggs:
                newborn = FishState(
                    fish_id=world.next_fish_id,
                    is_initial=False,
                    stage=1,
                    energy=cfg.newborn_energy,
                    next_graze_zero_sec=cfg.graze_first_zero_hours * 3600.0,
                    burst_rem=cfg.single_fish_burst_cap,
                    born_at=t,
                )
                world.next_fish_id += 1
                world.fish.append(newborn)
                events.hatched_fish.append((egg, newborn))
            else:
                events.failed_eggs.append(egg)
        else:
            remaining_eggs.append(egg)
    world.eggs = remaining_eggs

    # --- 4. 产卵（按先成熟者优先 -> 出生顺序） ---
    mature = [
        f
        for f in world.fish
        if f.stage == 5 and f.energy > cfg.high_energy_threshold + EPS and f.egg_sec >= egg_req_sec - EPS
    ]
    mature.sort(key=lambda f: (f.egg_ready_at if f.egg_ready_at is not None else t, f.fish_id))
    for f in mature:
        if len(world.fish) + len(world.eggs) < cfg.max_fish_and_eggs:
            mx = None if mother_x_map is None else mother_x_map.get(f.fish_id)
            egg = EggState(
                egg_id=world.next_egg_id,
                laid_at=t,
                hatch_at=t + cfg.egg_hatch_hours * 3600.0,
                x=_pick_egg_x(world, mx),
                y=438.0,
                settled=(mother_x_map is None),
            )
            world.next_egg_id += 1
            world.eggs.append(egg)
            f.egg_sec = 0.0
            f.egg_ready_at = None
            events.laid_eggs.append((f.fish_id, egg))

    # --- 5. 鱼消化、连续低饱腹降阶 & 1 阶新生鱼消失 ---
    vanished_ids: set[int] = set()
    graze_candidates: list[FishState] = []

    for f in world.fish:
        # 5a. 消化
        if f.energy > EPS:
            if eq_swim_rates is not None and f.fish_id in eq_swim_rates:
                rate = eq_swim_rates[f.fish_id]
            else:
                rate = _mean_eq_swim_rate(f.energy, cfg)
            f.energy = max(0.0, f.energy - (dt * rate) / tau_sec)

        # 5b. 连续低饱腹（0~1 格） -> 降阶 & 1 阶 72h 淘汰
        if f.energy <= cfg.low_energy_threshold + EPS:
            f.low_sec += dt
            if f.stage == 1:
                f.low_stage1_sec += dt
            thresh = shrink_next_sec if f.has_shrunk_in_streak else shrink_first_sec
            if f.low_sec >= thresh - EPS:
                f.low_sec = max(0.0, f.low_sec - thresh)
                f.has_shrunk_in_streak = True
                if f.stage > 1:
                    f.stage -= 1
                    f.grow_sec = 0.0
                    f.egg_sec = 0.0
                    f.egg_ready_at = None
                    events.stage_changed_fish_ids.append(f.fish_id)
                    # 关键红队修复：刚降入 1 阶时重置消失计时，防止当帧瞬亡
                    if f.stage == 1:
                        f.zero_sec = 0.0
                        f.low_stage1_sec = 0.0
            if not f.is_initial and f.stage == 1 and f.low_stage1_sec >= vanish_low_sec - EPS:
                vanished_ids.add(f.fish_id)
        else:
            f.low_sec = 0.0
            f.low_stage1_sec = 0.0
            f.has_shrunk_in_streak = False

        # 5c. 连续 0 饱腹 -> 啃草机会 & 1 阶 48h 淘汰
        if f.energy <= EPS:
            f.zero_sec += dt
            if f.zero_sec >= f.next_graze_zero_sec - EPS:
                f.next_graze_zero_sec += cfg.graze_retry_hours * 3600.0
                graze_candidates.append(f)
            if not f.is_initial and f.stage == 1 and f.zero_sec >= vanish_zero_sec - EPS:
                vanished_ids.add(f.fish_id)
        else:
            f.zero_sec = 0.0
            f.next_graze_zero_sec = cfg.graze_first_zero_hours * 3600.0

    if vanished_ids:
        events.vanished_fish_ids.extend(sorted(vanished_ids))
        world.fish = [f for f in world.fish if f.fish_id not in vanished_ids]

    # --- 6. 饿鱼啃草与水草退阶 ---
    if graze_candidates and t >= p.graze_cd_until - EPS and p.hp > cfg.plant_min_hp:
        graze_candidates.sort(key=lambda f: (-f.zero_sec, f.fish_id))
        for f in graze_candidates:
            if f.fish_id in vanished_ids or f.energy > EPS:
                continue
            world.graze_roll_seq += 1
            hit = force_graze_hit or (_deterministic_u01(world.world_seed, "graze", world.graze_roll_seq) < cfg.graze_prob)
            if hit:
                f.energy = min(cfg.max_bars, f.energy + cfg.graze_energy_gain)
                f.zero_sec = 0.0
                f.next_graze_zero_sec = cfg.graze_first_zero_hours * 3600.0
                p.hp = max(cfg.plant_min_hp, p.hp - cfg.graze_plant_damage)
                p.graze_cd_until = t + cfg.graze_global_cd_hours * 3600.0
                events.grazed_fish_ids.append(f.fish_id)
                while p.stage > 1 and p.hp <= cfg.plant_hp_caps[p.stage - 2]:
                    p.stage -= 1
                    p.full_sec = 0.0
                    p.food = min(p.food, cfg.plant_food_caps[p.stage - 1])
                    events.plant_stage_changed = True
                break


def advance_online(
    world: TankWorldState,
    dt_sec: float,
    fish_is_resting: Mapping[int, bool],
    mother_x_map: Optional[Mapping[int, float]] = None,
    cfg: CareConfig = CARE_CONFIG,
) -> StepEvents:
    """在线推进：使用真实 monotonic 时间差与每条鱼的实际游动/悬停状态。"""
    events = StepEvents()
    if dt_sec <= 0.0:
        return events
    rates = {
        f.fish_id: (cfg.rest_digest_multiplier if fish_is_resting.get(f.fish_id, False) else 1.0)
        for f in world.fish
    }
    # 在线按最大 5 秒切分，防止单帧挂起过久导致事件错序
    rem = dt_sec
    while rem > EPS:
        step = min(5.0, rem)
        _step_core(world, step, rates, events, cfg, mother_x_map=mother_x_map)
        rem -= step
    return events


def _is_absorbing_starvation_state(world: TankWorldState, cfg: CareConfig) -> bool:
    """识别吸收态：无在途粮、无卵、仅剩 1 阶 0 格初始鱼且水草 1 血 0 粮。"""
    if world.pending_flakes or world.eggs:
        return False
    if len(world.fish) != 1:
        return False
    f = world.fish[0]
    if not (f.is_initial and f.stage == 1 and f.energy <= EPS):
        return False
    p = world.plant
    return p.stage == 1 and p.hp <= cfg.plant_min_hp and p.food == 0


def advance_offline(
    world: TankWorldState,
    elapsed_sec: float,
    cfg: CareConfig = CARE_CONFIG,
    force_worst_case: bool = False,
) -> StepEvents:
    """
    离线现实时间推进（无天数上限）：
    1. 先按时间先后结算在途未落地的饲料，确保“刚投喂就关机”准确入账；
    2. 按 60 秒固定步进推进状态机（遇到吸收态一步跳至终点，断电 1 年 <1ms 算完）；
    3. 离线按各档平均悬停占比计算等效消化；`force_worst_case=True` 供测试 0% 悬停 + 必中啃草极限。
    """
    events = StepEvents()
    if elapsed_sec <= 0.0:
        return events

    target_time = world.sim_time + elapsed_sec
    rates_override = (lambda w: {f.fish_id: 1.0 for f in w.fish}) if force_worst_case else None

    # 阶段 A：若存在未结算在途饲料，先逐粒按时间顺序推进并结算
    while world.pending_flakes and world.sim_time < target_time - EPS:
        world.pending_flakes.sort(key=lambda pf: (pf.settle_at, pf.flake_id))
        nxt = world.pending_flakes[0]
        if nxt.settle_at > target_time + EPS:
            break
        dt_to_flake = max(0.0, nxt.settle_at - world.sim_time)
        if dt_to_flake > EPS:
            _step_core(
                world,
                dt_to_flake,
                None if rates_override is None else rates_override(world),
                events,
                cfg,
                force_graze_hit=force_worst_case,
            )
        # 结算该颗粒
        world.pending_flakes.pop(0)
        if nxt.owner_fish_id is not None:
            fish = next((f for f in world.fish if f.fish_id == nxt.owner_fish_id), None)
            if fish is not None:
                _apply_flake_to_fish(fish, nxt.stage_snapshot, cfg)
            else:
                _apply_flake_to_plant(world.plant, cfg)
        else:
            _apply_flake_to_plant(world.plant, cfg)

    # 阶段 B：常规离线推进（60s 步长，吸收态快进）
    while world.sim_time < target_time - EPS:
        if _is_absorbing_starvation_state(world, cfg):
            world.sim_time = target_time
            break
        step = min(60.0, target_time - world.sim_time)
        _step_core(
            world,
            step,
            None if rates_override is None else rates_override(world),
            events,
            cfg,
            force_graze_hit=force_worst_case,
        )

    # 确保所有离线存在的卵标记为已落底静止
    for egg in world.eggs:
        egg.settled = True
        egg.y = 438.0

    return events
