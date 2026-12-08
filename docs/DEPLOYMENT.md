# 部署说明

## 1. 生产环境要求

| 组件 | 建议 |
| --- | --- |
| Python | 3.12+（Docker 镜像使用 3.13） |
| 数据库 | PostgreSQL 15/16 + `pgvector` 扩展 |
| 队列 | Redis 7（Arq worker） |
| LLM | OpenAI 兼容接口（DeepSeek / OpenAI / 自建网关） |
| Embedding | OpenAI 兼容接口，维度与 `TP_EMBEDDING_DIM` 一致（默认 1024） |
| 反向代理 | Nginx / Caddy，终止 TLS，转发 `/api`、`/admin`、`/widget.js` |

## 2. 必填环境变量

```bash
TP_ENV=production
TP_DEBUG=false
TP_DATABASE_URL=postgresql+psycopg://user:pass@db:5432/ticketpilot
TP_REDIS_URL=redis://redis:6379/0
TP_JWT_SECRET=<32 字节以上随机串>
TP_CORS_ORIGINS=["https://console.example.com"]
TP_PUBLIC_BASE_URL=https://api.example.com
TP_LLM_PROVIDER=openai
TP_LLM_BASE_URL=https://api.deepseek.com/v1
TP_LLM_API_KEY=...
TP_LLM_MODEL=deepseek-chat
TP_EMBEDDING_PROVIDER=openai
TP_EMBEDDING_BASE_URL=https://api.siliconflow.cn/v1
TP_EMBEDDING_API_KEY=...
TP_EMBEDDING_MODEL=BAAI/bge-m3
```

注意：

- `TP_JWT_SECRET` 必须替换，且不要提交到仓库。
- `TP_CORS_ORIGINS` 是 JSON 数组；生产不要使用 `*`。
- 使用真实 embedding 时，`TP_EMBEDDING_DIM` 必须与模型输出一致，否则 pgvector 插入失败。
- 首次切库前先执行迁移（见下），不要用 `create_all` 代替。

## 3. 数据库迁移

```bash
alembic upgrade head
```

迁移内容：

1. `58e94b711d90`：15 张业务表（SQLite/Postgres 通用）。
2. `311715fdd4d0`：仅 Postgres：
   - `CREATE EXTENSION IF NOT EXISTS vector`；
   - `knowledge_chunks.embedding` 从 JSON 转 `vector(1024)`；
   - 为 11 张租户表启用 `ENABLE/FORCE ROW LEVEL SECURITY`，策略读取 `current_setting('app.tenant_id', true)`。

应用请求会通过 `set_tenant_context()` 执行 `SET LOCAL app.tenant_id`；后台任务在拿到 job 后同样设置租户上下文。
若自行新增租户表，必须同时补 RLS 策略，否则会绕过数据库层隔离。

## 4. Docker Compose（推荐起步）

```bash
cp .env.example .env
# 编辑 .env：至少替换 TP_JWT_SECRET、LLM/Embedding Key
docker compose up --build -d
docker compose logs -f app
```

> 已在本机 Docker Desktop 实测：`docker compose build` + `up -d` 通过，db/redis/app/worker
> 四服务健康，Alembic 四个迁移在 PG16 + pgvector 上成功执行，seed、登录、后台、Widget
> 和 Redis worker 摄取均通过。
>
> 如果 Docker Hub `auth.docker.io` 超时，可在 `~/.docker/daemon.json` 配 `registry-mirrors`
> 后重启 Docker Desktop，或在可访问 Docker Hub 的机器上预拉基础镜像。
>
> 重要：compose 中 app 以数据库 owner 连接，owner 会绕过 RLS。RLS 已用
> `scripts/pg_smoke.py` 的独立非 owner 探针验证；生产必须把 app 连接切到受限角色，
> 否则数据库层隔离不会对应用生效。

服务：

- `app`：启动前自动 `alembic upgrade head`，监听 8000。
- `worker`：`arq app.workers.ingestion.WorkerSettings`，处理 PDF/URL 摄取与重试。
- `db`：`pgvector/pgvector:pg16`。
- `redis`：AOF 持久化。

验证：

```bash
curl -fsS http://localhost:8000/health
curl -fsS http://localhost:8000/admin/ | head
docker compose exec app alembic current
```

## 4.1 腾讯云公网 Demo（待执行）

> 本机没有 Docker 和腾讯云 CLI，以下步骤尚未实际执行；等 GitHub 仓库可拉取后，由操作者在腾讯云控制台按此清单执行。

1. **CVM / Lighthouse**：Ubuntu 22.04，2 核 4G 起步；安全组只放行 22、80、443。
2. **安装 Docker**：`curl -fsSL https://get.docker.com | sh`，确认 `docker compose version`。
3. **拉代码与配置**：
   ```bash
   git clone <repo-url> ticketpilot && cd ticketpilot
   cp .env.example .env
   # 填 TP_JWT_SECRET、TP_METRICS_TOKEN、DeepSeek/SiliconFlow key、TP_CORS_ORIGINS
   ```
4. **启动**：`docker compose up --build -d`；等待 `curl -fsS http://127.0.0.1:8000/health/ready`。
5. **域名与 TLS**：域名 A 记录指向公网 IP；用 Caddy/Nginx 终止 TLS，反代 `/api`、`/admin`、`/widget.js`、`/health`。
6. **验证**：公网访问 `/admin/` 登录演示账号；`/health/ready` 返回 200；`/metrics` 仅在带 `TP_METRICS_TOKEN` 时返回 200。
7. **成本与安全**：演示结束关闭实例或限制安全组；轮换演示 key；不要把 `.env` 提交到仓库。

## 5. 非 Docker 部署

```bash
python -m venv .venv
. .venv/bin/activate
pip install .
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2
arq app.workers.ingestion.WorkerSettings   # 单独进程
```

前端静态文件：

```bash
cd web
pnpm install --frozen-lockfile
pnpm exec vite build        # 产物 web/dist
```

后端启动时若存在 `web/dist` 会自动挂载 `/admin`；也可由 Nginx 直接托管该目录。

## 6. 反向代理要点

- `/api/`、`/health`、`/metrics`、`/widget.js` 转发到应用。
- `/admin/` 可转发到应用，或由 Nginx 指向 `web/dist`。
- `/api/v1/public/*` 需要允许第三方站点跨域；应用按租户 `allowed_origins` 动态返回 CORS 头，
  不要在该路径上覆盖 `Access-Control-Allow-Origin`。
- `/metrics` 建议只对监控网段开放，或设置 `TP_METRICS_TOKEN` 后由 Prometheus 带 Bearer。

## 7. 扩容与可靠性

- 应用无状态，可水平扩容；聊天为普通 HTTP 请求，不依赖粘性会话。
- worker 可多副本，Arq 从 Redis 竞争任务；任务具备重试、指数退避与 DLQ（`jobs.status = dead`）。
- 审批/建单/退款使用 `Idempotency-Key`，多副本下仍幂等。
- 限流当前为进程内滑动窗口；多副本严格限流需替换为 Redis 实现。
- 数据库连接池：按副本数调整 SQLAlchemy pool（默认 10 + overflow 20），并预留迁移连接。

## 8. 备份与恢复

- PostgreSQL 每日全量 + WAL 归档；至少保留 14 天。
- Redis 若只承载队列，可接受丢失重放；任务表 `jobs` 是最终事实来源，worker 会扫描 pending/retrying。
- 恢复后执行 `alembic current` 确认版本，再启动应用与 worker。

## 9. 观测

- 健康：`GET /health`（DB ping、队列后端、版本）。
- 指标：`GET /metrics`，包含 HTTP 延迟/状态码、Agent 工具调用、审批、队列、LLM 用量。
- 日志：JSON 结构化日志（`TP_LOG_JSON=true`），带 `request_id`、`tenant_id`。
- 审计：`audit_logs` 表 + `/api/v1/admin/audit`，覆盖登录、知识变更、审批、设置变更。
- 建议接入 Sentry（`TP_SENTRY_DSN`）与 Prometheus 告警。

## 10. 上线检查清单

- [ ] `TP_JWT_SECRET` 已替换为强随机值。
- [ ] 数据库已执行 `alembic upgrade head`，`alembic current` 与代码一致。
- [ ] Postgres 已启用 `vector` 扩展；真实 embedding 维度匹配。
- [ ] `TP_CORS_ORIGINS` 白名单收敛，公开 Widget 的租户 `allowed_origins` 已配置。
- [ ] `TP_RATE_LIMIT_ENABLED=true`，阈值按套餐设置。
- [ ] `/metrics` 已限制访问；日志已接入采集。
- [ ] 备份与恢复演练完成。
- [ ] 用真实 LLM/Embedding 复跑 `eval/run_eval.py`，报告归档。
- [ ] 人工抽检 20 条真实问答与 5 条审批流。
