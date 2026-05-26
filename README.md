# codex-thrift

**一条命令，看懂你的 Codex 在哪里烧钱。**

```bash
python3 codex_thrift.py audit ~/your-project
```

## 这是什么

Codex 每次对话都会读取项目文件。读得越多，花得越多。`codex-thrift` 扫描你的项目，告诉你：

- 🔍 **哪些文件在浪费 token** — 大文件、lockfile、测试代码
- 💰 **每天烧多少钱** — 按模型和使用量精确估算
- ✅ **怎么省钱** — 自动生成优化的 AGENTS.md，排除无关文件

## 安装

```bash
# 零依赖，单文件，直接用
curl -O https://raw.githubusercontent.com/xut82429-glitch/codex-thrift/main/codex_thrift.py
chmod +x codex_thrift.py
```

## 使用

```bash
# 审计项目 — 看问题和省钱潜力
python3 codex_thrift.py audit ~/my-project

# 自动修复 — 生成优化的 AGENTS.md
python3 codex_thrift.py fix ~/my-project

# 成本估算 — 对比不同模型的花费
python3 codex_thrift.py --model gpt-5.4 estimate ~/my-project
```

## 示例输出

```
🏥 Codex Thrift 审计报告

> 项目: automation | 扫描时间: 2026-05-26

📊 项目概览
- 文件数: 69
- 总大小: 450 KB
- 语言: python

🔍 发现的问题
🔴 1 个大文件会浪费上下文
   data/processed/processed_data.json — 浪费 13,787 tokens
🟡 没有 AGENTS.md 文件

💰 可节省: 275,740 tokens/天 = $0.34/天 ($10/月)

✅ 建议操作
1. 排除大文件 — 在 AGENTS.md 中添加忽略规则
2. 生成 AGENTS.md — codex-thrift fix
```

## 为什么做这个

用 Codex/Claude Code 时发现：
- 不知道每次对话烧了多少 token
- 经常读到无关文件（lockfile、dist、测试）
- 没有 AGENTS.md 时每次都要重新理解项目
- 换模型不知道能省多少

现有的工具要么只追踪不优化，要么太重。`codex-thrift` 就一个文件，一条命令，直接告诉你问题在哪、怎么修、省多少。

## 特性

- **零依赖** — 纯 Python 标准库，不需要 pip install
- **单文件** — 一个 `codex_thrift.py`，复制就能用
- **快速** — 大项目 <1 秒完成扫描
- **实用** — 不只是报告，还能自动生成优化配置
- **支持多模型** — gpt-5.5/5.4/5.4-mini/claude/mimo/deepseek 定价对比

## 许可

MIT
