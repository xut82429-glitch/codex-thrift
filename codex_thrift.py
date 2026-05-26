#!/usr/bin/env python3
"""
codex-thrift — Codex 项目成本审计与优化工具

一条命令：扫描项目 → 诊断问题 → 生成优化配置 → 展示省了多少钱
"""
import os
import sys
import json
import subprocess
import argparse
from pathlib import Path
from datetime import datetime
from collections import defaultdict

# ============================================================
# Token 估算（不依赖 tiktoken，用字符比估算）
# ============================================================
def estimate_tokens(text: str) -> int:
    """估算 token 数。英文 ~4 chars/token，中文 ~1.5 chars/token。"""
    if not text:
        return 0
    cn_chars = sum(1 for c in text if '\u4e00' <= c <= '\u9fff')
    other_chars = len(text) - cn_chars
    return int(cn_chars / 1.5 + other_chars / 4)

# ============================================================
# 模型定价（每 1M tokens，美元）
# ============================================================
MODEL_PRICING = {
    "gpt-5.5":        {"input": 2.50,  "output": 10.00, "cached": 0.25},
    "gpt-5.4":        {"input": 1.25,  "output": 5.00,  "cached": 0.125},
    "gpt-5.4-mini":   {"input": 0.15,  "output": 0.60,  "cached": 0.015},
    "gpt-5.3-codex":  {"input": 1.25,  "output": 5.00,  "cached": 0.125},
    "gpt-5.2":        {"input": 1.25,  "output": 5.00,  "cached": 0.125},
    "claude-sonnet-4": {"input": 3.00, "output": 15.00, "cached": 0.30},
    "mimo-v2.5-pro":  {"input": 0.50,  "output": 2.00,  "cached": 0.05},
    "deepseek-v4-pro":{"input": 0.27,  "output": 1.10,  "cached": 0.07},
}

# ============================================================
# 忽略模式
# ============================================================
IGNORE_DIRS = {
    '.git', 'node_modules', '__pycache__', '.venv', 'venv', 'env',
    '.env', 'dist', 'build', '.next', '.nuxt', 'target', 'vendor',
    '.tox', '.mypy_cache', '.pytest_cache', 'coverage', '.eggs',
    '*.egg-info', '.gradle', '.idea', '.vscode', '.DS_Store',
    'Pods', '.cargo', 'bin', 'obj',
}

IGNORE_FILES = {
    'package-lock.json', 'yarn.lock', 'pnpm-lock.lock', 'poetry.lock',
    'Cargo.lock', 'go.sum', 'composer.lock', 'Pipfile.lock',
    '.DS_Store', 'Thumbs.db',
}

IGNORE_EXTS = {
    '.pyc', '.pyo', '.so', '.dll', '.dylib', '.o', '.a',
    '.jpg', '.jpeg', '.png', '.gif', '.ico', '.svg', '.webp',
    '.mp3', '.mp4', '.avi', '.mov', '.wav',
    '.zip', '.tar', '.gz', '.bz2', '.rar', '.7z',
    '.woff', '.woff2', '.ttf', '.eot',
    '.sqlite', '.db', '.sqlite3',
    '.pdf', '.doc', '.docx', '.xls', '.xlsx',
    '.min.js', '.min.css',
}

# ============================================================
# 核心扫描器
# ============================================================
class ProjectScanner:
    def __init__(self, root: str = "."):
        self.root = Path(root).resolve()
        self.files = []
        self.issues = []
        self.stats = defaultdict(int)

    def scan(self):
        """扫描项目。"""
        for path in self.root.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(self.root)
            parts = rel.parts

            # 跳过忽略目录
            if any(p in IGNORE_DIRS or p.startswith('.') for p in parts[:-1]):
                continue
            if rel.name in IGNORE_FILES:
                continue
            if any(rel.name.endswith(ext) for ext in IGNORE_EXTS):
                continue
            if any(rel.name.endswith(ext) for ext in ['.lock']):
                continue

            try:
                size = path.stat().st_size
                if size > 1_000_000:  # > 1MB
                    continue
                self.files.append({
                    "path": str(rel),
                    "size": size,
                    "ext": path.suffix,
                })
            except (PermissionError, OSError):
                continue

        self.stats["total_files"] = len(self.files)
        self.stats["total_size"] = sum(f["size"] for f in self.files)
        return self

    def analyze_git_hotspots(self):
        """分析 git 热点文件。"""
        try:
            result = subprocess.run(
                ["git", "log", "--pretty=format:", "--name-only", "-200"],
                capture_output=True, text=True, cwd=self.root, timeout=10
            )
            if result.returncode == 0:
                freq = defaultdict(int)
                for line in result.stdout.strip().split('\n'):
                    line = line.strip()
                    if line:
                        freq[line] += 1
                self.hotspots = sorted(freq.items(), key=lambda x: -x[1])[:20]
            else:
                self.hotspots = []
        except Exception:
            self.hotspots = []
        return self

    def read_agents_md(self):
        """读取现有 AGENTS.md。"""
        for name in ["AGENTS.md", "CLAUDE.md", ".cursorrules"]:
            path = self.root / name
            if path.exists():
                try:
                    content = path.read_text(errors='ignore')
                    self.agents_md = {
                        "name": name,
                        "content": content,
                        "tokens": estimate_tokens(content),
                        "exists": True,
                    }
                    return self
                except Exception:
                    pass
        self.agents_md = {"exists": False}
        return self

    def detect_stack(self):
        """检测技术栈。"""
        stack = {"languages": set(), "frameworks": set(), "tools": set()}

        indicators = {
            "package.json": ("node", None),
            "requirements.txt": ("python", None),
            "pyproject.toml": ("python", None),
            "Cargo.toml": ("rust", None),
            "go.mod": ("go", None),
            "Gemfile": ("ruby", None),
            "pom.xml": ("java", None),
            "build.gradle": ("java", None),
            "CMakeLists.txt": ("cpp", None),
            "Makefile": (None, "make"),
            "Dockerfile": (None, "docker"),
            "docker-compose.yml": (None, "docker"),
            ".github/workflows": (None, "github-actions"),
            "tsconfig.json": ("typescript", None),
            "next.config.js": (None, "nextjs"),
            "nuxt.config.ts": (None, "nuxt"),
            "vite.config.ts": (None, "vite"),
            "tailwind.config.js": (None, "tailwind"),
            ".eslintrc.js": (None, "eslint"),
            "jest.config.js": (None, "jest"),
            "pytest.ini": (None, "pytest"),
            "tox.ini": (None, "tox"),
            ".pre-commit-config.yaml": (None, "pre-commit"),
        }

        for filename, (lang, tool) in indicators.items():
            if (self.root / filename).exists():
                if lang:
                    stack["languages"].add(lang)
                if tool:
                    stack["tools"].add(tool)

        # Count by extension
        ext_count = defaultdict(int)
        for f in self.files:
            ext_count[f["ext"]] += 1

        lang_exts = {
            ".py": "python", ".js": "javascript", ".ts": "typescript",
            ".jsx": "react", ".tsx": "react-ts", ".go": "go",
            ".rs": "rust", ".java": "java", ".rb": "ruby",
            ".cpp": "cpp", ".c": "c", ".swift": "swift",
            ".kt": "kotlin", ".scala": "scala", ".php": "php",
            ".vue": "vue", ".svelte": "svelte",
        }
        for ext, count in sorted(ext_count.items(), key=lambda x: -x[1]):
            if ext in lang_exts and count > 3:
                stack["languages"].add(lang_exts[ext])

        self.stack = {k: sorted(v) for k, v in stack.items()}
        self.ext_count = dict(sorted(ext_count.items(), key=lambda x: -x[1])[:10])
        return self


# ============================================================
# 诊断引擎
# ============================================================
class DiagnosticEngine:
    def __init__(self, scanner: ProjectScanner, model: str = "gpt-5.4"):
        self.s = scanner
        self.model = model
        self.issues = []
        self.savings = []

    def run_all(self):
        self.check_context_bloat()
        self.check_agents_md_quality()
        self.check_lockfile_context()
        self.check_test_file_ratio()
        self.check_model_efficiency()
        self.check_docstring_verbosity()
        return self

    def check_context_bloat(self):
        """检查上下文膨胀。"""
        # Large files that would be read
        large_files = [f for f in self.s.files if f["size"] > 50_000]
        if large_files:
            total_tokens = sum(estimate_tokens(Path(self.s.root / f["path"]).read_text(errors='ignore') if (self.s.root / f["path"]).exists() else "") for f in large_files[:5])
            self.issues.append({
                "id": "CONTEXT_BLOAT",
                "severity": "high",
                "title": f"{len(large_files)} 个大文件会浪费上下文",
                "detail": f"这些文件每个 >50KB，如果被读取会消耗大量 token",
                "files": [f["path"] for f in large_files[:10]],
                "token_waste": total_tokens,
            })
            self.savings.append(("CONTEXT_BLOAT", total_tokens))

    def check_agents_md_quality(self):
        """检查 AGENTS.md 质量。"""
        if not self.s.agents_md.get("exists"):
            self.issues.append({
                "id": "NO_AGENTS_MD",
                "severity": "medium",
                "title": "没有 AGENTS.md 文件",
                "detail": "没有项目指令文件，Codex 每次都要重新理解项目结构",
                "fix": "auto-generate",
            })
            return

        tokens = self.s.agents_md["tokens"]
        if tokens > 5000:
            self.issues.append({
                "id": "AGENTS_MD_BLOAT",
                "severity": "high",
                "title": f"AGENTS.md 太大：{tokens} tokens",
                "detail": "每次对话都会注入，建议压缩到 2000 tokens 以内",
                "token_waste": tokens - 2000,
            })
            self.savings.append(("AGENTS_MD_BLOAT", tokens - 2000))

    def check_lockfile_context(self):
        """检查 lockfile 是否会被误读。"""
        lockfiles = ["package-lock.json", "yarn.lock", "pnpm-lock.lock",
                     "poetry.lock", "Cargo.lock", "go.sum"]
        found = [f for f in lockfiles if (self.s.root / f).exists()]
        if found:
            total_size = sum((self.s.root / f).stat().st_size for f in found if (self.s.root / f).exists())
            tokens = estimate_tokens("x" * total_size)  # rough
            self.issues.append({
                "id": "LOCKFILE_CONTEXT",
                "severity": "medium",
                "title": f"Lockfile 可能被读取: {', '.join(found)}",
                "detail": f"总大小 {total_size//1024}KB，如果不排除会浪费 {tokens} tokens",
                "token_waste": tokens,
            })

    def check_test_file_ratio(self):
        """检查测试文件比例。"""
        test_files = [f for f in self.s.files if "test" in f["path"].lower() or "spec" in f["path"].lower() or "tests" in f["path"].lower()]
        if test_files:
            total_test_size = sum(f["size"] for f in test_files)
            total_size = self.s.stats["total_size"]
            ratio = total_test_size / total_size * 100 if total_size > 0 else 0
            if ratio > 30:
                tokens = estimate_tokens("x" * total_test_size)
                self.issues.append({
                    "id": "TEST_CONTEXT_BLOAT",
                    "severity": "low",
                    "title": f"测试文件占 {ratio:.0f}% 的代码量",
                    "detail": f"建议在 AGENTS.md 中指定只在需要时读取测试文件",
                    "test_files": len(test_files),
                    "token_waste": tokens // 2,
                })

    def check_model_efficiency(self):
        """检查模型效率。"""
        pricing = MODEL_PRICING.get(self.model)
        if not pricing:
            return
        # Estimate daily cost
        daily_tokens = 200_000  # typical heavy usage
        daily_cost = daily_tokens * pricing["input"] / 1_000_000
        mini_cost = daily_tokens * MODEL_PRICING.get("gpt-5.4-mini", {}).get("input", 0.15) / 1_000_000
        if daily_cost > 1:
            self.issues.append({
                "id": "MODEL_COST",
                "severity": "medium",
                "title": f"当前模型 {self.model} 日均成本 ~${daily_cost:.2f}",
                "detail": f"如果部分任务降级到 gpt-5.4-mini，日均 ${mini_cost:.2f}，月省 ${(daily_cost-mini_cost)*30:.0f}",
                "current_model": self.model,
                "daily_cost": daily_cost,
                "cheaper_daily": mini_cost,
            })

    def check_docstring_verbosity(self):
        """检查文档字符串冗余度。"""
        py_files = [f for f in self.s.files if f["ext"] == ".py"]
        if not py_files:
            return
        total_doc_tokens = 0
        sampled = py_files[:50]
        for f in sampled:
            try:
                content = (self.s.root / f["path"]).read_text(errors='ignore')
                # Rough docstring extraction
                in_docstring = False
                doc_chars = 0
                for line in content.split('\n'):
                    stripped = line.strip()
                    if '"""' in stripped or "'''" in stripped:
                        in_docstring = not in_docstring
                        doc_chars += len(stripped)
                    elif in_docstring:
                        doc_chars += len(stripped)
                total_doc_tokens += estimate_tokens("x" * doc_chars)
            except Exception:
                pass
        if total_doc_tokens > 5000:
            self.issues.append({
                "id": "DOCSTRING_BLOAT",
                "severity": "low",
                "title": f"Python docstrings 约 {total_doc_tokens} tokens",
                "detail": "大量 docstring 会被读取，考虑精简或排除",
            })


# ============================================================
# AGENTS.md 生成器
# ============================================================
class AgentsMdGenerator:
    def __init__(self, scanner: ProjectScanner):
        self.s = scanner

    def generate(self) -> str:
        """生成优化的 AGENTS.md。"""
        lines = ["# AGENTS.md\n"]

        # Stack
        if self.s.stack.get("languages"):
            lines.append(f"## 技术栈\n- 语言: {', '.join(self.s.stack['languages'])}")
        if self.s.stack.get("frameworks"):
            lines.append(f"- 框架: {', '.join(self.s.stack['frameworks'])}")
        if self.s.stack.get("tools"):
            lines.append(f"- 工具: {', '.join(self.s.stack['tools'])}")
        lines.append("")

        # Project structure
        lines.append("## 项目结构")
        # Group files by directory
        dirs = defaultdict(int)
        for f in self.s.files:
            d = f["path"].split("/")[0] if "/" in f["path"] else "."
            dirs[d] += 1
        for d, count in sorted(dirs.items(), key=lambda x: -x[1])[:15]:
            if d != ".":
                lines.append(f"- `{d}/` — {count} 个文件")
        lines.append("")

        # Hotspots
        if self.s.hotspots:
            lines.append("## 高频变更文件（核心代码）")
            for path, freq in self.s.hotspots[:10]:
                lines.append(f"- `{path}` — 变更 {freq} 次")
            lines.append("")

        # Key rules
        lines.append("## 规则")
        lines.append("- 不要读取 `node_modules/`、`dist/`、`build/` 等构建产物")
        lines.append("- 不要读取 lockfile（package-lock.json 等）")
        lines.append("- 修改前先理解上下文，最小化改动")
        lines.append("- 用 `rg` 搜索而非全文件读取")
        if self.s.stack.get("languages"):
            lang = self.s.stack["languages"][0]
            lines.append(f"- 主语言: {lang}，代码注释用英文")
        lines.append("")

        # Test guidance
        test_files = [f for f in self.s.files if "test" in f["path"].lower()]
        if test_files:
            lines.append("## 测试")
            test_dirs = set()
            for f in test_files:
                d = "/".join(f["path"].split("/")[:-1])
                test_dirs.add(d)
            lines.append(f"- 测试目录: {', '.join(f'`{d}`' for d in sorted(test_dirs)[:5])}")
            lines.append("- 只在修改相关代码时读取测试文件")
            lines.append("")

        return "\n".join(lines)


# ============================================================
# 报告生成器
# ============================================================
class ReportGenerator:
    def __init__(self, scanner: ProjectScanner, diagnostics: DiagnosticEngine):
        self.s = scanner
        self.d = diagnostics

    def generate(self) -> str:
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        lines = [
            f"# 🏥 Codex Thrift 审计报告",
            f"",
            f"> 项目: `{self.s.root.name}` | 扫描时间: {now}",
            f"",
        ]

        # Overview
        lines.append("## 📊 项目概览")
        lines.append(f"- 文件数: {self.s.stats['total_files']}")
        lines.append(f"- 总大小: {self.s.stats['total_size'] / 1024:.0f} KB")
        if self.s.stack.get("languages"):
            lines.append(f"- 语言: {', '.join(self.s.stack['languages'])}")
        if self.s.stack.get("tools"):
            lines.append(f"- 工具: {', '.join(self.s.stack['tools'])}")
        lines.append("")

        # File type distribution
        if self.s.ext_count:
            lines.append("### 文件类型分布")
            for ext, count in list(self.s.ext_count.items())[:8]:
                bar = "█" * min(count, 30)
                lines.append(f"  `{ext or '(无扩展名)'}` {bar} ({count})")
            lines.append("")

        # Issues
        if self.d.issues:
            lines.append("## 🔍 发现的问题")
            for issue in self.d.issues:
                icon = {"high": "🔴", "medium": "🟡", "low": "🟢"}[issue["severity"]]
                lines.append(f"\n### {icon} {issue['title']}")
                lines.append(f"{issue['detail']}")
                if issue.get("files"):
                    for f in issue["files"][:5]:
                        lines.append(f"  - `{f}`")
                if issue.get("token_waste"):
                    lines.append(f"  - 💰 浪费约 **{issue['token_waste']:,}** tokens")
            lines.append("")

        # Savings summary
        total_wasted = sum(t for _, t in self.d.savings)
        if total_wasted > 0:
            lines.append("## 💰 可节省的 Token")
            lines.append(f"- 每次对话浪费: **{total_wasted:,}** tokens")
            lines.append(f"- 假设每天 20 次对话: **{total_wasted * 20:,}** tokens/天")
            pricing = MODEL_PRICING.get("gpt-5.4", {"input": 1.25})
            daily_savings = total_wasted * 20 * pricing["input"] / 1_000_000
            lines.append(f"- 约 **${daily_savings:.2f}**/天 (${daily_savings*30:.0f}/月)")
            lines.append("")

        # Git hotspots
        if self.s.hotspots:
            lines.append("## 🔥 Git 热点文件（高频变更）")
            for path, freq in self.s.hotspots[:10]:
                lines.append(f"- `{path}` — {freq} 次变更")
            lines.append("")

        # Action items
        lines.append("## ✅ 建议操作")
        action_num = 1
        for issue in self.d.issues:
            if issue["id"] == "NO_AGENTS_MD":
                lines.append(f"{action_num}. **生成 AGENTS.md** — `codex-thrift fix`")
                action_num += 1
            elif issue["id"] == "CONTEXT_BLOAT":
                lines.append(f"{action_num}. **排除大文件** — 在 AGENTS.md 中添加忽略规则")
                action_num += 1
            elif issue["id"] == "AGENTS_MD_BLOAT":
                lines.append(f"{action_num}. **压缩 AGENTS.md** — 从 {issue.get('token_waste', 0)+2000} 降到 2000 tokens")
                action_num += 1
            elif issue["id"] == "MODEL_COST":
                lines.append(f"{action_num}. **考虑降级模型** — 部分任务用 gpt-5.4-mini")
                action_num += 1
        if action_num == 1:
            lines.append("✅ 项目状态良好，无需优化！")

        return "\n".join(lines)


# ============================================================
# CLI 入口
# ============================================================
def cmd_audit(args):
    """审计项目。"""
    root = args.path or "."
    model = args.model or "gpt-5.4"

    print(f"🔍 扫描项目: {Path(root).resolve()}")
    scanner = ProjectScanner(root)
    scanner.scan().analyze_git_hotspots().read_agents_md().detect_stack()

    print(f"📊 发现 {scanner.stats['total_files']} 个文件, {scanner.stats['total_size']/1024:.0f} KB")
    print(f"🛠  技术栈: {', '.join(scanner.stack.get('languages', []))}")

    print(f"\n🔬 运行诊断...")
    diagnostics = DiagnosticEngine(scanner, model)
    diagnostics.run_all()

    report = ReportGenerator(scanner, diagnostics).generate()

    # Output
    if args.output:
        Path(args.output).write_text(report)
        print(f"\n📝 报告已保存: {args.output}")
    else:
        print("\n" + report)

    return report


def cmd_fix(args):
    """生成优化的 AGENTS.md。"""
    root = args.path or "."
    print(f"🔍 扫描项目: {Path(root).resolve()}")

    scanner = ProjectScanner(root)
    scanner.scan().analyze_git_hotspots().read_agents_md().detect_stack()

    generator = AgentsMdGenerator(scanner)
    content = generator.generate()

    output_path = Path(root) / "AGENTS.md"
    if output_path.exists() and not args.force:
        print(f"⚠️  AGENTS.md 已存在，使用 --force 覆盖")
        print(f"\n预览:\n{content[:500]}...")
        return

    output_path.write_text(content)
    tokens = estimate_tokens(content)
    print(f"✅ 已生成 AGENTS.md ({tokens} tokens)")
    print(f"   路径: {output_path}")


def cmd_estimate(args):
    """估算成本。"""
    root = args.path or "."
    model = args.model or "gpt-5.4"
    sessions = args.sessions or 20

    scanner = ProjectScanner(root)
    scanner.scan()

    # Estimate total context tokens
    total_tokens = 0
    for f in scanner.files:
        try:
            content = (scanner.root / f["path"]).read_text(errors='ignore')
            total_tokens += estimate_tokens(content)
        except Exception:
            pass

    pricing = MODEL_PRICING.get(model, {"input": 1.25, "output": 5.0})

    # Per-session: assume reading 10% of context
    session_input = total_tokens // 10
    session_output = 2000  # typical output

    daily_cost = sessions * (
        session_input * pricing["input"] / 1_000_000 +
        session_output * pricing["output"] / 1_000_000
    )

    print(f"📊 成本估算: {Path(root).resolve().name}")
    print(f"   模型: {model}")
    print(f"   项目上下文: {total_tokens:,} tokens")
    print(f"   每次会话: ~{session_input:,} input + {session_output:,} output tokens")
    print(f"   日均 ({sessions} 次): ${daily_cost:.2f}")
    print(f"   月均: ${daily_cost*30:.0f}")
    print()

    # Compare models
    print("   模型对比:")
    for m, p in MODEL_PRICING.items():
        cost = sessions * (session_input * p["input"] / 1_000_000 + session_output * p["output"] / 1_000_000)
        marker = " ← 当前" if m == model else ""
        print(f"     {m:<20} ${cost:.2f}/天  ${cost*30:.0f}/月{marker}")


def main():
    parser = argparse.ArgumentParser(
        prog="codex-thrift",
        description="Codex 项目成本审计与优化工具",
    )
    parser.add_argument("--path", "-p", help="项目路径", default=".")
    parser.add_argument("--model", "-m", help="当前使用的模型", default="gpt-5.4")

    sub = parser.add_subparsers(dest="command")

    # audit
    p_audit = sub.add_parser("audit", help="审计项目健康度和成本")
    p_audit.add_argument("--output", "-o", help="报告输出路径")

    # fix
    p_fix = sub.add_parser("fix", help="生成优化的 AGENTS.md")
    p_fix.add_argument("--force", "-f", action="store_true", help="覆盖已有文件")

    # estimate
    p_est = sub.add_parser("estimate", help="估算成本")
    p_est.add_argument("--sessions", "-s", type=int, default=20, help="每天会话数")

    args = parser.parse_args()

    if args.command == "audit":
        cmd_audit(args)
    elif args.command == "fix":
        cmd_fix(args)
    elif args.command == "estimate":
        cmd_estimate(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
