# -*- coding: utf-8 -*-
"""OpenSpec ff 哨兵：监视 change 的 artifact 生成进度，全部完成后提示开新对话跑 /opsx:apply。

判定依据：`openspec status --change <name> --json` 的 isComplete 与 artifacts[].status。
完成后自动跑 `openspec validate` 把关，并写 APPLY_HANDOFF.md 交接文件 + 响铃。

用法：
  python watch_ff.py                                  # 默认监视 ontology-deep-bootstrap
  python watch_ff.py --change my-change --interval 20
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run_openspec(*args: str) -> tuple[int, str]:
    proc = subprocess.run(
        ["openspec", *args], capture_output=True, text=True, encoding="utf-8", shell=True
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def get_status(change: str) -> dict | None:
    code, out = run_openspec("status", "--change", change, "--json")
    if code != 0:
        print(f"[ff哨兵] !! openspec status 失败: {out.strip()[:200]}", file=sys.stderr)
        return None
    try:
        return json.loads(out[out.index("{"):])
    except (ValueError, json.JSONDecodeError) as e:
        print(f"[ff哨兵] !! status JSON 解析失败: {e}", file=sys.stderr)
        return None


def fmt_progress(status: dict) -> str:
    marks = {"done": "✔", "ready": "◔", "blocked": "✖"}
    return " ".join(
        f"{a['id']}{marks.get(a['status'], '?')}" for a in status.get("artifacts", [])
    )


def write_handoff(change: str, change_root: str, validate_ok: bool, validate_out: str) -> Path:
    handoff = HERE / "APPLY_HANDOFF.md"
    handoff.write_text(
        f"# /opsx:apply 交接（机器生成，{datetime.now():%Y-%m-%d %H:%M}）\n\n"
        f"change **{change}** 的全部 artifact 已生成完毕"
        f"（proposal / design / specs / tasks），validate {'通过 ✔' if validate_ok else '**未通过 ⚠，apply 前先修**'}。\n\n"
        f"## 新对话操作\n\n"
        f"1. 新开一个对话（不要复用 ff 那个——上下文已耗尽）。\n"
        f"2. 输入：\n\n"
        f"```\n/opsx:apply {change}\n```\n\n"
        f"3. 建议开场附一句：先读 `openspec/changes/{change}/tasks.md` 与 "
        f"`docs/ontology_deep/DISCUSSION.md` §2/§3（已裁决约束），按任务顺序实施。\n\n"
        f"artifact 目录：`{change_root}`\n"
        + ("" if validate_ok else f"\n## validate 输出\n\n```\n{validate_out.strip()[:2000]}\n```\n"),
        encoding="utf-8",
    )
    return handoff


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--change", default="ontology-deep-bootstrap")
    ap.add_argument("--interval", type=int, default=30, help="轮询间隔（秒）")
    args = ap.parse_args()

    print(f"[ff哨兵] 监视 change '{args.change}'，间隔 {args.interval}s。Ctrl+C 退出。")
    last = ""
    while True:
        status = get_status(args.change)
        if status is not None:
            progress = fmt_progress(status)
            if progress != last:
                print(f"[ff哨兵] {datetime.now():%H:%M} {progress}")
                last = progress
            if status.get("isComplete"):
                code, vout = run_openspec("validate", args.change, "--type", "change", "--no-interactive")
                ok = code == 0
                handoff = write_handoff(args.change, status.get("changeRoot", ""), ok, vout)
                print(f"\a[ff哨兵] ✅ 全部 artifact 生成完毕，validate {'通过' if ok else '未通过 ⚠'}。")
                print(f"[ff哨兵] 👉 新开对话，输入：/opsx:apply {args.change}")
                print(f"[ff哨兵] 交接文件：{handoff}")
                return 0 if ok else 2
        time.sleep(args.interval)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n[ff哨兵] 手动退出。")
        sys.exit(130)
