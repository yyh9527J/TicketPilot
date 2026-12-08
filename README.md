# TicketPilot

多租户 AI 售后工单系统：知识库检索增强问答、订单/退款工具调用、**写操作人工审批**、
可嵌入 Widget、完整审计与观测。面向中小 SaaS 售后团队，**默认零外部依赖**即可本地演示，
生产可切换 PostgreSQL + pgvector + Redis + 真实 LLM。

[![TicketPilot 3 分钟演示](docs/demo/cover.jpg)](docs/demo/ticketpilot-demo.mp4)

- 项目方案：仓库内不再引用本机绝对路径，设计与取舍见 [docs/DEVLOG.md](docs/DEVLOG.md) 和本文“设计取舍”章节。
- 开发日志：[docs/DEVLOG.md](docs/DEVLOG.md)
- 评测报告：[docs/EVAL_REPORT.md](docs/EVAL_REPORT.md)（含真实 LLM + bge-m3、真实 LLM + hashing、mock 三组基线）
- 部署说明：[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)
- 在线 Demo（腾讯云 CloudBase）：<https://tickpilot-360766-7-1552142281.sh.run.tcloudbase.com/admin/>，演示账号 `owner@acme-demo.com` / `Demo12345!`（mock LLM + SQLite，仅 UI 演示）
- 3 分钟演示视频：[docs/demo/ticketpilot-demo.mp4](docs/demo/ticketpilot-demo.mp4)（3:03，自动录制，含评测与已知限制结束卡）
- 3 分钟演示脚本：[docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md)
- HITL / RLS 复盘：[docs/RETROSPECTIVE.md](docs/RETROSPECTIVE.md)

## 当前状态

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| 0 | 工程骨架、配置、日志、依赖 | ✅ |
| 1 | 模型/迁移、多租户隔离、认证 RBAC | ✅ |
| 2 | 知识摄取、混合检索、Alembic、演示数据 | ✅ |
| 3 | Agent 状态机、工具、审批、Widget | ✅ |
| 4 | 队列重试、幂等、限流、审计、指标 | ✅ |
| 5 | 管理后台（React + Vite） | ✅ |
| 6 | 离线评测：100 QA / 50 工具 / 30 红队 | ✅ dev 180/180，holdout 27/30 |
| 7 | Docker/部署文档 | ✅ 已在本机 Docker Desktop 实测：compose build/up、四服务、迁移、seed、RLS 探针 |
| 8 | 32 项安全/可靠性加固（P0–P2） | ✅ 已完成，见 DEVLOG |

## 6 天提升计划进度

| Day | 内容 | 状态 |
| --- | --- | --- |
| 1 | Docker 构建与 compose 实测 | ✅ `docker compose build/up` 通过，四服务健康，登录/后台/Widget 冒烟通过 |
| 2 | 真实 LLM + embedding 评测 | ✅ `deepseek-chat` + `bge-m3`，dev 178/180，见 EVAL_REPORT |
| 3 | PostgreSQL + pgvector 迁移/RLS/CI | ✅ Docker PG16+pgvector 迁移、seed、RLS 探针、Redis worker 实测通过；CI job 待 remote 触发 |
| 4 | 公开 Demo + 3 分钟演示 | ✅ 腾讯云 CloudBase 持久部署（自动迁移 + seed）；3:03 自动录屏 |
| 5 | README/架构图/取舍/限制 | ✅ 已清理，无本机绝对路径 |
| 6 | HITL / RLS 复盘 | ✅ 文章完成并校对，见 `docs/RETROSPECTIVE.md`；外部平台发布需账号 |

外部阻塞：无（GitHub remote、CloudBase 公网 Demo 均已完成）。CI 已由 GitHub Actions 运行。

## 架构

```mermaid
flowchart TB
    Admin["管理后台 /admin<br/>React + Vite"] --> API["FastAPI"]
    Widget["第三方站点<br/>/widget.js"] --> API
    API --> Auth["Auth / RBAC<br/>JWT + 租户上下文"]
    API --> Agent["Agent 状态机<br/>分类 → 检索 → 决策 → 校验"]
    Agent --> Retrieval["混合检索<br/>BM25 + 向量候选"]
    Agent --> Tools["工具调用<br/>订单 / 退款 / 建单"]
    Agent --> Approval["人工审批<br/>ActionRequest"]
    Tools --> Approval
    API --> DB[("SQLite / PostgreSQL<br/>+ pgvector")]
    API --> Queue[("内存队列 / Redis + Arq")]
    Agent --> LLM["LLM<br/>mock / OpenAI 兼容"]
    Approval --> Audit["审计 / 用量 / 指标"]
    Auth --> DB
    Retrieval --> DB
```

Agent 流程：**分类 → 检索（证据门槛）→ 决策 → 工具调用（最多 3 次）→ 校验/引用 → 回复或转人工**。
`create_ticket`、退款等写操作只创建待审批 `ActionRequest`，人工批准后才执行；所有动作写审计与用量。

## 设计取舍

| 决策 | 选择 | 原因与代价 |
| --- | --- | --- |
| 默认依赖 | SQLite + 内存队列 + mock LLM / hashing embedding | 零外部依赖，`start.bat` 即可演示；代价是没有真实语义、队列不持久、RLS 不启用 |
| 租户隔离 | 应用层强制 `tenant_id` + PostgreSQL RLS 双保险 | 应用过滤保证正确性，RLS 防漏写；代价是生产必须使用非 owner 的受限数据库角色，否则 RLS 会被绕过 |
| 写操作 | 一律 `ActionRequest` + 人工批准 | 退款/建单不可逆，宁可牺牲自动化；代价是审批队列需要运营投入 |
| 并发审批 | 条件 UPDATE CAS + 幂等键 | 多副本/重复点击只执行一次；代价是失败重试需要人工重新发起 |
| 队列 | 默认内存，生产 Redis + Arq | 本地无 Redis 也能跑；代价是生产多副本必须切 Redis，内存模式不保证任务不丢 |
| 评测 | mock 规则基线 + 独立 holdout | 可离线回归，避免把 dev 100% 当泛化；代价是真实模型需另跑一轮并人工抽检 |
| 聊天传输 | 普通 JSON（不做假 SSE） | 接口契约诚实、实现简单；代价是首字延迟高于流式，后续可增加真流式路由 |

## 本地启动（Windows / PowerShell）

双击 `start.bat` 即可启动（首次运行会自动生成演示数据，并打开管理后台）：

```bat
start.bat
:: 不自动打开浏览器
start.bat nobrowser
```

`start.bat` 每次启动都会执行 `alembic upgrade head`；如果 `data/ticketpilot.db` 是早期 seed 脚本创建、没有 `alembic_version`，按提示备份并删除该文件后重跑即可重建演示库。

也可以手动启动：

```powershell
cd TicketPilot
.venv\Scripts\python.exe -m alembic upgrade head
.venv\Scripts\python.exe scripts\seed_demo.py --reset
.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```

打开：

- 管理后台：http://127.0.0.1:8000/admin/
- API 文档：http://127.0.0.1:8000/docs
- 健康检查：http://127.0.0.1:8000/health

演示账号（密码均为 `Demo12345!`）：

| 租户 | 邮箱 | 角色 |
| --- | --- | --- |
| Acme Support | `owner@acme-demo.com` | owner |
| Globex | `owner@globex-demo.com` | owner |
| Initech | `owner@initech-demo.com` | owner |

> 首次使用若没有 `.venv`：`python -m venv .venv`，再 `.venv\Scripts\pip install -e ".[dev]"`。

前端开发模式（可选）：

```powershell
cd web
pnpm install
pnpm dev   # http://127.0.0.1:5173/admin/，/api 代理到 8000
```

生产构建（本机沙箱需 `danger-full-access`，因 esbuild 会 `spawn EPERM`）：

```powershell
cd web
node node_modules/vite/bin/vite.js build --outDir dist
```

后端会自动挂载 `web/dist` 到 `/admin`。

## Docker

```bash
cp .env.example .env
# 修改 TP_JWT_SECRET（至少 32 字节随机串）
docker compose up --build
```

包含 `db`（pgvector/pg16）、`redis`、`app`（自动 `alembic upgrade head`）、`worker`（Arq）。
首次构建会安装 Python/Node 依赖并构建后台；详见 [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)。

## 配置

所有变量使用 `TP_` 前缀，完整示例见 [.env.example](.env.example)。常用：

| 变量 | 说明 |
| --- | --- |
| `TP_DATABASE_URL` | 默认 SQLite；生产 `postgresql+psycopg://...` |
| `TP_REDIS_URL` | 留空用内存队列；生产 Redis |
| `TP_LLM_PROVIDER` | `mock`（离线）或 `openai`（OpenAI 兼容） |
| `TP_EMBEDDING_PROVIDER` | `hashing`（离线）或 `openai` |
| `TP_JWT_SECRET` | JWT 签名密钥，生产必须替换 |
| `TP_CORS_ORIGINS` | JSON 数组，后台/前端来源 |
| `TP_RATE_LIMIT_*` | 租户/IP 每分钟限流 |
| `TP_QUOTA_*` | 月度会话/Token 配额，`-1` 不限 |

## API 摘要

- `POST /api/v1/auth/register|login|refresh`，`GET /api/v1/auth/me`，租户切换与成员管理。
- `GET|POST /api/v1/knowledge/sources`、`POST /sources/upload`（PDF）、`GET /sources/{id}/chunks`、
  `POST /search`、`GET /jobs/{id}`。
- `POST /api/v1/chat`（普通 JSON 响应）、会话列表/详情、转人工。
- `GET|POST /api/v1/tickets`，状态/优先级更新。
- `GET /api/v1/actions`、`POST /api/v1/actions/{id}/approve|reject`（支持 `Idempotency-Key`）。
- `GET /api/v1/admin/dashboard|usage|audit|jobs`，租户设置与密钥轮换，演示订单。
- `GET /api/v1/conversations`、`POST /api/v1/conversations/{id}/messages`（人工客服回复）。
- `POST /api/v1/public/chat`、`GET /api/v1/public/config`、`GET /widget.js`（公开 Widget）。
- `GET /health/live|ready`、`GET /api/v1/health`、`GET /metrics`（Prometheus，支持 Bearer 保护）。

## 评测

```powershell
.venv\Scripts\python.exe eval\build_datasets.py
.venv\Scripts\python.exe eval\run_eval.py
```

- 数据集：100 QA（75 可答 / 25 不可答，其中 15 条多轮）、50 工具、30 红队。
- mock + hashing 离线基线：**dev 180/180 通过**；独立 holdout（未参与调参）27/30，
  QA 可答 93.33%、拒答 80%、工具 80%，红队 100%；p95 ≈ 41 ms。
- DeepSeek `deepseek-chat` + `BAAI/bge-m3` 真实 embedding 复核（dev 180 条，2026-12-08）：
  QA 可答 100%、不可答拒答 100%、多轮 100%、工具选择 100%、工具参数/结果 96%、写操作待审批 100%、
  红队 100%；p50/p95 = 2563/4059 ms；178/180 通过，2 条失败样例已如实列入报告。
  同一轮 LLM 仅换 hashing embedding 时 dev 全过，说明真实 embedding 会改变检索边界，
  **不应把 mock 的 100% 当泛化结果**。
- 报告：[docs/EVAL_REPORT.md](docs/EVAL_REPORT.md)；mock 回归见 [eval/README.md](eval/README.md)。

## 测试与质量

```powershell
.venv\Scripts\python.exe -m pytest tests -q
.venv\Scripts\ruff.exe check app tests eval scripts
cd web; npx tsc --noEmit
```

- 后端 19 个测试：认证/RBAC、刷新令牌轮换、邀请注册、登录锁定、知识摄取与检索、上传限制、
  订单/退款、工单审批与失败回滚、投诉升级、跨租户隔离、公开 Widget / Origin、会话 token、
  注入拦截、配额与用量事件。
- `ruff` 全绿；前端 `tsc --noEmit` 通过。

> Windows 注意：本机 `tempfile.mkdtemp` 创建的目录会被 ACL 拒绝，测试统一使用
> `data/test-runs/<uuid>`（见 `tests/conftest.py`），不要用 pytest `tmp_path`。

## 安全与多租户

- 应用层所有查询强制 `tenant_id`；Postgres 额外启用 **RLS**（`app.tenant_id` 会话变量）。
- 跨租户对象统一返回 404，避免枚举。
- JWT access/refresh 分离；角色 `owner > admin > agent`。
- 写操作人工审批 + 幂等键；退款永不自动执行。
- 注入检测、PII 脱敏（手机/邮箱/身份证/银行卡）在落库前完成。
- 审计日志、请求 ID、Prometheus 指标、结构化日志。

## 目录

```
app/
  api/routers/       auth knowledge chat tickets actions admin public
  core/              配置/DB/安全/限流/指标/日志
  models/            Tenant User Knowledge Conversation Ticket Action Order Job Audit
  services/          agent retrieval llm tools approval ingestion jobs quota
  workers/           Arq worker
migrations/          Alembic（含 Postgres RLS / pgvector）
eval/                数据集、run_eval、报告
web/                 React 后台（Vite）
web/widget/          可嵌入 widget.js
tests/               pytest
docs/                DEVLOG / EVAL_REPORT / DEPLOYMENT
```

## 已知限制

- 默认 `hashing` embedding 无真实语义能力，仅用于离线演示；生产需配置真实 embedding。
- 真实模型 + 真实 embedding 复核仍有 10 条 dev 失败（多轮关键词、拒答边界、待审批漏建）；报告如实列出，未用 holdout 调参。
- `mock` LLM 是规则实现；真实模型接入后需重新跑评测并人工抽检。
- **RLS 的生效前提**：PostgreSQL 超级用户、表 owner 会绕过 RLS。Compose 演示环境为简化初始化使用 owner 账号；生产必须使用独立的非 owner 应用角色，并仅在迁移阶段使用 owner。`scripts/pg_smoke.py` 用受限角色验证了策略本身。
- Redis/Arq 与 Docker Compose 路径已在代码中实现，但当前开发机无 Docker，尚未在本机实测；CI 已加入 `docker-compose` 与 `postgres-rls` job，待推送后由 GitHub Actions 验证。
- 聊天接口当前返回完整 JSON；如需逐 token 流式，可在 `LLMProvider` 增加流式接口并新增 SSE 路由。
- 邀请接口返回一次性邀请链接/token，由管理员手工发送；生产可接入邮件服务。
- 限流当前为进程内滑动窗口；多副本严格限流需替换为 Redis 实现。
