# -*- coding: utf-8 -*-
"""回填哨兵：监视 DISCUSSION.md 的话题卡状态，卡片变 ANSWERED 后自动预核验证据引用。

做什么（自动）：
  1. 轮询 DISCUSSION.md，解析 `### Tn [Px] [STATUS]` 卡头。
  2. 卡片进入 ANSWERED/ACCEPTED 且存在对应 answers/Tn-*.md 时，提取答案中全部
     文件引用（dsh 源码 + 旧项目路径）与 L 行号引用，逐条核对：文件是否存在、
     被引行的真实内容快照。
  3. 每卡生成 verification/Tn-evidence-check.md 核验报告。
  4. 检测协议违规：解答会话预写 ACCEPTED（裁决权在主对话）。
  5. 监视的卡全部回填后，生成 READY_FOR_ADJUDICATION.md 裁决待办清单并响铃退出。

不做什么：裁决（ACCEPTED/REWORK）与 §5 登记仍由主对话完成。

用法：
  python watch_answers.py                     # 监视第二批 T4,T5,T6,T9,T10（默认）
  python watch_answers.py --cards T8          # 监视第三批
  python watch_answers.py --once              # 对当前状态跑一遍核验后退出
  python watch_answers.py --interval 30       # 轮询间隔秒数
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
DISCUSSION = HERE / "DISCUSSION.md"
ANSWERS_DIR = HERE / "answers"
VERIFY_DIR = HERE / "verification"
READY_MARKER = HERE / "READY_FOR_ADJUDICATION.md"

DSH_ROOT = Path(r"C:\Users\f50012361\deepseek-harness-master\deepseek-harness-master")
OLD_ROOT = HERE.parent.parent  # 仓库根 d:\本体Agent\bentiagent-副本

CARD_RE = re.compile(r"^### (T\d+) \[(P\d)\] \[(\w+)\]", re.M)
# 路径引用（带不带反引号都行），如 packages\core\...\index.ts 或 packages/core/.../agent.ts
PATH_RE = re.compile(
    r"(?<![\w\-.])"  # 词边界：防止从 tsconfig.base.json / db_config.py 中截出 config.*
    r"((?:packages|docs|apps|vendor|core|config|ontology_backend|skills|frontend|scripts)"
    r"[\w\-.·（）\u4e00-\u9fff/\\]*?\.(?:tsx?|py|md|ya?ml|json))"
)
# 行号：L192 / L118–121 / 紧跟路径的 :231 / :246-320
LINE_RE = re.compile(r"(?:L|(?<=[:：]))(\d{1,5})(?:[–\-](\d{1,5}))?")
WINDOW = 60  # 行号归属窗口：路径后至多看这么多字符（且不跨过下一个路径）


def parse_cards(text: str) -> dict[str, str]:
    return {m.group(1): m.group(3) for m in CARD_RE.finditer(text)}


def find_answer_file(card: str) -> Path | None:
    if not ANSWERS_DIR.is_dir():
        return None
    hits = sorted(ANSWERS_DIR.glob(f"{card}-*.md"))
    return hits[0] if hits else None


def resolve_path(ref: str) -> tuple[Path, str]:
    """把引用路径解析到 dsh 或旧项目根。返回 (绝对路径, 归属标签)。"""
    rel = ref.replace("\\", "/")
    if rel.split("/", 1)[0] in ("packages", "docs", "apps", "vendor"):
        return DSH_ROOT / rel, "dsh"
    return OLD_ROOT / rel, "old"


def snapshot_lines(fpath: Path, spans: list[tuple[int, int]], max_lines: int = 3) -> list[str]:
    try:
        lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as e:
        return [f"!! 读取失败: {e}"]
    out = []
    for start, end in spans:
        for n in range(start, min(end, start + max_lines - 1) + 1):
            if 1 <= n <= len(lines):
                out.append(f"  L{n}: {lines[n - 1].strip()[:160]}")
            else:
                out.append(f"  L{n}: !! 超出文件行数（共 {len(lines)} 行）——引用可疑")
    return out


def verify_answer(card: str, answer_file: Path) -> tuple[Path, int, int]:
    """核验一份答案，返回 (报告路径, 引用总数, 问题数)。"""
    text = answer_file.read_text(encoding="utf-8", errors="replace")
    findings: list[str] = []
    problems = 0
    seen: set[str] = set()
    total = 0

    for line in text.splitlines():
        matches = list(PATH_RE.finditer(line))
        for i, m in enumerate(matches):
            ref = m.group(1)
            # 行号只从"本路径末尾 → 下一路径开头/窗口上限"的文本里取，避免串归属
            win_end = matches[i + 1].start() if i + 1 < len(matches) else len(line)
            window = line[m.end(): min(win_end, m.end() + WINDOW)]
            spans = [(int(a), int(b) if b else int(a)) for a, b in LINE_RE.findall(window)]
            key = f"{ref}|{spans}"
            if key in seen:
                continue
            seen.add(key)
            total += 1
            fpath, origin = resolve_path(ref)
            if not fpath.is_file():
                problems += 1
                findings.append(f"- ❌ [{origin}] `{ref}` **文件不存在**（解析为 {fpath}）")
                continue
            if spans:
                snap = snapshot_lines(fpath, spans)
                bad = any("引用可疑" in s or "读取失败" in s for s in snap)
                if bad:
                    problems += 1
                mark = "⚠" if bad else "✔"
                findings.append(f"- {mark} [{origin}] `{ref}`\n" + "\n".join(snap))
            else:
                findings.append(f"- ✔ [{origin}] `{ref}` 存在（无行号引用）")

    VERIFY_DIR.mkdir(exist_ok=True)
    report = VERIFY_DIR / f"{card}-evidence-check.md"
    report.write_text(
        f"# {card} 证据预核验（机器生成，{datetime.now():%Y-%m-%d %H:%M}）\n\n"
        f"来源：`answers/{answer_file.name}`\n\n"
        f"引用共 {total} 条，问题 {problems} 条。"
        f"{'**存在问题引用，裁决时优先人工复核 ❌/⚠ 项。**' if problems else '全部通过存在性+行号范围检查。'}\n\n"
        f"> 注意：本脚本只验证文件存在与行号在范围内，并给出行内容快照；\n"
        f"> **行内容是否支撑论断，仍需主对话人工判断。**\n\n" + "\n".join(findings) + "\n",
        encoding="utf-8",
    )
    return report, total, problems


def write_ready_marker(states: dict[str, str], results: dict[str, tuple[int, int]], violations: list[str]):
    rows = "\n".join(
        f"| {c} | {states.get(c, '?')} | {results[c][0]} 条引用 / {results[c][1]} 条问题 | "
        f"[核验报告](verification/{c}-evidence-check.md) |"
        for c in sorted(results)
    )
    vio = ("\n**协议违规（需在 §5 签章处理）**：\n" + "\n".join(f"- {v}" for v in violations)) if violations else ""
    READY_MARKER.write_text(
        f"# 裁决待办清单（机器生成，{datetime.now():%Y-%m-%d %H:%M}）\n\n"
        f"监视的卡已全部回填。主对话请依次：读答案全文 → 复核核验报告中的 ❌/⚠ 项 → "
        f"抽查关键论断 → 在 DISCUSSION.md 卡头落 ACCEPTED/REWORK → 登记 §5 → 传播连锁结论。\n\n"
        f"| 卡 | 当前状态 | 预核验 | 报告 |\n|---|---|---|---|\n{rows}\n{vio}\n",
        encoding="utf-8",
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cards", default="T4,T5,T6,T9,T10", help="逗号分隔的监视卡号")
    ap.add_argument("--interval", type=int, default=60, help="轮询间隔（秒）")
    ap.add_argument("--once", action="store_true", help="只跑一遍当前状态")
    args = ap.parse_args()
    watch = [c.strip().upper() for c in args.cards.split(",") if c.strip()]

    done: dict[str, tuple[int, int]] = {}
    print(f"[哨兵] 监视 {', '.join(watch)}，间隔 {args.interval}s。Ctrl+C 退出。")

    while True:
        if not DISCUSSION.is_file():
            print(f"[哨兵] !! 找不到 {DISCUSSION}", file=sys.stderr)
            return 1
        states = parse_cards(DISCUSSION.read_text(encoding="utf-8", errors="replace"))
        violations = []

        for card in watch:
            st = states.get(card)
            if card in done or st not in ("ANSWERED", "ACCEPTED"):
                continue
            if st == "ACCEPTED":
                violations.append(f"{card} 卡头被解答会话预写为 ACCEPTED（裁决权在主对话）")
            ans = find_answer_file(card)
            if ans is None:
                print(f"[哨兵] {card} 状态={st} 但 answers/ 下无 {card}-*.md，等待落盘…")
                continue
            report, total, problems = verify_answer(card, ans)
            done[card] = (total, problems)
            flag = f"，其中 {problems} 条问题 ⚠" if problems else "，全部通过 ✔"
            print(f"[哨兵] {datetime.now():%H:%M} {card} 已回填 → 预核验 {total} 条引用{flag} → {report.name}")

        if len(done) == len(watch):
            write_ready_marker(states, done, violations)
            print(f"\a[哨兵] ✅ {', '.join(watch)} 全部回填。裁决待办清单：{READY_MARKER}")
            return 0
        if args.once:
            pending = [c for c in watch if c not in done]
            print(f"[哨兵] --once：已核 {sorted(done) or '无'}，未回填 {pending}")
            return 0
        time.sleep(args.interval)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n[哨兵] 手动退出。")
        sys.exit(130)
