#!/usr/bin/env bash
# ASCII Tank 存档与更新回执同步脚本（推送至独立数据分支 tank-state）
# 用法：
#   ascii-tank-state-sync.sh
#       常规每日运行：上传 latest/state.json、latest/summary.json、history/YYYY-MM-DD.json
#   ascii-tank-state-sync.sh --report-update <status> <deployed_rev> <target_rev> <message>
#       由 updater 调用：写入 latest/update_status.json 并同步最新 summary.json，作为升级签收回执
set -euo pipefail

CONF_FILE="$HOME/.config/ascii-tank/updater.conf"
STATE_FILE="$HOME/.local/share/ascii-tank/state.json"
APP_DIR="$HOME/ascii-tank"
STATE_REPO="$HOME/.local/share/ascii-tank/state-repo"
LOG_FILE="$HOME/.local/share/ascii-tank/state-sync.log"
LOCK_FILE="$HOME/.local/share/ascii-tank/state-repo.lock"

mkdir -p "$(dirname "$LOG_FILE")"

log() {
    printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG_FILE"
}

MODE="state"
UPD_STATUS=""
UPD_DEPLOYED=""
UPD_TARGET=""
UPD_MESSAGE=""

if [[ ${1-} == "--report-update" ]]; then
    MODE="update_report"
    UPD_STATUS="${2:-unknown}"
    UPD_DEPLOYED="${3:-unknown}"
    UPD_TARGET="${4:-unknown}"
    UPD_MESSAGE="${5:-}"
fi

if [[ ! -f "$CONF_FILE" ]]; then
    log "未找到 $CONF_FILE，跳过同步。"
    exit 0
fi

# shellcheck disable=SC1090
source "$CONF_FILE"

PUSH_URL="${PUSH_URL:-}"
STATE_BRANCH="${STATE_BRANCH:-tank-state}"

if [[ -z "$PUSH_URL" ]]; then
    log "PUSH_URL 为空，跳过同步。"
    exit 0
fi

if [[ "$MODE" == "state" && ! -f "$STATE_FILE" ]]; then
    log "尚未生成鱼缸存档 $STATE_FILE，跳过本次上传。"
    exit 0
fi

# 文件锁，避免每日定时同步与开机更新回执并发操作同一个缓存仓库
exec 9>"$LOCK_FILE"
flock -w 60 9 || {
    log "获取同步锁超时，跳过本次同步。"
    exit 0
}

SSH_KEY="$HOME/.ssh/id_ed25519_ascii_tank"
if [[ -f "$SSH_KEY" ]]; then
    export GIT_SSH_COMMAND="ssh -i $SSH_KEY -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15"
fi

# 1. 等待网络就绪（最多 60 秒；若直连不通且本机开了 Clash Verge 7897 代理则借用代理隧道）
net_ok=0
for _ in 1 2 3 4 5 6; do
    if git ls-remote "$PUSH_URL" >/dev/null 2>&1; then
        net_ok=1
        break
    fi
    if [[ -f "$SSH_KEY" ]] && command -v nc >/dev/null 2>&1 && (exec 3<>/dev/tcp/127.0.0.1/7897) 2>/dev/null; then
        exec 3>&-
        export GIT_SSH_COMMAND="ssh -i $SSH_KEY -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15 -o ProxyCommand='nc -X connect -x 127.0.0.1:7897 %h %p'"
        if git ls-remote "$PUSH_URL" >/dev/null 2>&1; then
            net_ok=1
            break
        fi
    fi
    sleep 10
done

if [[ $net_ok -ne 1 ]]; then
    log "当前离线或无法连接 $PUSH_URL，静默跳过。"
    exit 0
fi

# 2. 初始化独立数据缓存仓库并切换到孤儿分支 tank-state
if [[ ! -d "$STATE_REPO/.git" ]]; then
    rm -rf "$STATE_REPO"
    mkdir -p "$STATE_REPO"
    git -C "$STATE_REPO" init -q
    git -C "$STATE_REPO" remote add origin "$PUSH_URL"
    git -C "$STATE_REPO" config user.name "ASCII Tank Pi"
    git -C "$STATE_REPO" config user.email "ascii-tank-pi@users.noreply.github.com"
else
    git -C "$STATE_REPO" remote set-url origin "$PUSH_URL"
fi

if git -C "$STATE_REPO" fetch --depth 1 origin "$STATE_BRANCH" >/dev/null 2>&1; then
    git -C "$STATE_REPO" checkout -q -B "$STATE_BRANCH" FETCH_HEAD
else
    git -C "$STATE_REPO" checkout -q --orphan "$STATE_BRANCH"
    git -C "$STATE_REPO" rm -rfq . >/dev/null 2>&1 || true
fi

DEPLOYED_REV="$(cat "$APP_DIR/.deployed_rev" 2>/dev/null || true)"

# 3. 导出存档摘要（只要 state.json 存在就更新）与更新签收回执
/usr/bin/python3 - "$STATE_FILE" "$STATE_REPO" "$DEPLOYED_REV" "$MODE" "$UPD_STATUS" "$UPD_DEPLOYED" "$UPD_TARGET" "$UPD_MESSAGE" <<'PYEOF'
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

state_path = Path(sys.argv[1])
repo_dir = Path(sys.argv[2])
deployed_rev = sys.argv[3].strip()
mode = sys.argv[4]
upd_status, upd_deployed, upd_target, upd_msg = sys.argv[5:9]

now_utc = datetime.now(timezone.utc)
now_local = datetime.now().astimezone()
day_str = now_local.strftime("%Y-%m-%d")

latest_dir = repo_dir / "latest"
history_dir = repo_dir / "history"
latest_dir.mkdir(parents=True, exist_ok=True)
history_dir.mkdir(parents=True, exist_ok=True)

if state_path.exists():
    raw = json.loads(state_path.read_text(encoding="utf-8"))
    growth_hrs = (2.5, 4.0, 5.5, 7.0, None)
    plant_hp_caps = (4, 8, 12, 16)
    plant_food_caps = (6, 20, 32, 44)
    egg_req_sec = 20.0 * 3600.0
    egg_hatch_sec = 24.0 * 3600.0
    plant_grow_sec = 2.5 * 3600.0

    sim_time = float(raw.get("sim_time", 0.0))
    fish_list = []
    for f in raw.get("fish", []):
        stage = int(f.get("stage", 5))
        energy = float(f.get("energy", 0.0))
        bars = 0 if energy <= 1e-9 else min(10, int(math.ceil(energy - 1e-9)))
        g_hr = growth_hrs[min(4, max(0, stage - 1))]
        grow_prog = 0.0 if g_hr is None else min(1.0, float(f.get("grow_sec", 0.0)) / (g_hr * 3600.0))
        egg_prog = 0.0 if stage < 5 else min(1.0, float(f.get("egg_sec", 0.0)) / egg_req_sec)
        fish_list.append({
            "fish_id": int(f.get("fish_id", 1)),
            "is_initial": bool(f.get("is_initial", False)),
            "stage": stage,
            "discrete_bars": bars,
            "energy": round(energy, 3),
            "grow_progress": round(grow_prog, 4),
            "egg_progress": round(egg_prog, 4),
            "low_hours": round(float(f.get("low_sec", 0.0)) / 3600.0, 2),
            "zero_hours": round(float(f.get("zero_sec", 0.0)) / 3600.0, 2),
        })

    eggs_list = []
    for e in raw.get("eggs", []):
        laid = float(e.get("laid_at", sim_time))
        hatch = float(e.get("hatch_at", laid + egg_hatch_sec))
        dur = max(1.0, hatch - laid)
        prog = max(0.0, min(1.0, (sim_time - laid) / dur))
        eggs_list.append({
            "egg_id": int(e.get("egg_id", 1)),
            "hatch_progress": round(prog, 4),
            "hours_left": round(max(0.0, hatch - sim_time) / 3600.0, 2),
            "x": round(float(e.get("x", 225.0)), 1),
        })

    pl = raw.get("plant", {})
    p_stage = max(1, min(4, int(pl.get("stage", 2))))
    plant_summary = {
        "stage": p_stage,
        "hp": int(pl.get("hp", plant_hp_caps[p_stage - 1])),
        "hp_max": plant_hp_caps[p_stage - 1],
        "food": int(pl.get("food", 0)),
        "food_cap": plant_food_caps[p_stage - 1],
        "grow_progress": 1.0 if p_stage == 4 else round(min(1.0, float(pl.get("full_sec", 0.0)) / plant_grow_sec), 4),
    }

    summary = {
        "schema_version": int(raw.get("schema_version", 2)),
        "deployed_rev": deployed_rev[:7] if deployed_rev else "unknown",
        "deployed_rev_full": deployed_rev or "unknown",
        "date": day_str,
        "exported_at_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "exported_at_local": now_local.isoformat(timespec="seconds"),
        "last_trusted_utc": raw.get("last_trusted_utc"),
        "sim_days": round(sim_time / 86400.0, 3),
        "fish_count": len(fish_list),
        "egg_count": len(eggs_list),
        "fish": fish_list,
        "eggs": eggs_list,
        "plant": plant_summary,
    }

    (latest_dir / "state.json").write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (latest_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (history_dir / f"{day_str}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

if mode == "update_report":
    report = {
        "status": upd_status,
        "deployed_rev": upd_deployed[:7] if upd_deployed else "unknown",
        "deployed_rev_full": upd_deployed or "unknown",
        "target_rev": upd_target[:7] if upd_target else "unknown",
        "target_rev_full": upd_target or "unknown",
        "updated_at_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "updated_at_local": now_local.isoformat(timespec="seconds"),
        "message": upd_msg,
    }
    (latest_dir / "update_status.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PYEOF

# 4. 提交并推送至 tank-state 分支
git -C "$STATE_REPO" add latest/ history/
if git -C "$STATE_REPO" diff --cached --quiet; then
    log "数据无变化，无需推送。"
    exit 0
fi

STAMP="$(date '+%Y-%m-%d %H:%M')"
if [[ "$MODE" == "update_report" ]]; then
    SHORT_TGT="${UPD_TARGET:0:7}"
    TAG="OK"
    [[ "$UPD_STATUS" != "updated" ]] && TAG="$(printf '%s' "$UPD_STATUS" | tr '[:lower:]' '[:upper:]')"
    MSG="chore(update): ${UPD_STATUS} ${SHORT_TGT} [${TAG}] ($STAMP)"
else
    MSG="chore(state): sync tank snapshot ($STAMP)"
fi

git -C "$STATE_REPO" commit -q -m "$MSG"
if git -C "$STATE_REPO" push -q origin "$STATE_BRANCH"; then
    log "已推送至 $STATE_BRANCH 分支：$MSG"
else
    log "推送 $STATE_BRANCH 失败，下次联网重试。"
    exit 1
fi
