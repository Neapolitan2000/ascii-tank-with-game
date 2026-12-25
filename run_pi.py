"""Launch the tank from Ubuntu on the Pi without touching production save data."""

import os
import shlex
import subprocess
import sys
from pathlib import Path

DEFAULT_TARGET = "pyx@neapolitan.local"


def main() -> None:
    target = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else DEFAULT_TARGET
    extra_args = sys.argv[2:] if target != DEFAULT_TARGET else sys.argv[1:]
    if "--state" not in extra_args:
        extra_args = ["--state", "/tmp/ascii-tank-dev.json", *extra_args]

    root = Path(__file__).resolve().parent
    # 通过 tar 管道同步 fish.py 与 tank/ 包到 Pi 的临时开发目录（绝不覆盖正式版与正式存档）
    tar_cmd = ["tar", "-C", str(root), "-cf", "-", "fish.py", "tank"]
    sync_cmd = ["ssh", target, "mkdir -p ~/.cache/ascii-tank-dev && tar -xf - -C ~/.cache/ascii-tank-dev"]
    p1 = subprocess.Popen(tar_cmd, stdout=subprocess.PIPE)
    p2 = subprocess.Popen(sync_cmd, stdin=p1.stdout)
    assert p1.stdout is not None
    p1.stdout.close()
    rc2 = p2.wait()
    rc1 = p1.wait()
    if rc1 != 0 or rc2 != 0:
        raise SystemExit(f"同步开发代码到 {target} 失败（tar={rc1}, ssh={rc2}）")

    arg_str = " ".join(shlex.quote(a) for a in extra_args)
    remote_cmd = f"cd ~/.cache/ascii-tank-dev && exec python3 fish.py {arg_str}"
    os.execlp("ssh", "ssh", "-t", target, remote_cmd)


if __name__ == "__main__":
    main()
