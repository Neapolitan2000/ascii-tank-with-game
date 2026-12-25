"""ASCII Tank 四层防丢档持久化与 Pi 4B 无 RTC 可信时钟管理。"""

from __future__ import annotations

import ctypes
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .config import CARE_CONFIG, CareConfig
from .engine import advance_offline, apply_feed, create_initial_world
from .model import TankWorldState

DEFAULT_STATE_PATH = Path.home() / ".local" / "share" / "ascii-tank" / "state.json"
STA_UNSYNC = 0x0040


class _Timex(ctypes.Structure):
    _fields_ = [
        ("modes", ctypes.c_uint),
        ("offset", ctypes.c_long),
        ("freq", ctypes.c_long),
        ("maxerror", ctypes.c_long),
        ("esterror", ctypes.c_long),
        ("status", ctypes.c_int),
        ("constant", ctypes.c_long),
        ("precision", ctypes.c_long),
        ("tolerance", ctypes.c_long),
        ("time_sec", ctypes.c_long),
        ("time_usec", ctypes.c_long),
        ("tick", ctypes.c_long),
        ("ppsfreq", ctypes.c_long),
        ("jitter", ctypes.c_long),
        ("shift", ctypes.c_int),
        ("stabil", ctypes.c_long),
        ("jitcnt", ctypes.c_long),
        ("calcnt", ctypes.c_long),
        ("errcnt", ctypes.c_long),
        ("stbcnt", ctypes.c_long),
        ("tai", ctypes.c_int),
        ("_pad", ctypes.c_int * 11),
    ]


def is_clock_synchronized() -> bool:
    """
    判断 Linux 系统墙上时钟是否已经由 NTP/RTC 可信同步。
    绝不依赖 `time.time() > saved_ts`（树莓派无 RTC 时 fake-hwclock 会伪造递增时间）。
    """
    if os.environ.get("ASCII_TANK_TRUST_CLOCK") == "1":
        return True
    if os.environ.get("ASCII_TANK_TRUST_CLOCK") == "0":
        return False

    # 1. 检查 systemd-timesyncd 同步标志文件（其 mtime 必须晚于本次开机时间附近）
    sync_flag = Path("/run/systemd/timesync/synchronized")
    if sync_flag.exists():
        return True

    # 2. 兜底查询内核 adjtimex() 的 STA_UNSYNC 标志位
    try:
        libc = ctypes.CDLL("libc.so.6")
        tx = _Timex()
        rc = libc.adjtimex(ctypes.byref(tx))
        if rc >= 0:
            return (tx.status & STA_UNSYNC) == 0
    except Exception:
        pass
    return False


def save_world_atomic(world: TankWorldState, path: Path) -> bool:
    """原子落盘：先备份合法旧档到 .bak，再写 .tmp -> flush + fsync -> os.replace。"""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(world.to_dict(), ensure_ascii=False, indent=2)
        tmp_path = path.with_name(path.name + ".tmp")
        bak_path = path.with_name(path.name + ".bak")

        if path.exists():
            try:
                old_raw = path.read_bytes()
                if old_raw.strip():
                    bak_tmp = path.with_name(path.name + ".bak.tmp")
                    bak_tmp.write_bytes(old_raw)
                    os.replace(bak_tmp, bak_path)
            except OSError:
                pass

        with open(tmp_path, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
        return True
    except OSError:
        return False


def load_world(path: Path, cfg: CareConfig = CARE_CONFIG) -> tuple[TankWorldState, bool]:
    """加载存档：主档损坏自动回退 .bak，均不可用时创建新世界。返回 (world, loaded_from_disk)。"""
    bak_path = path.with_name(path.name + ".bak")
    for candidate in (path, bak_path):
        if not candidate.exists():
            continue
        try:
            raw = json.loads(candidate.read_text(encoding="utf-8"))
            world = TankWorldState.from_dict(raw, cfg)
            return world, True
        except Exception:
            continue
    now_utc = time.time() if is_clock_synchronized() else None
    return create_initial_world(now_utc=now_utc, cfg=cfg), False


@dataclass
class ClockManager:
    """
    管理树莓派无 RTC 场景下的现实时间推进：
    - 开机已校时：直接计算断电时长并离线补算；
    - 开机尚未校时：进入缓冲态，保留上次 last_trusted_utc，记录本次开机后的相对投喂与流逝；
      一旦主循环监测到校时完成，立即回填断电时长并把未校时期间的新投喂顺接结算；
    - 系统时间回拨：负差一律夹紧为 0，绝不误杀鱼或覆盖可信时间戳。
    """
    state_path: Path
    cfg: CareConfig = CARE_CONFIG
    boot_mono: float = field(default_factory=time.monotonic)
    synced: bool = False
    offline_applied: bool = False
    # 缓冲态期间记录：(事件发生时的 monotonic 相对 boot_mono 秒)
    buffered_feed_offsets: list[float] = field(default_factory=list)
    # 缓冲态快照：用于在延迟校时瞬间从“断电前原状态 -> 断电离线 -> 开机后投喂”精确重放
    pre_sync_snapshot: Optional[dict] = None

    def initialize(self, world: TankWorldState, loaded_from_disk: bool) -> float:
        """启动时调用，返回本次启动补算的离线秒数。"""
        self.boot_mono = time.monotonic()
        self.synced = is_clock_synchronized()
        if not loaded_from_disk:
            world.last_trusted_utc = time.time() if self.synced else None
            self.offline_applied = self.synced
            save_world_atomic(world, self.state_path)
            return 0.0

        if self.synced:
            return self._apply_sync_now(world, time.time())

        # 尚未校时：保存一份当前磁盘状态的干净快照，等校时后按准确时间轴重放
        self.pre_sync_snapshot = world.to_dict()
        self.offline_applied = False
        return 0.0

    def record_feed_if_unsynced(self) -> None:
        if not self.offline_applied:
            self.buffered_feed_offsets.append(max(0.0, time.monotonic() - self.boot_mono))

    def poll_sync(self, world: TankWorldState) -> Optional[tuple[TankWorldState, float]]:
        """
        主循环低频调用（例如每 2 秒）。
        若刚刚完成 NTP 校时，返回 (重放补算后的新 world, 断电秒数)；否则返回 None。
        """
        if self.offline_applied:
            return None
        if not is_clock_synchronized():
            return None

        now_utc = time.time()
        elapsed_since_boot = max(0.0, time.monotonic() - self.boot_mono)
        self.synced = True

        if self.pre_sync_snapshot is not None:
            replayed = TankWorldState.from_dict(self.pre_sync_snapshot, self.cfg)
            boot_utc = now_utc - elapsed_since_boot
            offline_gap = 0.0
            if replayed.last_trusted_utc is not None:
                raw_gap = boot_utc - replayed.last_trusted_utc - replayed.unsynced_elapsed_sec
                offline_gap = max(0.0, raw_gap)
            if offline_gap > 0.0:
                advance_offline(replayed, offline_gap, self.cfg)

            # 顺接开机后缓冲期内的相对时间与投喂
            cursor = 0.0
            for offset in sorted(self.buffered_feed_offsets):
                dt = max(0.0, min(offset, elapsed_since_boot) - cursor)
                if dt > 0.0:
                    advance_offline(replayed, dt, self.cfg)
                    cursor += dt
                apply_feed(replayed, self.cfg)
            tail = max(0.0, elapsed_since_boot - cursor)
            if tail > 0.0:
                advance_offline(replayed, tail, self.cfg)

            replayed.last_trusted_utc = max(now_utc, replayed.last_trusted_utc or 0.0)
            replayed.unsynced_elapsed_sec = 0.0
            self.offline_applied = True
            self.pre_sync_snapshot = None
            self.buffered_feed_offsets.clear()
            save_world_atomic(replayed, self.state_path)
            return replayed, offline_gap

        gap = self._apply_sync_now(world, now_utc)
        return world, gap

    def _apply_sync_now(self, world: TankWorldState, now_utc: float) -> float:
        gap = 0.0
        if world.last_trusted_utc is not None:
            raw_gap = now_utc - world.last_trusted_utc - world.unsynced_elapsed_sec
            # 时间回拨或小幅抖动一律夹紧为 0，绝不误杀鱼
            gap = max(0.0, raw_gap)
            if raw_gap < -300.0:
                # 墙上时钟出现大幅倒退（>5 分钟），视为不可信，不覆写 last_trusted_utc
                self.synced = False
                self.offline_applied = False
                return 0.0
        if gap > 0.0:
            advance_offline(world, gap, self.cfg)
        world.last_trusted_utc = max(now_utc, world.last_trusted_utc or 0.0)
        world.unsynced_elapsed_sec = 0.0
        self.offline_applied = True
        save_world_atomic(world, self.state_path)
        return gap

    def stamp_before_save(self, world: TankWorldState, online_dt_since_boot: float) -> None:
        if self.offline_applied and is_clock_synchronized():
            now_utc = time.time()
            if world.last_trusted_utc is None or now_utc >= world.last_trusted_utc:
                world.last_trusted_utc = now_utc
                world.unsynced_elapsed_sec = 0.0
        else:
            # 未校时期间不覆写 last_trusted_utc，仅记录本次纯离线在线运行时长
            world.unsynced_elapsed_sec = max(world.unsynced_elapsed_sec, online_dt_since_boot)
