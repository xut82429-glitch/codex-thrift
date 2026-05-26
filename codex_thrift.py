#!/usr/bin/env python3
"""
codex-thrift — 基于真实数据的 Codex 成本优化器

读取 Codex 的 session 数据库，展示真实 token 消耗，定位浪费。

用法:
  python3 codex_thrift.py              # 查看真实消耗
  python3 codex_thrift.py --project .  # 审计项目 + 生成优化配置
  python3 codex_thrift.py --fix        # 自动修复
"""
import sqlite3
import json
import os
import sys
import subprocess
from pathlib import Path
from datetime import datetime, timedelta
from collections import defaultdict

CODEX_DIR = Path.home() / ".codex"
STATE_DB = CODEX_DIR / "state_5.sqlite"
LOGS_DB = CODEX_DIR / "logs_2.sqlite"

MODEL_PRICING = {
    "gpt-5.5":          {"in": 2.50,  "out": 10.00},
    "gpt-5.4":          {"in": 1.25,  "out": 5.00},
    "gpt-5.4-mini":     {"in": 0.15,  "out": 0.60},
    "gpt-5.3-codex":    {"in": 1.25,  "out": 5.00},
    "gpt-5.2":          {"in": 1.25,  "out": 5.00},
    "claude-sonnet-4":  {"in": 3.00,  "out": 15.00},
    "mimo-v2.5-pro":    {"in": 0.50,  "out": 2.00},
    "deepseek-v4-pro":  {"in": 0.27,  "out": 1.10},
}


def get_sessions():
    """从 Codex state DB 读取真实 session 数据。"""
    if not STATE_DB.exists():
        print(f"❌ 未找到 Codex 数据库: {STATE_DB}")
        sys.exit(1)

    db = sqlite3.connect(str(STATE_DB))
    c = db.cursor()
    c.execute("""
        SELECT id, title, model, tokens_used, created_at, cwd, 
               reasoning_effort, approval_mode
        FROM threads 
        WHERE tokens_used > 0
        ORDER BY created_at DESC
    """)
    sessions = []
    for row in c.fetchall():
        sessions.append({
            "id": row[0], "title": row[1], "model": row[2],
            "tokens": row[3], "created_at": row[4], "cwd": row[5],
            "reasoning": row[6], "approval": row[7],
        })
    db.close()
    return sessions


def analyze_sessions(sessions):
    """分析 session 数据。"""
    by_model = defaultdict(lambda: {"count": 0, "tokens": 0, "sessions": []})
    by_date = defaultdict(lambda: {"count": 0, "tokens": 0})
    total_tokens = 0
    total_cost = 0

    for s in sessions:
        model = s["model"] or "unknown"
        tokens = s["tokens"]
        pricing = MODEL_PRICING.get(model, {"in": 1.25, "out": 5.0})
        # Assume 70% input, 30% output
        cost = tokens * 0.7 * pricing["in"] / 1_000_000 + tokens * 0.3 * pricing["out"] / 1_000_000

        by_model[model]["count"] += 1
        by_model[model]["tokens"] += tokens
        by_model[model]["sessions"].append(s)

        if s["created_at"]:
            date = datetime.fromtimestamp(s["created_at"]).strftime("%Y-%m-%d")
            by_date[date]["count"] += 1
            by_date[date]["tokens"] += tokens

        total_tokens += tokens
        total_cost += cost

    return {
        "by_model": dict(by_model),
        "by_date": dict(sorted(by_date.items())),
        "total_tokens": total_tokens,
        "total_cost": total_cost,
        "session_count": len(sessions),
    }


def estimate_project_tokens(path):
    """估算项目会被读取多少 tokens。"""
    root = Path(path).resolve()
    ignore_dirs = {'.git', 'node_modules', '__pycache__', '.venv', 'dist', 'build'}
    ignore_exts = {'.pyc', '.so', '.jpg', '.png', '.mp4', '.zip', '.sqlite', '.db'}
    total = 0
    file_count = 0

    for p in root.rglob("*"):
        if not p.is_file(): continue
        rel = p.relative_to(root)
        if any(d in ignore_dirs for d in rel.parts): continue
        if any(p.name.endswith(e) for e in ignore_exts): continue
        try:
            sz = p.stat().st_size
            if sz > 500_000: continue
            # Rough: 4 chars ≈ 1 token
            total += sz // 4
            file_count += 1
        except: pass

    return total, file_count


def print_report(analysis):
    """输出报告。"""
    print()
    print("=" * 60)
    print("  codex-thrift — 真实消耗报告")
    print("=" * 60)
    print(f"  总会话数: {analysis['session_count']}")
    print(f"  总 Token: {analysis['total_tokens']:,}")
    print(f"  估算成本: ${analysis['total_cost']:.2f}")
    print()

    # By model
    print("  📊 按模型:")
    for model, data in sorted(analysis["by_model"].items(), key=lambda x: -x[1]["tokens"]):
        pricing = MODEL_PRICING.get(model, {"in": 1.25, "out": 5.0})
        cost = data["tokens"] * 0.7 * pricing["in"] / 1_000_000 + data["tokens"] * 0.3 * pricing["out"] / 1_000_000
        bar = "█" * min(int(data["tokens"] / analysis["total_tokens"] * 40), 40)
        print(f"    {model:<20} {data['tokens']:>12,} tokens  ${cost:>8.2f}  ({data['count']}次)")
        print(f"      {bar}")
    print()

    # By date
    print("  📅 按日期:")
    for date, data in analysis["by_date"].items():
        bar = "█" * min(int(data["tokens"] / max(d["tokens"] for d in analysis["by_date"].values()) * 30), 30)
        print(f"    {date}  {data['tokens']:>12,} tokens  ({data['count']}次) {bar}")
    print()

    # Top expensive sessions
    all_sessions = []
    for model_data in analysis["by_model"].values():
        all_sessions.extend(model_data["sessions"])
    all_sessions.sort(key=lambda x: -x["tokens"])

    print("  🔥 最烧钱的会话:")
    for s in all_sessions[:5]:
        model = s["model"] or "?"
        pricing = MODEL_PRICING.get(model, {"in": 1.25, "out": 5.0})
        cost = s["tokens"] * 0.7 * pricing["in"] / 1_000_000 + s["tokens"] * 0.3 * pricing["out"] / 1_000_000
        title = (s["title"] or s["id"][:30])[:50]
        date = datetime.fromtimestamp(s["created_at"]).strftime("%m-%d %H:%M") if s["created_at"] else "?"
        print(f"    ${cost:>6.2f} | {s['tokens']:>12,} tokens | {model:<16} | {date} | {title}")
    print()

    # Savings suggestions
    print("  💡 省钱建议:")
    suggestions = []

    # Check for expensive models used for simple tasks
    for s in all_sessions:
        if s["model"] == "gpt-5.5" and s["tokens"] > 500_000:
            title = (s["title"] or "")[:40]
            if any(kw in title.lower() for kw in ["谁", "怎么", "为什么", "是什么", "what", "how", "why"]):
                suggestions.append(f"  ⚡ 会话 '{title}' 用了 gpt-5.5 消耗 {s['tokens']:,} tokens")
                suggestions.append(f"     → 简单问答用 gpt-5.4-mini 就够，省 88%")

    # Check for runaway sessions
    for s in all_sessions[:3]:
        if s["tokens"] > 5_000_000:
            suggestions.append(f"  ⚠️  会话消耗 {s['tokens']:,} tokens — 可能存在上下文膨胀")
            suggestions.append(f"     → 及时用 /compact 压缩上下文，或拆分任务")

    # Model downgrade savings
    if analysis["by_model"].get("gpt-5.5"):
        gpt55_tokens = analysis["by_model"]["gpt-5.5"]["tokens"]
        savings = gpt55_tokens * (2.50 - 0.15) / 1_000_000 * 0.7
        if savings > 1:
            suggestions.append(f"  💰 gpt-5.5 → gpt-5.4-mini 可省 ${savings:.2f}")

    if not suggestions:
        suggestions.append("  ✅ 当前配置合理")

    for s in suggestions:
        print(s)
    print()


def generate_agents_md(project_path):
    """生成针对该项目的优化 AGENTS.md。"""
    root = Path(project_path).resolve()
    # Detect stack
    stack = []
    if (root / "requirements.txt").exists() or (root / "pyproject.toml").exists():
        stack.append("python")
    if (root / "package.json").exists():
        stack.append("javascript")
    if (root / "Cargo.toml").exists():
        stack.append("rust")

    # Git hotspots
    hotspots = []
    try:
        r = subprocess.run(["git", "log", "--pretty=format:", "--name-only", "-100"],
                         capture_output=True, text=True, cwd=root, timeout=10)
        if r.returncode == 0:
            freq = defaultdict(int)
            for line in r.stdout.strip().split('\n'):
                if line.strip(): freq[line.strip()] += 1
            hotspots = sorted(freq.items(), key=lambda x: -x[1])[:10]
    except: pass

    # Directory structure
    dirs = defaultdict(int)
    for p in root.rglob("*"):
        if p.is_file():
            rel = p.relative_to(root)
            if not any(d.startswith('.') for d in rel.parts):
                d = rel.parts[0] if len(rel.parts) > 1 else "."
                dirs[d] += 1

    lines = ["# AGENTS.md\n"]
    if stack:
        lines.append(f"## 技术栈\n- {', '.join(stack)}\n")

    lines.append("## 目录结构")
    for d, c in sorted(dirs.items(), key=lambda x: -x[1])[:10]:
        if d != ".": lines.append(f"- `{d}/` ({c} 文件)")
    lines.append("")

    if hotspots:
        lines.append("## 核心文件")
        for p, f in hotspots[:8]:
            lines.append(f"- `{p}` ({f}次变更)")
        lines.append("")

    lines.append("## 规则")
    lines.append("- 用 `rg` 搜索，不全文件读取")
    lines.append("- 不读取 lockfile、构建产物、大数据文件")
    lines.append("- 修改前先理解上下文，最小改动")

    content = "\n".join(lines)
    out = root / "AGENTS.md"
    out.write_text(content)
    return content


def main():
    import argparse
    parser = argparse.ArgumentParser(prog="codex-thrift")
    parser.add_argument("--project", "-p", help="审计项目路径")
    parser.add_argument("--fix", action="store_true", help="生成优化的 AGENTS.md")
    args = parser.parse_args()

    # Always show real usage first
    sessions = get_sessions()
    if not sessions:
        print("没有找到 Codex session 数据。")
        return

    analysis = analyze_sessions(sessions)
    print_report(analysis)

    # Project audit
    if args.project:
        tokens, files = estimate_project_tokens(args.project)
        print(f"  📁 项目: {Path(args.project).resolve().name}")
        print(f"     文件: {files} | 预估上下文: {tokens:,} tokens")
        pricing = MODEL_PRICING.get("gpt-5.4", {"in": 1.25})
        cost = tokens * pricing["in"] / 1_000_000
        print(f"     每次读取成本: ${cost:.4f}")
        print()

        if args.fix:
            content = generate_agents_md(args.project)
            print(f"  ✅ 已生成 AGENTS.md ({len(content)} chars)")


if __name__ == "__main__":
    main()
