"""ASCII Tank v2 隐性养成核心引擎与存档/时钟全面自动化测试套件。"""

from __future__ import annotations

import json
import os
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tank.config import CARE_CONFIG, FISH_VISUALS
from tank.engine import (
    advance_offline,
    advance_online,
    apply_feed,
    create_initial_world,
    egg_will_hatch,
    settle_flake_bottom,
    settle_flake_eaten,
)
from tank.model import EggState, FishState, TankWorldState
from tank.storage import ClockManager, load_world, save_world_atomic


def _feed_meal_offline(world: TankWorldState, presses: int, interval_sec: float) -> None:
    for i in range(presses):
        apply_feed(world, CARE_CONFIG)
        if i < presses - 1 and interval_sec > 0:
            advance_offline(world, interval_sec, CARE_CONFIG)


class TestHardGuaranteesAndMechanics(unittest.TestCase):
    def test_hard_guarantee_fast2_worst_case_5fish_26_5h(self) -> None:
        """硬保证：5 条鱼满缸空腹起手，每 26.5h 快按 2 下，0% 悬停 + 必中啃草 30 天，初始鱼永不掉 5 阶、草永不掉 2 阶。"""
        world = create_initial_world(now_utc=1_700_000_000.0, world_seed=101)
        world.fish[0].energy = 0.0
        for fid in range(2, 6):
            world.fish.append(FishState(fish_id=fid, is_initial=False, stage=5, energy=0.0))
        world.next_fish_id = 6

        for _ in range(30):
            _feed_meal_offline(world, presses=2, interval_sec=1.0)
            advance_offline(world, 26.5 * 3600.0, CARE_CONFIG, force_worst_case=True)
            init_f = next(f for f in world.fish if f.is_initial)
            self.assertEqual(init_f.stage, 5, "初始鱼在 26.5h 0% 悬停硬保证下意外掉阶")
            self.assertGreaterEqual(world.plant.stage, 2, "水草在 5 鱼快按 2 下硬保证中意外退阶")
            self.assertGreaterEqual(world.plant.hp, 5, "2 阶水草血量逼近退阶线")

    def test_single_press_does_not_preserve_stage5(self) -> None:
        """防白嫖校验：每天只按 1 下不能永久维持 5 阶大鱼。"""
        world = create_initial_world(world_seed=202)
        shrank = False
        for _ in range(14):
            _feed_meal_offline(world, presses=1, interval_sec=1.0)
            advance_offline(world, 24.0 * 3600.0, CARE_CONFIG)
            if world.fish[0].stage < 5:
                shrank = True
                break
        self.assertTrue(shrank, "每天只按 1 下应导致 5 阶大鱼逐步缩小")

    def test_two_big_fish_slow3_and_slow4_with_2h_jitter(self) -> None:
        """2 大鱼慢喂 3 下 & 4 下：在每天 ±2h 作息波动下（最长 28h 间隔）60 天稳保两条 5 阶且不误产卵。"""
        for presses in (3, 4):
            rng = random.Random(300 + presses)
            for trial in range(15):
                world = create_initial_world(world_seed=1000 + trial)
                world.fish.append(FishState(fish_id=2, is_initial=False, stage=5, energy=7.0))
                world.next_fish_id = 3
                prev_h = 0.0
                for day in range(60):
                    t_h = day * 24.0 + rng.uniform(-2.0, 2.0)
                    if day > 0:
                        advance_offline(world, (t_h - prev_h) * 3600.0, CARE_CONFIG)
                    _feed_meal_offline(world, presses=presses, interval_sec=15.0)
                    prev_h = t_h
                self.assertEqual(len(world.fish), 2, f"慢喂 {presses} 下不应误产卵导致鱼数增加")
                self.assertEqual([f.stage for f in world.fish], [5, 5], f"慢喂 {presses} 下 2 大鱼应稳保 5 阶")
                self.assertEqual(len(world.eggs), 0)

    def test_two_big_fish_slow5_and_slow6_spawns_third_fish(self) -> None:
        """2 大鱼慢喂 5 下 & 6 下：约 8~10 天生出并稳定供养第 3 条小鱼。"""
        for presses in (5, 6):
            world = create_initial_world(world_seed=500 + presses)
            world.fish.append(FishState(fish_id=2, is_initial=False, stage=5, energy=7.0))
            world.next_fish_id = 3
            reached_3 = False
            for _ in range(45):
                _feed_meal_offline(world, presses=presses, interval_sec=15.0)
                advance_offline(world, 24.0 * 3600.0, CARE_CONFIG)
                if len(world.fish) >= 3:
                    reached_3 = True
            self.assertTrue(reached_3, f"2 大鱼慢喂 {presses} 下应成功孵出第 3 条鱼")

    def test_big_and_small_fast3_fast4_stable_and_plant_stage4(self) -> None:
        """1 大 1 小快喂 3~4 下：稳保 1 大(5阶)+1 小(2阶) 零抽搐、不产卵，水草长满 4 阶。"""
        for presses in (3, 4):
            world = create_initial_world(world_seed=600 + presses)
            world.fish.append(FishState(fish_id=2, is_initial=False, stage=1, energy=5.0))
            world.next_fish_id = 3
            for _ in range(35):
                _feed_meal_offline(world, presses=presses, interval_sec=1.0)
                advance_offline(world, 24.0 * 3600.0, CARE_CONFIG)
            self.assertEqual(len(world.fish), 2)
            self.assertEqual(world.fish[0].stage, 5)
            self.assertEqual(world.fish[1].stage, 2)
            self.assertEqual(len(world.eggs), 0)
            self.assertEqual(world.plant.stage, 4)

    def test_cold_start_one_fish_slow3_converges_to_two_stage5(self) -> None:
        """冷启动校验：开局 1 条 5 阶鱼每天慢喂 3 下，自动生出第 2 条并养大成 5 阶，然后负反馈停止爆缸。"""
        world = create_initial_world(world_seed=777)
        for _ in range(45):
            _feed_meal_offline(world, presses=3, interval_sec=15.0)
            advance_offline(world, 24.0 * 3600.0, CARE_CONFIG)
        self.assertEqual(len(world.fish), 2)
        self.assertEqual([f.stage for f in world.fish], [5, 5])

    def test_stage1_to_stage2_no_same_night_shrink_bug(self) -> None:
        """回归测试：修复 v1 1->2 阶升级当晚饿退阶 Bug。"""
        world = create_initial_world(world_seed=808)
        world.fish[0].stage = 1
        world.fish[0].energy = 0.0
        for _ in range(4):
            apply_feed(world, CARE_CONFIG)
            advance_offline(world, 24.0 * 3600.0, CARE_CONFIG)
        self.assertGreaterEqual(world.fish[0].stage, 2)

    def test_shrink_to_stage1_resets_vanish_timer(self) -> None:
        """红队修复回归：新生鱼从 5 阶一路饿降到 1 阶当帧绝不能瞬亡，必须在 1 阶再撑满 48h/72h 才消失。"""
        world = create_initial_world(world_seed=909)
        extra = FishState(fish_id=2, is_initial=False, stage=2, energy=0.0)
        extra.low_sec = 15.9 * 3600.0
        extra.zero_sec = 60.0 * 3600.0  # 高阶累计的空腹不得直接杀掉刚降入 1 阶的鱼
        world.fish.append(extra)
        world.next_fish_id = 3

        advance_offline(world, 1.0 * 3600.0, CARE_CONFIG)
        f2 = next((f for f in world.fish if f.fish_id == 2), None)
        self.assertIsNotNone(f2, "刚降入 1 阶当刻不应瞬亡")
        assert f2 is not None
        self.assertEqual(f2.stage, 1)
        self.assertLess(f2.zero_sec, 3600.0)

        # 继续停喂 10 天：新生鱼自然消失，初始鱼停在 1 阶永不消失，草留 1 血根部
        advance_offline(world, 10 * 86400.0, CARE_CONFIG)
        self.assertEqual(len(world.fish), 1)
        self.assertTrue(world.fish[0].is_initial)
        self.assertEqual(world.fish[0].stage, 1)
        self.assertGreaterEqual(world.plant.hp, 1)

    def test_absorbing_state_one_year_offline_fast(self) -> None:
        """断电 1 年离线吸收态应瞬间算完且状态合法。"""
        world = create_initial_world(world_seed=999)
        advance_offline(world, 365 * 86400.0, CARE_CONFIG)
        self.assertEqual(len(world.fish), 1)
        self.assertTrue(world.fish[0].is_initial)
        self.assertEqual(world.fish[0].stage, 1)
        self.assertEqual(world.plant.stage, 1)
        self.assertEqual(world.plant.hp, 1)

    def test_egg_hatch_deterministic_no_reroll(self) -> None:
        """每枚卵结果由确定性种子决定，反复读档重启绝不重抽。"""
        results = [egg_will_hatch(20261224, eid, CARE_CONFIG) for eid in range(1, 200)]
        results_again = [egg_will_hatch(20261224, eid, CARE_CONFIG) for eid in range(1, 200)]
        self.assertEqual(results, results_again)
        ratio = sum(results) / len(results)
        self.assertGreater(ratio, 0.55)
        self.assertLess(ratio, 0.85)

    def test_plant_emergency_heal_at_hp5(self) -> None:
        """红队修复回归：2 阶草残血 HP=5 空槽迎来投喂时，首粒即应急回血至 6 防瞬啃退阶。"""
        world = create_initial_world(world_seed=111)
        world.plant.stage = 2
        world.plant.hp = 5
        world.plant.food = 0
        plan = apply_feed(world, CARE_CONFIG)
        plant_flake = next(pf for pf in plan.flakes if pf.owner_fish_id is None)
        settle_flake_bottom(world, plant_flake.flake_id, CARE_CONFIG)
        self.assertEqual(world.plant.hp, 6)

    def test_single_flake_settle_once_and_shutdown_in_flight(self) -> None:
        """刚投喂立刻关机：在途颗粒离线按归属精确结算一次，绝不重复或丢失。"""
        world = create_initial_world(world_seed=222)
        world.fish[0].energy = 0.0
        plan = apply_feed(world, CARE_CONFIG)
        self.assertEqual(len(plan.flakes), CARE_CONFIG.flakes_per_press)
        # 在线先吃掉 1 粒，再模拟立刻关机 20 秒
        first_fish_flake = next(pf for pf in plan.flakes if pf.owner_fish_id == 1)
        self.assertTrue(settle_flake_eaten(world, first_fish_flake.flake_id, CARE_CONFIG))
        # 重复结算同一粒必须返回 False
        self.assertFalse(settle_flake_eaten(world, first_fish_flake.flake_id, CARE_CONFIG))

        advance_offline(world, 20.0, CARE_CONFIG)
        self.assertEqual(len(world.pending_flakes), 0)
        # 1 把 27 粒可追，5 阶每格 6 粒 -> 4.5 格（扣极少量 20s 消化）
        self.assertAlmostEqual(world.fish[0].energy, 27.0 / 6.0, delta=0.05)
        self.assertEqual(world.plant.food, 3)

    def test_online_rest_digests_10x_slower_than_swim(self) -> None:
        """在线消化：停滞悬停消化速率为游动的 10%。"""
        w_swim = create_initial_world(world_seed=1)
        w_rest = create_initial_world(world_seed=1)
        advance_online(w_swim, 1800.0, {1: False}, cfg=CARE_CONFIG)
        advance_online(w_rest, 1800.0, {1: True}, cfg=CARE_CONFIG)
        loss_swim = 7.0 - w_swim.fish[0].energy
        loss_rest = 7.0 - w_rest.fish[0].energy
        self.assertAlmostEqual(loss_rest / loss_swim, CARE_CONFIG.rest_digest_multiplier, places=4)

    def test_visual_spec_consistency(self) -> None:
        """核查 1~5 阶 ASCII 字符模板与字号数组长度严格匹配。"""
        for st in range(1, 6):
            v = FISH_VISUALS[st]
            n = len(v.body_right)
            self.assertEqual(len(v.body_left), n)
            self.assertEqual(len(v.mouth_open_right), n)
            self.assertEqual(len(v.mouth_open_left), n)
            self.assertEqual(len(v.turn_right), n)
            self.assertEqual(len(v.turn_left), n)
            self.assertEqual(len(v.font_sizes), n)


class TestStorageAndNoRtcClock(unittest.TestCase):
    def test_atomic_save_and_corrupt_fallback_to_bak(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "state.json"
            w = create_initial_world(now_utc=1_760_000_000.0, world_seed=42)
            w.fish[0].energy = 9.25
            self.assertTrue(save_world_atomic(w, p))
            # 再存一次生成 .bak
            w.fish[0].energy = 8.5
            self.assertTrue(save_world_atomic(w, p))
            # 模拟拔电导致主档截断损坏
            p.write_text("{corrupt json", encoding="utf-8")
            loaded_w, ok = load_world(p, CARE_CONFIG)
            self.assertTrue(ok)
            self.assertAlmostEqual(loaded_w.fish[0].energy, 9.25, places=3)

    def test_delayed_ntp_sync_and_time_rollback_protection(self) -> None:
        """无 RTC 延迟校时：先缓冲开机投喂，校时后准确还原断电期 + 开机投喂；时间倒退夹紧为 0。"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "state.json"
            t0 = 1_760_000_000.0
            w = create_initial_world(now_utc=t0, world_seed=55)
            save_world_atomic(w, p)

            # 模拟开机时未校时 -> 10 秒后校时发现断电了 12 小时
            with mock.patch.dict(os.environ, {"ASCII_TANK_TRUST_CLOCK": "0"}):
                w_boot, loaded = load_world(p, CARE_CONFIG)
                cm = ClockManager(state_path=p, cfg=CARE_CONFIG)
                gap0 = cm.initialize(w_boot, loaded)
                self.assertEqual(gap0, 0.0)
                self.assertFalse(cm.offline_applied)
                cm.record_feed_if_unsynced()

            with mock.patch.dict(os.environ, {"ASCII_TANK_TRUST_CLOCK": "1"}), \
                 mock.patch("tank.storage.time.time", return_value=t0 + 12 * 3600.0 + 10.0), \
                 mock.patch("tank.storage.time.monotonic", return_value=cm.boot_mono + 10.0):
                res = cm.poll_sync(w_boot)
                self.assertIsNotNone(res)
                assert res is not None
                replayed, gap = res
                self.assertAlmostEqual(gap, 12 * 3600.0, delta=2.0)
                # 断电 12h 消化掉约 5.5 格（剩 ~1.5 格），随后补算开机投喂 27 粒 (+4.5 格) -> 约 6.0 格
                self.assertGreater(replayed.fish[0].energy, 5.0)

            # 时间回拨测试：墙钟倒退 1 天绝不判死鱼
            w_back = create_initial_world(now_utc=t0, world_seed=56)
            save_world_atomic(w_back, p)
            with mock.patch.dict(os.environ, {"ASCII_TANK_TRUST_CLOCK": "1"}), \
                 mock.patch("tank.storage.time.time", return_value=t0 - 86400.0):
                w2, ok2 = load_world(p, CARE_CONFIG)
                cm2 = ClockManager(state_path=p, cfg=CARE_CONFIG)
                gap_back = cm2.initialize(w2, ok2)
                self.assertEqual(gap_back, 0.0)
                self.assertEqual(w2.fish[0].stage, 5)


if __name__ == "__main__":
    unittest.main()
