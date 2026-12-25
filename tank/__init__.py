"""ASCII Tank 隐性养成核心包（无 Pygame 依赖，在线渲染与离线推进同源）。"""

from .config import CARE_CONFIG, CareConfig
from .engine import (
    FeedPlan,
    advance_offline,
    advance_online,
    apply_feed,
    create_initial_world,
    settle_flake_bottom,
    settle_flake_eaten,
)
from .model import EggState, FishState, PendingFlake, PlantState, TankWorldState

__all__ = [
    "CARE_CONFIG",
    "CareConfig",
    "EggState",
    "FeedPlan",
    "FishState",
    "PendingFlake",
    "PlantState",
    "TankWorldState",
    "advance_offline",
    "advance_online",
    "apply_feed",
    "create_initial_world",
    "settle_flake_bottom",
    "settle_flake_eaten",
]
