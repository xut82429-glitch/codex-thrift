# codex-thrift

**读取 Codex 真实 session 数据，告诉你钱烧在哪里。**

```bash
python3 codex_thrift.py
```

## 输出示例

```
============================================================
  codex-thrift — 真实消耗报告
============================================================
  总会话数: 25
  总 Token: 55,931,582
  估算成本: $147.30

  📊 按模型:
    gpt-5.4                24,409,975 tokens  $57.97  (5次)
    mimo-v2.5-pro          15,853,753 tokens  $15.06  (4次)
    gpt-5.5                15,601,765 tokens  $74.11  (15次)

  🔥 最烧钱的会话:
    $54.39 | 22,900,784 tokens | gpt-5.4 | 上下文膨胀
    $35.00 |  7,368,780 tokens | gpt-5.5 | "你是谁？"
    $28.62 |  6,024,571 tokens | gpt-5.5 | 简单问答

  💡 省钱建议:
  ⚡ "你是谁？" 用了 gpt-5.5 → gpt-5.4-mini 省 88%
  ⚠️  22.9M tokens 会话 → 用 /compact 压缩上下文
  💰 gpt-5.5 降级可省 $25.66
```

## 为什么做这个

用 Codex 一周后发现：
- 一个 "你是谁？" 烧了 $35
- 一个会话烧了 22.9M tokens
- 不知道钱花在哪

现有的 token tracker 只追踪不优化。`codex-thrift` 直接读 Codex 的 session 数据库，展示真实消耗，告诉你哪里在浪费、怎么省。

## 安装

```bash
curl -O https://raw.githubusercontent.com/xut82429-glitch/codex-thrift/main/codex_thrift.py
chmod +x codex_thrift.py
```

零依赖，单文件，Python 3.8+。

## 使用

```bash
# 查看真实消耗报告
python3 codex_thrift.py

# 审计项目 + 生成优化的 AGENTS.md
python3 codex_thrift.py --project ~/my-project --fix
```

## 工作原理

1. 读取 `~/.codex/state_5.sqlite` 中的 `threads` 表
2. 提取 `tokens_used`、`model`、`created_at` 等真实数据
3. 按模型/日期/会话分析成本
4. 识别浪费模式（简单任务用贵模型、上下文膨胀等）
5. 给出具体省钱建议

## 与其他工具的区别

| 工具 | 功能 | 数据源 |
|------|------|--------|
| codeburn | Token 用量 TUI | API 追踪 |
| RepoSpend | 成本 Dashboard | API 追踪 |
| codesight | 上下文生成 | 文件扫描 |
| **codex-thrift** | **真实消耗分析+省钱建议** | **Codex session DB** |

## License

MIT
