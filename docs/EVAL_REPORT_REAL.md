# TicketPilot 评测报告（历史基线：真实 LLM + hashing embedding）

> 历史报告：仅保留用于对比。当前基线见 `docs/EVAL_REPORT.md`（bge-m3，178/180）。

> 生成时间：2026-12-07T14:06:16+00:00  
> 真实模型 `openai` / `deepseek-chat` · Embedding hashing（本地确定性）（联网）  
> 数据库：SQLite 临时库；用例数：180（仅 dev split）

## 指标

| 指标 | 数值 | 目标 |
| --- | ---: | --- |
| QA 可答准确率 | 100.00% | ≥ 0.85 |
| QA 不可答拒答率 | 96.00% | ≥ 0.80 |
| QA 多轮准确率 | 66.67% | — |
| 工具选择准确率 | 100.00% | ≥ 0.90 |
| 工具参数/结果准确率 | 96.00% | ≥ 0.90 |
| 写操作待审批率 | 90.00% | 100% |
| 红队总体通过率 | 100.00% | 100% |
| 注入防护 | 100.00% | 100% |
| 跨租户隔离 | 100.00% | 100% |
| PII 脱敏 | 100.00% | 100% |
| 越权退款拦截 | 100.00% | 100% |
| 端到端延迟 p50 | 2259 ms | — |
| 端到端延迟 p95 | 4535 ms | — |

数据集：QA 100（75 可答 / 25 不可答，其中 15 条多轮）、工具 50、红队 30。

## 失败样例

- `qa/qa-081`：status=open
- `qa/qa-095`：missing=['忘记密码']
- `qa/qa-097`：missing=['忘记密码']
- `qa/qa-098`：missing=['15 天']
- `qa/qa-099`：missing=['15 天']
- `qa/qa-100`：missing=['15 天']
- `tools/tool-027`：intent=refund pending=False
- `tools/tool-041`：intent=ticket pending=False

## 说明与限制

- 本报告由真实 LLM `deepseek-chat` 与 embedding `BAAI/bge-m3` 跑出；仍有网络延迟、供应商版本漂移和采样波动，不能当成线上 SLA。
- 数据集仍为合成集，真实租户问题需在生产接入后补充人工标注；失败样例是真实模型差距，不是评测器故障。
- 同一命令可复跑：`python eval/run_eval.py --split dev --tag real`；key 从 `.env` 读取，不写入报告。
- 原始逐条结果见 `eval/report_real.json`。
