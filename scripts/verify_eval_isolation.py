# -*- coding: utf-8 -*-
"""校验评测不污染生产状态。

对比一次评测运行前后的持久化状态：Redis（计划缓存 / 会话）、经验库、习得技能目录。
用法（项目根目录）：
    python scripts/verify_eval_isolation.py --pipeline no_heuristics --only simple_001 simple_002
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

WATCHED_PATHS = [
    ROOT / "logs" / "experience.jsonl",
    ROOT / "config" / "experience_rules.md",
    ROOT / "skills" / "learned",
]


def _digest_path(path: Path) -> str:
    if path.is_file():
        return hashlib.sha256(path.read_bytes()).hexdigest()
    if path.is_dir():
        parts = []
        for child in sorted(path.rglob("*")):
            if child.is_file():
                parts.append(f"{child.relative_to(path)}:{hashlib.sha256(child.read_bytes()).hexdigest()}")
        return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()
    return "absent"


def _redis_snapshot() -> dict[str, str]:
    try:
        from config.redis_config import create_redis_client
    except ImportError:
        return {"__status__": "no_redis_module"}
    try:
        client = create_redis_client()
    except Exception as exc:  # noqa: BLE001
        return {"__status__": f"unavailable: {exc}"}
    if client is None:
        return {"__status__": "disabled"}
    try:
        snapshot = {}
        for key in client.scan_iter("*"):
            name = key if isinstance(key, str) else key.decode("utf-8", "replace")
            snapshot[name] = hashlib.sha256(str(client.dump(name)).encode("utf-8")).hexdigest()
        return snapshot
    except Exception as exc:  # noqa: BLE001
        return {"__status__": f"scan_failed: {exc}"}


def snapshot() -> dict[str, object]:
    return {
        "files": {str(p.relative_to(ROOT)): _digest_path(p) for p in WATCHED_PATHS},
        "redis": _redis_snapshot(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="校验评测运行不污染生产状态")
    parser.add_argument("--pipeline", default="no_heuristics")
    parser.add_argument("--only", nargs="*", default=["simple_001", "reject_001"])
    args = parser.parse_args()

    before = snapshot()
    command = [
        sys.executable, "-m", "benchmark.run_eval",
        "--pipeline", args.pipeline, "--l4", "composed",
        "--only", *args.only,
        "--out", str(ROOT / "benchmark" / "reports" / "_isolation_check"),
    ]
    print("运行：" + " ".join(command))
    result = subprocess.run(command, cwd=ROOT)
    if result.returncode != 0:
        print("评测运行失败，隔离校验中止", file=sys.stderr)
        return result.returncode

    after = snapshot()
    changed = [key for key, value in after["files"].items() if before["files"].get(key) != value]
    redis_changed = sorted(
        set(before["redis"]) ^ set(after["redis"])
        | {k for k in set(before["redis"]) & set(after["redis"]) if before["redis"][k] != after["redis"][k]}
    )

    print("\n文件快照：" + json.dumps(after["files"], ensure_ascii=False, indent=2))
    print(f"Redis 键数：before={len(before['redis'])} after={len(after['redis'])}")

    if changed or redis_changed:
        print(f"!! 生产状态发生变化：files={changed} redis={redis_changed}", file=sys.stderr)
        return 1
    print("\n生产语义缓存 / 计划缓存 / 经验库 / 习得技能均未变化。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
