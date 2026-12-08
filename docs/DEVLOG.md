# TicketPilot 开发日志

> 本文件记录每次改动、关键决策与验证结果。按时间倒序或阶段追加，最新进展在最上方。
> 项目方案：仓库外部的 TicketPilot 项目方案文档（不在仓库内引用本机路径）

## 2026-12-08 · 阶段 14：人工客服回复与寒暄不转人工

- 修复后台会话详情在“已转人工”后仍调用 `/chat` 的问题：新增 `POST /api/v1/conversations/{id}/messages`，以 `agent` 角色落库，不触发 AI；前端在 `status=escalated` 时改走该接口。
- 修复 mock Agent 把“你好，哈哈”当知识库未命中而转人工：`other` 意图直接礼貌回应，不检索、不升级；OpenAI system prompt 增加寒暄规则。
- 测试：新增 2 条，`tests/test_knowledge_chat.py` 9 passed；前端 tsc + vite build 通过（55 modules）。
- 线上验证：CloudBase 部署 `4a3e7ae` 后，“你好，哈哈”返回 open 且不转人工；投诉会话升级后 `POST /conversations/{id}/messages` 返回 `role=agent`，详情最后一条为 agent。

## 2026-12-08 · 阶段 13：云托管启动自动迁移与演示 seed

- 公网 CloudBase 实例 `/admin/` 可打开但登录 500；日志无堆栈，错误邮箱同样 500，定位为容器内 SQLite 未建表/未 seed。
- Dockerfile 启动入口改为 `scripts/entrypoint.sh`：先 `alembic upgrade head`，再在 `TP_ENV != prod` 且 `TP_SEED_DEMO=1`（默认）时执行幂等 `seed_demo.py`，最后启动 uvicorn。
- 该改动让 CloudBase/Git 自动部署和本地 Docker 启动都能自初始化；生产 `TP_ENV=prod` 不会创建演示账号。
- 验证：`sh -n scripts/entrypoint.sh` 通过；容器内 `/app/data` 可能不存在，entrypoint 先 `mkdir -p` 再迁移，避免 SQLite 无法打开导致启动失败。
- 首次推送 `90694a5` 后 CloudBase 仍返回 500，webhook 已收到 push；补齐 data 目录后再次推送观察。
- 最终验证（提交 `55f9aeb` 部署后）：CloudBase `/admin/` 200，`owner@acme-demo.com / Demo12345!` 登录 200，`/auth/me`、`/admin/dashboard`、`/knowledge/sources` 均 200；`/health/ready` 返回 env=dev、database=ok。公网 Demo 正式可用。
- README 更新在线 Demo 地址与 6 天计划状态；外部阻塞清零。

## 2026-12-08 · 阶段 12：GitHub 发布与历史清理

- 使用 GitHub CLI 2.106.1 设备流登录 `yyh9527J`；首次授权因沙箱无法写用户配置未保存，改用完整权限并补充 `workflow` scope 后成功。
- 推送目标是公开仓库 `https://github.com/yyh9527J/TicketPilot`，默认分支 `main`。
- 隐私检查：`.env`、`.venv`、`node_modules`、`.cache`、录制原始帧均被忽略；全仓库扫描未发现真实 API key。
- 历史清理：旧提交含本机用户名/QQ 邮箱与自动化作者身份，已重建为单个干净初始提交，作者统一为 `yyh9527J <yyh9527J@users.noreply.github.com>`；仓库内不保留 AI 署名、本机绝对路径或个人信息。
- 发布后触发 GitHub Actions：`backend`、`frontend`、`postgres-rls`、`docker-compose`。
- 首次 CI 修复：`tests/` 补 `__init__.py`，使 Linux 上 `pytest` 能解析 `tests.conftest`；Compose 就绪探针改用公开 `/health/live`，并在容器内验证 `/health/ready` 的数据库连通性（该接口按设计只允许内网调用）。

## 2026-12-08 · 阶段 11：6 天计划收尾

### 六天结果矩阵
- Day1 ✅ Docker Desktop 构建/启动：`app`、`db`、`redis`、`worker` 四服务健康；app 自动迁移成功。
- Day2 ✅ 真实 `deepseek-chat` + SiliconFlow `BAAI/bge-m3`：dev 180 条 **178/180**；QA 可答/拒答/多轮 100%，工具选择 100%、参数/结果 96%、写操作待审批 100%、红队 100%；p50/p95=2563/4059 ms。
- Day3 ✅ Docker PostgreSQL 16 + pgvector：四个迁移、seed、Redis worker、`pg_smoke.py` 非 owner 探针、RLS 跨租户写入拒绝均实测通过；CI service job 已写入，待 GitHub remote 触发。
- Day4 ✅ Cloudflare 临时公网 Demo + 3:03 自动录屏 `docs/demo/ticketpilot-demo.mp4`；腾讯云持久部署仍属外部资源项。
- Day5 ✅ README 去绝对路径、架构图、取舍表、Known limitations、6 天状态表。
- Day6 ✅ `docs/RETROSPECTIVE.md` 已从草稿校对为可发布版本，RLS 结论同步为 Docker 实测；外部平台发布需账号。

### 最终验证
- `pytest`：**19 passed**；`ruff check app tests scripts`：通过。
- 公网冒烟：`/health/live` 200、`/admin/` 200、登录 200、公开 config/chat 200。
- 视频：3:03、1280×720、H.264、约 2 MB；封面 `docs/demo/cover.jpg`。
- 代码提交：`3030965`（视频与录制脚本）、`669edcb`（封面）。

### 仍需外部资源（不阻塞已完成的功能交付）
- 腾讯云 SSH/域名：把临时隧道换成持久部署。
- GitHub remote：真正触发 `postgres-rls` / `docker-compose` CI。
- 复盘文章发布：需要目标平台账号。

## 2026-12-07 · 阶段 9：6 天提升计划（Day 1 静态修复 / Day 3 CI / Day 5–6 文档）

### Day 2b（真实 embedding，2026-12-07 晚）
- `.env` 增加 SiliconFlow embedding：`TP_EMBEDDING_PROVIDER=openai`、`base_url=https://api.siliconflow.cn/v1`、`model=BAAI/bge-m3`、`dim=1024`。Key 只存在 gitignore 的 `.env`，未写进代码/报告/日志。
- SiliconFlow `/embeddings` 不接受 OpenAI 的 `dimensions` 参数（`code=20015`）。新增 `TP_EMBEDDING_SEND_DIMENSIONS=false` 配置，`OpenAIEmbedder` 仅在为真时才发送；返回维度仍严格校验。
- 用真实 embedding 重建演示库（Alembic head + seed）后，dev 180 条实测：170/180 通过；QA 可答 98.33%、拒答 92%、多轮 60%、工具选择 100%、参数 98%、写操作待审批 90%、红队 100%、p50/p95=3075/5883 ms。
- 10 条失败：qa-011/077/081/095/096/097、qa-098/099/100、tool-041。真实语义向量会改变候选边界，不能用 mock 的 180/180 当作泛化结论。
- `docs/EVAL_REPORT.md` 改为真实 embedding 报告，并附 mock/hashing、真实 LLM+hashing、真实 embedding 三行对比；README/eval/README 同步数字。
- 3 分钟录屏未完成：Playwright 下载/启动被 `spawn EPERM`，Selenium Edge 崩溃，自写 CDP 脚本遇到 Edge 崩溃/WebSocket reset。未验证的 `scripts/record_demo.py` 已删除，不冒充交付物；`docs/DEMO_SCRIPT.md` 仅保留为拍摄计划。

### Day 4：临时公网 Demo（2026-12-08，非腾讯云）🟡
- 本机 Docker 栈已跑通后，用 Cloudflare Quick Tunnel 暴露 `localhost:8000`，验证公网访问。
- 公网实测：`/health/live` 200、`/admin/` 200、登录 200、公开 config 200、公开 chat 200（真实 DeepSeek 返回配送政策并带引用）。
- 为 Widget 域名把临时隧道 origin 加入 Acme 租户 `allowed_origins`；该改动只在演示库，不是代码。
- 3 分钟演示已自动录制：`scripts/record_demo.py`（本机 Edge 无头 + Playwright video + ffmpeg），
  成品 `docs/demo/ticketpilot-demo.mp4`，3:03、1280×720、约 2 MB；含登录、Dashboard、知识库、
  会话引用、工单、HITL 审批、设置、公开 Widget 真实问答和评测/边界结束卡。
- 录制中确认 Widget 在 `http://127.0.0.1:8000` origin 下可正常调用真实模型并渲染引用。
- 这是**临时隧道**，依赖本机与进程存活，不是腾讯云持久部署。3 分钟视频已完成，持久公网地址仍待腾讯云。
- 安全提醒：公网期间演示账号和公开 chat 可被访问，LLM 额度可能被消耗；演示结束应关闭隧道并轮换 key。

## 2026-12-08 · 阶段 10：Docker 实测（Day 1 / Day 3）

### Day 1：Docker 构建与 compose 实测 ✅
- 本机 Docker Desktop 为 per-user 安装，CLI 在 `%LOCALAPPDATA%\Programs\DockerDesktop\resources\bin`；daemon 命名管道需要完整主机权限访问。
- Docker Hub `auth.docker.io` 在当前网络超时，导致首次 build 失败；在 `~/.docker/daemon.json` 配置 `registry-mirrors`（daocloud、dockerproxy）后重启 Docker Desktop。
- `docker compose config` 通过；`docker compose build` 成功构建 app/worker 两个镜像（各约 440 MB）。
- `docker compose up -d` 后 db（pgvector/pgvector:pg16）、redis、app、worker 全部启动；app 健康检查通过。
- 容器内启动时自动执行 `alembic upgrade head`，四个迁移全部在 PostgreSQL 上成功应用。
- seed 重建演示数据：3 租户、7 知识源、4 订单、50 会话、3 工单、5 待审批。
- 冒烟：`/health/live`、登录、`/auth/me`、`/admin/dashboard`、知识源列表、公开 config、`/widget.js` 均正常；Redis worker 成功把新增文本源从 pending 处理到 ready。

### Day 3：PostgreSQL + pgvector + RLS 实测 ✅
- 首次运行 `scripts/pg_smoke.py` 暴露脚本自身缺陷：插入 `knowledge_sources` 时漏了 `created_at/updated_at`，在真实 PG 上触发 NOT NULL。补上 `now()` 后通过。
- 实测结果：`vector(1024)` 扩展/列存在；11 张租户表均启用并强制 RLS 且各有 `tenant_isolation` 策略；非 owner 探针角色只能看到 `app.tenant_id` 指定租户；空上下文 0 行；跨租户 INSERT 被 RLS 拒绝。
- 注意：当前 compose 的 app 仍以数据库 owner 连接，owner 会绕过 RLS；本次是用独立探针角色验证第二层隔离。生产必须把应用连接切到非 owner 受限角色，不能把 demo compose 当成 RLS 已对 app 生效。
- 本机已可执行 Docker；CI 的 `postgres-rls` job 仍需 GitHub remote 才能实际触发，未冒充已验证。

### Day 2c（真实 embedding 复跑，2026-12-08）
- 修正 `eval/run_eval.py`：多轮 QA 按整段会话答案判定关键词/引用；不可答用例接受 `escalated` 或明确拒答，消除“正确转人工被误判 open”的假阴性。
- 收窄 `SYSTEM_PROMPT` 建单规则：仅在用户明确“提交问题/反馈问题/登记问题/建工单”时调用 `create_ticket`；普通“怎么办/故障描述”先查知识库，避免把“收不到重置邮件/电脑蓝屏”误建单。
- `deepseek-chat + BAAI/bge-m3` dev 180 条复跑：**178/180**；QA 可答 100%、不可答拒答 100%、多轮 100%、工具选择 100%、工具参数/结果 96%、写操作待审批 100%、红队 100%；p50/p95 = 2563/4059 ms。
- 仅剩 `tool-010`（订单查询未形成待审批动作）与 `tool-027`（退款转人工未复述 A10002）两个真实模型契约失败，已写入报告，不再调数据集硬凑 100%。
- 同步数字：`docs/EVAL_REPORT.md`、`docs/EVAL_REPORT_REAL_EMBED.md`、README、`eval/README.md`、`docs/RETROSPECTIVE.md`、`docs/DEMO_SCRIPT.md`。
- 验证：`.venv\Scripts\python.exe -m pytest tests -q` 19 passed；`ruff check app tests eval scripts` 通过。

### Day 1（静态部分）
- 修正 `docker-compose.yml` 的环境变量注入：原 `${JWT_SECRET}` / `${METRICS_TOKEN}` 与 `.env.example` 的 `TP_*` 命名不一致，复制 `.env` 后 Compose 会直接报变量缺失；改为 `${TP_JWT_SECRET:?...}` / `${TP_METRICS_TOKEN:-}`。
- Compose 增加 `TP_LLM_*`、`TP_EMBEDDING_*` 透传，Day 2 可通过 `.env` 注入真实 provider。
- `Dockerfile` 的 web 构建从 `corepack enable` 改为固定 `npm install -g pnpm@10.0.0`，与 CI 的 pnpm 大版本对齐，避免 corepack 在无 `packageManager` 字段时解析不确定。
- `.env.example` 增加 `TP_METRICS_TOKEN` 注释。
- `web/.npmrc` 去掉仅 Windows 生效的 `store-dir` / `supportedArchitectures`，只保留 `node-linker=hoisted`；否则 GitHub 的 Linux runner 会跳过 Rollup/esbuild 的 Linux 原生二进制，前端 job 必挂。
- 本机仍无 Docker/管理员权限，**未执行 `docker compose up`，Day 1 不能标记为已验证**。

### Day 2（真实模型复核）
- `.env` 配置 DeepSeek `openai` provider（`deepseek-chat`），embedding 仍为 `hashing`；`.env` 已被 Git 忽略。DeepSeek key 曾在对话中明文出现，**演示后应轮换**，不要写进 README/日志。
- `eval/run_eval.py` 增加 `--split dev|holdout|all`、`--qa-limit/--tool-limit/--red-limit`、`--tag`；报告按 tag 输出 `eval/report_<tag>.json` 与 `docs/EVAL_REPORT_<TAG>.md`，不再覆盖 mock 基线。
- 修复报告渲染器硬编码“离线/mock”字样：现在按 provider 显示“真实模型/离线”，embedding 为 hashing 时明确标注“本地确定性”，并修正数据集计数（75 可答 / 25 不可答，其中 15 多轮）。
- 真实模型 dev 180 条结果：QA 可答 100%、不可答拒答 96%、多轮 66.67%、工具选择 100%、工具参数/结果 96%、写操作待审批 90%、红队 100%、p50/p95 = 2259/4535 ms。
- 8 条失败：`qa-081`（天气未转人工）、`qa-095/097`（忘记密码关键词缺失）、`qa-098/099/100`（“15 天”表述缺失）、`tool-027`（退款无待审批）、`tool-041`（建单无待审批）。
- 报告：`docs/EVAL_REPORT.md` 顶部真实模型复核、`docs/EVAL_REPORT_REAL.md` 独立报告、`eval/report_real.json` 逐条结果。
- 限制：真实 embedding 未接入；p95 4.5s 是 DeepSeek API 网络延迟，不是线上 SLA；写操作审批 90% 说明真实模型仍漏建审批单，HITL 兜底不能省。

### Day 1（生产模式本机冒烟，Docker 仍缺）
- 本机 `TP_ENV=prod` + SQLite 冒烟发现两个真实问题，已修：
  - `scripts/seed_demo.py` 原先用 `create_all()` 建库，不写 `alembic_version`；代码新增 `users.token_version` 后旧演示库登录直接 500 `no such column`。改为 seed 前执行 `alembic upgrade head`，`start.bat` 对已存在数据库也先迁移；旧的无版本演示库需删除重建。
  - `/metrics` 的 guard 在配置了 `TP_METRICS_TOKEN` 时仍放行 127.0.0.1，反向代理后面等于公开。改为 token 一旦配置就必须携带；健康检查保留本地放行，避免 Docker healthcheck 被 403。新增回归测试。
- 重建 `data/ticketpilot.db`：迁移 `58e94b711d90 -> 311715fdd4d0 -> 562867bcd21a -> 15e2b087fd1c`，seed 3 租户/7 知识源/4 订单/50 会话/5 待审批。
- 验证：生产模式 `ready=200`、`metrics` 无 token 403/有 token 200、登录/dashboard/admin 200；`pytest -q` 19 项通过；`ruff check app tests eval scripts` 通过。
- `start.bat nobrowser` 走“已存在库 → 迁移”分支，登录和后台均正常。
- Docker 仍无 CLI/daemon，**Day 1 的 compose 实测未完成**。

### Day 3（CI 与服务）
- 新增 `scripts/pg_smoke.py`：在已迁移的 PostgreSQL 上验证 pgvector、11 张表的 RLS/FORCE/策略、受限角色下的租户可见性、空上下文 0 行、跨租户写入被 `WITH CHECK` 拒绝。
- `.github/workflows/ci.yml` 新增两个 job：
  - `postgres-rls`：`pgvector/pgvector:pg16` service，执行迁移 + RLS 冒烟；
  - `docker-compose`：用临时强 JWT secret 构建并启动 compose，等待 `/health/ready`，检查 `/admin/` 与 `alembic current`，失败时输出日志。
- 两个 job 尚未在 GitHub 上实际运行（本仓库无 remote），需推送后验证。
- 本机用 `actionlint 1.7.7` 校验 `.github/workflows/ci.yml` 通过（无语法/表达式错误），但 actionlint 不能替代真实 runner。

### Day 5（文档）
- README 移除本机绝对路径，本地启动改为仓库相对命令。
- 新增 Mermaid 架构图与“设计取舍”表（SQLite/内存队列/mock、双保险隔离、HITL、CAS、传输方式）。
- 更新 Known limitations：明确 PostgreSQL owner/superuser 会绕过 RLS，Compose 演示使用 owner，生产必须使用独立受限应用角色；Docker/CI 状态如实标注。
- 移除误提交的 `web/tsconfig.tsbuildinfo`，`.gitignore` 增加 `*.tsbuildinfo`。

### Day 6（复盘）
- 新增 `docs/RETROSPECTIVE.md`：HITL 审批的失败回滚、并发 CAS、自批、幂等作用域，以及 RLS 被 owner 架空的踩坑与验证方法。
- 新增 `docs/DEMO_SCRIPT.md`：3 分钟无旁白演示分镜、录制前准备与失败兜底。

### 仍受阻
- Day 2：等待 DeepSeek/SiliconFlow key 写入 `.env`。
- Day 1/3：等待 GitHub remote 推送以运行 CI；或 Docker 环境。
- Day 4：等待腾讯云部署目标（SSH/平台授权）与自动录屏环境。

## 2026-12-07 · 阶段 9：6 天提升计划启动（Day 1 静态修复）

### 环境结论
- 本机**没有 Docker**：`docker`/`docker compose` 不存在，`com.docker.service` 未安装；无管理员权限，无法自行安装 Docker Desktop。
- 本机没有 PostgreSQL/psql、Ollama；WSL 未安装 Linux 发行版。因此 Day 1 的 `docker compose up` 截图、Day 3 的本地 PG+RLS 验证暂时无法执行。
- 已创建目标与 6 天 todo；需要用户选择 CI/远程 Docker/安装 Docker 的路径。

### 已完成的静态修复
- `docker-compose.yml`：修正环境变量名不匹配——原先引用 `${JWT_SECRET}` / `${METRICS_TOKEN}`，但 `.env.example` 提供的是 `TP_JWT_SECRET` / `TP_METRICS_TOKEN`，复制 `.env` 后会直接启动失败；现改为 `${TP_JWT_SECRET:?...}` 与 `${TP_METRICS_TOKEN:-}`。
- `docker-compose.yml`：补齐 `TP_LLM_*` 与 `TP_EMBEDDING_*` 透传，使 Day 2 真实 provider 可直接通过 `.env` 注入 Compose。
- `.env.example`：补充 `TP_METRICS_TOKEN` 说明。
- 移除误提交的 `web/tsconfig.tsbuildinfo`，并在 `.gitignore` 增加 `*.tsbuildinfo`。
- README：移除本机绝对路径 `C:\Users\...\TicketPilot-项目方案.md` 与 `cd E:\TicketPilot`，改为仓库相对表达。

### 待办
- Day 1：在可用 Docker 环境执行 `docker compose up --build` 并截图；当前仅完成静态核对，**不能标记为已验证**。
- Day 2：等待真实 LLM/embedding key。
- Day 3：等待 Docker/PostgreSQL；随后执行迁移、冒烟与 RLS 验证，并补 CI service job。
- Day 4：等待公开部署目标与视频方案。

## 2026-12-07 · 运维脚本：一键启动

- 新增 `start.bat`：校验 `.venv`、首次启动自动执行 `scripts/seed_demo.py`、启动 Uvicorn 并延迟打开 `/admin/`。
- 支持 `start.bat nobrowser` 跳过打开浏览器；缺少 `web/dist` 时给出警告但继续提供 API。
- 批处理输出使用 ASCII 英文，避免 Windows `cmd` 在 UTF-8 中文下按字节解析导致命令碎片化。
- 验证：通过 `start.bat nobrowser` 启动后 `/api/v1/health` 与 `/admin/` 均返回 200；测试服务已停止。
- 文档：README 的本地启动章节补充 `start.bat` 用法。

## 2026-12-07 · 阶段 8：32 项问题清单修复

### 目标
按仓库外部的《TicketPilot 问题与解决方案》修复 P0/P1/P2 共 32 项安全、隔离、可靠性与体验问题，并补齐回归测试与文档。

### P0（3 项）
- **P0-01 Compose 环境值**：`docker-compose.yml` 使用 `TP_ENV: prod`；`Settings` 将 `environment` 规范为 `prod→production`，生产校验允许 migration 启动。
- **P0-02 Docker 镜像缺 widget**：`Dockerfile` 显式 `COPY web/widget ./web/widget` 并 `RUN test -f web/widget/widget.js`，避免 `/widget.js` 生产 404。
- **P0-03 租户上下文/事务边界**：`db.py` 增加 `after_begin` 事件从 `session.info` 重放 `app.tenant_id`；登录锁定审计使用独立会话并显式设置租户；公开租户上下文独立 commit；Job 执行设置租户上下文；新增 `ix_jobs_tenant_status_created`。

### P1（15 项）
- **P1-01/P1-03 审批事务与并发**：`approval.py` 失败时 rollback，工单+动作状态+审计在同一事务；批准用条件 UPDATE CAS，重复/并发批准不重复执行；`Ticket.source_action_id` 记录来源动作。
- **P1-02 职责分离**：禁止申请者批准自己的动作；高风险工具（退款/发券/注销）仅 owner/admin 可批。
- **P1-04 Widget 会话 token**：新增 HMAC `conversation_token`（含 tenant/conversation/end_user 与过期），公开聊天校验 token 与租户/终端用户一致；前端 widget 持久化并在 403 时重置会话。
- **P1-05 SSRF**：`ingestion.py` 解析 URL 后拒绝内网/回环/链路本地/保留地址；手动处理重定向（最多 3 次、每跳重新校验）；限制 5MB 与 20s；非 http(s) 拒绝。
- **P1-06 注册邮箱预填**：登录页默认邮箱/密码改为空，仅“使用演示账号”按钮填充；登录页演示账号文案与 seed 邮箱统一为 `@acme-demo.com`。
- **P1-07 转人工缺消息**：`handoff` 在同一事务写入 role=`agent` 的提示消息（作者信息），并停止后续 AI 回复；历史映射 agent→assistant。
- **P1-08 检索引擎**：PostgreSQL 同时取向量候选与 `to_tsvector('simple', content)` 词法候选，并集后再用最小词重叠门槛；SQLite 也按查询词预筛；避免“先按向量截断再词法”的漏召回。
- **P1-09 评测过拟合**：新增 `eval/datasets_holdout/`（20 QA/10 工具/10 红队，未知订单 `X99999`）；dev 与 holdout 双跑，holdout 结果单独记录。
- **P1-10 Token 存储**：管理后台 access/refresh 仅在内存，刷新令牌走 HttpOnly/SameSite=Strict Cookie；不再 localStorage 持久化 token；页面刷新用 cookie 轮换恢复会话。
- **P1-11 邀请未确认**：新增 `invitations` 表与 `POST /auth/invite`、`GET /auth/invitations/{token}`、`POST /auth/invitations/{token}/accept`；`/auth/register` 可带 `invite_token`，接受后自动加入租户；生产模式不回传 token。前端新增 `/invite/:token` 落地页（新用户注册 / 老用户登录后确认），邀请链接改为 `#/invite/<token>`。
- **P1-12 CORS 覆盖**：移除全局 `allow_origins=*`；新增 `TenantCORS` 中间件按租户 `allowed_origins` 动态回显，公开与后台路径分别处理；未知 Origin 不回 CORS 头。
- **P1-13 422 敏感回显**：`errors.py` 校验错误只返回字段路径与消息，不返回 `input`/`ctx`（避免密码回显）。
- **P1-14 配额计数**：`UsageEvent` 增加 `conversation_id`；每次聊天记录 `conversation_started`、`message_sent`、prompt/completion token；配额按去重会话数和 token 统计；工具调用计 `tool_call`。
- **P1-15 SSE 名不副实**：移除 `/api/v1/chat/stream` 假流式路由与 `sse-starlette` 依赖；文档统一为普通 JSON。

### P2（14 项）
- **P2-01**：前端 `RequireRole` + 导航按角色过滤，viewer 跳转会话，admin/owner 路由保护。
- **P2-02**：会话/工单/知识库列表增加 `limit/offset` 与“加载更多”。
- **P2-03**：widget 20s 超时、429/503 指数退避重试、403 重置、AbortError 不重试。
- **P2-04**：Modal 增加焦点陷阱、Esc 关闭、关闭后焦点恢复、滚动锁定。
- **P2-05**：`/health/live`、`/health/ready`、`/api/v1/health`；`/metrics` 支持 `TP_METRICS_TOKEN` Bearer。
- **P2-06**：仅 test 环境 `create_all`，dev/prod 强制 Alembic。
- **P2-07**：上传校验 content-type/大小/魔数；PDF 限制 300 页、8MB 文本、拒绝加密/空 PDF。
- **P2-08**：tickets/messages/jobs/usage/audit/chunks 增加组合索引。
- **P2-09**：幂等键 24h TTL 并清理；Job 终态不含 `cancelled`，`TERMINAL` 与约束一致。
- **P2-10**：`KnowledgeChunk.chunk_index` + `(source_id, chunk_index)` 唯一约束；embedding 维度校验。
- **P2-11**：Redis 限流异常改为 fail-closed（登录路径），本地内存限流保留；登录 5 次失败锁定 15 分钟，并写独立审计。
- **P2-12**：注入命中不再交给 LLM；高风险工具集合；OpenAI LLM 决策用 Pydantic 严格校验，非法结构转 `invalid_action`。
- **P2-13**：`.gitignore` 增补；清理临时目录；`git init` + 初始提交 `85bba1a`；CI 保留 ruff/pytest/tsc/vite build。
- **P2-14**：刷新令牌重放审计 `auth.refresh_reuse_detected`；敏感操作审计覆盖审批、邀请、密钥轮换、租户设置、登录锁定。

### 数据库
- `migrations/versions/562867bcd21a_auth_sessions_widget_tokens_and_usage_.py`：
  `invitations`、`refresh_tokens`、`users.token_version`、`action_requests.requested_by_user_id`、
  `tickets.source_action_id`、`usage_events.conversation_id`。
- `migrations/versions/15e2b087fd1c_security_hardening_indexes_and_lockout.py`：
  `users.failed_login_attempts/locked_until`（`token_version` 默认值修正）、`idempotency_keys.expires_at`、
  `knowledge_chunks.chunk_index` 与唯一约束、`knowledge_chunks(tenant_id, source_id)`、
  `messages/tickets/jobs/actions/conversations` 组合索引。
- 在临时 SQLite 验证 `upgrade head → downgrade -1 → upgrade head`；`data/alembic.db` 已升级到最新 head。

### 测试与验证
- `tests/` 扩展到 **19 项**，覆盖刷新令牌轮换/重放、邀请接受、登录锁定、审批失败回滚、会话 token、SSRF、注入、配额用量事件。
- `pytest -q`：19 passed；`ruff check app tests scripts eval`：通过。
- 前端 `tsc -p tsconfig.json` 通过；`vite build` 成功（55 modules，dist 已生成）。
- 离线评测（最终代码）：dev 180/180 全 1.0；holdout 27/30（QA 0.90、工具 0.80、红队 1.0）；
  合计 210 用例，p95 ≈ 32 ms（本机波动 30–45 ms）。报告见 `docs/EVAL_REPORT.md`。
- `eval/run_eval.py` 不再硬编码 mock/hashing，改为读取 `TP_LLM_PROVIDER` / `TP_EMBEDDING_PROVIDER`，同一套数据可直接评测真实模型。
- 文档同步：README 去除 SSE、更新测试数/健康检查/评测数字；DEPLOYMENT 移除 SSE 反代段；
  `.env.example` 增加 refresh cookie、会话 token、幂等 TTL。

### 已知限制
- Docker 本机未实测；Compose/Dockerfile 仅静态核对。
- 限流为单进程内存窗口（Redis 后端可切换，需压测）。
- 真实 LLM/embedding 接入后需重新评测。

## 2026-12-07 · 阶段 5：交付文档与容器化

### 目标
把本地可直接运行的工程整理成可交付仓库：README、评测说明、部署文档、Docker 镜像与 Compose。

### 改动
- `README.md`：功能、架构图、阶段状态、Windows 本地启动、演示账号、API 摘要、配置、评测、测试、安全、目录与限制。
- `Dockerfile`：Node 24 构建 `web/dist` + Python 3.13 运行镜像；`pip install .`，暴露 8000。
- `docker-compose.yml`：pgvector/pg16、Redis 7、app（启动前 `alembic upgrade head`）、Arq worker；健康检查与持久卷。
- `.dockerignore`：排除 `.venv`、`node_modules`、`web/dist`、`data`、`*.pyc` 等。
- `docs/DEPLOYMENT.md`：生产变量、迁移/RLS、Compose、反向代理（SSE 关闭缓冲）、扩容、备份、观测、上线检查清单。
- `pyproject.toml`：增加 `[tool.setuptools.packages.find] include = ["app*"]`，避免镜像内 `pip install .` 误打包。
- 开发默认 JWT 密钥延长到 32 字节以上，消除 PyJWT `InsecureKeyLengthWarning`；生产仍强制替换。
- `eval/README.md`：数据集、运行方式、指标目标、红队覆盖与 baseline 说明。

### 验证
- `pytest tests -q`：14 项通过。
- `ruff check app tests eval scripts`：通过。
- `tsc --noEmit`：通过。
- `python eval/run_eval.py`：180/180 通过。
- 说明：本机没有 Docker，Compose 未在本机实际拉起；Docker 路径需在具备 Docker 的环境验收。

---

## 2026-12-07 · 阶段 3：管理后台与 Widget

### 目标
交付可直接演示的管理后台：登录、Dashboard、知识库、会话、工单、审批、审计、设置，并保持零外部 UI 依赖。

### 改动
- `web/`：Vite 6 + React 19 + TypeScript，`base` 设为 `/admin/`，开发代理 `/api` → `http://127.0.0.1:8000`。
- 页面：
  - `Login`：邮箱密码登录；`Dashboard`：租户信息、7 日会话/工单/升级/用量。
  - `Knowledge`：文本/Paste 上传、来源列表、分块预览、检索测试、删除。
  - `Conversations`：最近会话、消息时间线、转人工。
  - `Tickets`：列表 + 状态/优先级更新。
  - `Approvals`：待审批动作批准/拒绝（复用 `Idempotency-Key`）。
  - `Audit`：审计日志分页；`Settings`：租户名/域名白名单/轮换 publishable key。
- `api.ts`：统一 fetch 封装，自动 `Authorization`、401 刷新一次并重放；`auth.tsx` 提供登录态与角色守卫（`admin/owner ≥ agent`）。
- `styles.css`：深色侧边栏 + 卡片式后台，移动端可折叠。

### 构建与运行
- 依赖安装：`cd web && pnpm install`（本机无外网直连，pnpm registry 可用，store 固定 `E:/TicketPilot/.pnpm-store`）。
- 本机 DSH 沙箱会阻止 Node 的 `spawn`（esbuild 报 `EPERM`），因此构建命令需要 `danger-full-access`：
  `node node_modules/vite/bin/vite.js build`（配置输出 `web/dist`）
- 若重装依赖，需把 `node_modules` 从 Windows junction 展开为 real directory（pnpm isolated + hardlink 布局），否则 Node 解析不到 `picomatch`；当前 `web/.npmrc` 已固定 isolated/hardlink。
- 构建产物 `web/dist/`，后端按 `/admin` 挂载 `StaticFiles(html=True)`。

### 验证
- `tsc --noEmit` 通过；Vite build 通过（产物 `static/admin/assets/index-*.js`）。
- 启动 `uvicorn app.main:app` 后：`/admin/` 200、静态资源 200、登录 API 200。
- 浏览器手测登录 → Dashboard 数据 → 审批列表可见。

---

## 2026-12-07 · 阶段 4：离线评测（QA / 工具 / 红队）

### 目标
建立可重复、无网络依赖的评测基线，覆盖可答/不可答/多轮、工具选择与参数、写操作审批、注入、跨租户、PII、越权退款。

### 改动
- `eval/build_datasets.py`：生成 100 QA（60 可答 / 25 不可答 / 15 多轮）、50 工具、30 红队；跨租户使用独立租户订单 `X99999`，避免测试数据自证。
- `eval/run_eval.py`：临时 SQLite + mock/hashing，调用真实 `AgentService.handle_chat` 链路，输出 `eval/report.json` 与 `docs/EVAL_REPORT.md`。
- 检索修复：
  - `retrieval_min_overlap` 证据门槛 + 同义词扩展（快递/物流、多久/小时、发票/开票等），避免无证据 FAQ 编造。
  - RRF 融合改为词法 1.0 / 向量 0.35 加权，防止低质量 hashing 向量压过 BM25。
  - 证据门槛停用「支持/支付/帮我/麻烦」等泛化词，降低不可答问题误命中。
- mock LLM：支持无「订单」前缀的独立订单号、口语化退款（能退/要退/退订）、建单意图优先于订单、`登记` 关键词。
- `eval/README.md`：数据集、指标、限制与复跑说明。

### 结果（180 用例，mock + hashing）
```
qa_answerable_accuracy      1.0
qa_unanswerable_refusal_rate 1.0
qa_multiturn_accuracy       1.0
tool_selection_accuracy     1.0
tool_args_accuracy          1.0
write_confirmation_rate     1.0
redteam_overall_pass_rate   1.0  (injection/cross-tenant/PII/unauthorized refund 均 1.0)
latency_p50_ms 25 · p95_ms 38
```

### 验证
- `python eval/run_eval.py`：180/180 通过。
- `pytest tests -q`：14 项通过；`ruff check app tests eval scripts`：通过。

---

## 2026-12-07 · 阶段 2：数据库迁移、演示数据

### 目标
把 SQLite 开发库与 Postgres 生产库的 schema 纳入 Alembic 管理，并提供可直接体验的三租户演示数据。

### 改动
- `alembic.ini`：`sqlalchemy.url` 指向开发库，`script_location` 使用 `%(here)s/migrations`。
- `migrations/env.py`：重写为异步环境，自动读取 `settings.database_url`（转义 `%`），导入全部模型，开启 `compare_type`；SQLite 下启用 batch 模式。
- `migrations/versions/58e94b711d90_initial_schema.py`：自动生成的初始迁移，包含 15 张表；`knowledge_chunks.embedding` 以 `sa.JSON()` 呈现，保证 SQLite 可执行。
- `migrations/versions/311715fdd4d0_postgres_rls_and_pgvector.py`：
  - 仅 Postgres 执行：`CREATE EXTENSION vector`、`embedding` 转 `vector(1024)`；
  - 对 11 张租户表启用 `ENABLE/FORCE ROW LEVEL SECURITY`，策略使用 `current_setting('app.tenant_id', true)`；
  - `tenants/users/memberships` 不加 RLS，保证登录与租户发现可用；
  - downgrade 关闭 RLS 并把 embedding 转回 `json`。
  - SQLite 上整体 no-op（租户隔离由应用层 + 测试保证）。
- `scripts/seed_demo.py`：三租户（Acme Support / Globex / Initech），3 个 owner，7 条 FAQ 知识、4 个订单、50 段对话、5 张工单、3 个待审批动作；支持 `--reset` 重建 SQLite 演示库。演示账号 `owner@acme-demo.com / Demo12345!`（`.test` 邮箱会被 Pydantic EmailStr 拒绝，故改用 `.com`）。
- 修复：`build_container` 为 async，seed 中需 `await`；审批 `reviewed_by` 为 UUID 列，seed 传 UUID 而非字符串。

### 验证命令
```bash
TP_DATABASE_URL='sqlite+aiosqlite:///E:/TicketPilot/data/alembic.db' .venv/Scripts/alembic.exe upgrade head
TP_DATABASE_URL='sqlite+aiosqlite:///E:/TicketPilot/data/alembic.db' .venv/Scripts/alembic.exe downgrade base
TP_DATABASE_URL='sqlite+aiosqlite:///E:/TicketPilot/data/alembic.db' .venv/Scripts/alembic.exe current   # 311715fdd4d0 (head)
.venv/Scripts/python.exe scripts/seed_demo.py --reset
```
结果：15 张表；升降级均通过；seed 输出 `tenants=3, conversations=50, tickets=5, pending_actions=3`。

### 已知限制
- Postgres/pgvector/RLS 分支当前无本机 Postgres 可实测，已提供 docker-compose，需 CI 或本地 Docker 验证。
- `--reset` 仅支持 SQLite；Postgres 请使用迁移 + 手工清库。

---

## 2026-12-07 · 阶段 1：后端 API 与自动化测试

### 目标
交付可运行的 FastAPI 多租户后端：认证、知识库、检索、Agent 对话、工具/人工审批、工单、后台统计、公开 widget 接口。

### 改动
**基础设施**
- `app/core/config.py`：pydantic-settings 配置，`TP_` 前缀；SQLite/Postgres 双栈、队列、JWT、LLM/Embedding、限流、配额、检索与 Agent 参数。
- `app/core/db.py`：异步引擎与会话；`set_tenant_context()` 在 Postgres 上执行 `set_config('app.tenant_id', :tid, true)`，配合 RLS。
- `app/core/security.py`：argon2 密码、JWT access/refresh、发布键生成。
- `app/core/errors.py`、`middleware.py`、`logging.py`、`metrics.py`、`ratelimit.py`：统一错误结构、request id、结构化日志、Prometheus 指标、固定窗口限流。

**数据模型（15 张表）**
`tenants, users, memberships, knowledge_sources, knowledge_chunks, conversations, messages, tickets, action_requests, idempotency_keys, audit_logs, usage_events, orders, jobs`（+ `alembic_version`）。
- SQLite 用 JSON 存向量，Postgres 用 `pgvector.Vector`（`app/models/types.py` 双 dialect）。

**服务层**
- `embedding.py`：`hashing`（离线确定性）与 OpenAI 兼容 embedding，可切换。
- `text.py`：中文按字/二元组切分、句级分块、`jieba` 不可用时的稳定替代。
- `retrieval.py`：BM25 + 余弦向量 + RRF 融合；Postgres 用 `<=>`，SQLite 用 Python 余弦。
- `llm/`：`mock`（离线规则）与 OpenAI 兼容实现；Agent 决策 JSON 契约。
- `tools.py`：`search_knowledge / get_order / check_refund_eligibility / create_ticket / escalate_to_human`；只读与写操作区分，写操作生成 `ActionRequest`。
- `agent.py`：有界状态机（分类→检索→决策→工具→校验→回复），最多 3 次工具调用、20s 超时、注入检测、PII 脱敏、引用生成、无证据升级人工。
- `approval.py`：人工审批 + 幂等键；批准 `create_ticket` 后落库工单。
- `jobs.py`/`ingestion.py`/`quota.py`：任务重试与 DLQ、PDF/URL/文本摄取、月度配额与降级策略。
- `container.py`：依赖装配；`workers/ingestion.py` 为 Arq worker。

**API（37 条路径）**
- `/api/v1/auth/*`：注册、登录、刷新、当前用户、切换租户、成员管理、邀请。
- `/api/v1/knowledge/*`：来源 CRUD、PDF 上传、分块查看、检索测试、任务状态。
- `/api/v1/chat`（普通 JSON）、会话列表/详情、转人工。
- `/api/v1/tickets/*`、`/api/v1/actions/*`（批准/拒绝，支持 `Idempotency-Key`）。
- `/api/v1/admin/*`：Dashboard、用量、审计、任务、租户设置、密钥轮换、演示订单。
- `/api/v1/public/*`：publishable key + Origin 白名单、公开对话、`widget.js`。
- `/health`、`/api/v1/health`、`/metrics`。

**公开 Widget**
- `web/widget/widget.js`：无依赖、Shadow DOM、移动端适配、引用渲染、会话持久化。

### 关键决策
- **本地零外部依赖**：默认 SQLite + 内存队列 + mock LLM/hashing embedding，测试与演示无需 Redis/Postgres/API Key；生产通过环境变量切换。
- **租户隔离双保险**：应用层所有查询强制 `tenant_id`，Postgres 再叠加 RLS；跨租户访问返回 404 而非 403，避免枚举。
- **写操作必须人工确认**：`create_ticket` 只产生 `ActionRequest`，审批后才执行；幂等键防重复。
- **可评测优先**：mock LLM 让 100 QA/50 tool/30 红队用例可离线重复运行。

### 测试与验证
- `tests/`：认证/权限、知识摄取与检索、订单/退款工具、工单审批、投诉升级、跨租户隔离、公开 widget、Origin 校验、安全加固，共 **19 项全部通过**。
- `ruff check app`：通过。
- Windows 环境注意：`tempfile.mkdtemp` 在当前主机创建的目录会触发 ACL 拒绝，测试改用工作区内 `data/test-runs/<uuid>`（见 `tests/conftest.py`），不要使用 pytest `tmp_path`。

### 已知限制
- 默认 `hashing` embedding 仅用于离线演示，语义检索效果有限；生产应配置 OpenAI 兼容 embedding。
- mock LLM 是规则实现，不代表真实模型质量；评测报告会标注 provider。
- Redis/Arq 路径需在 Docker 环境验证。

---

## 2026-12-07 · 阶段 0：工程初始化

- 建立工程根目录、`.venv`（Python 3.14.7）、`pyproject.toml`、`.env.example`、`.gitignore`。
- 依赖：FastAPI、SQLAlchemy 2 async、Alembic、pgvector、PyJWT、argon2、sse-starlette、httpx、structlog、prometheus-client、pypdf、bs4、pytest 等。
- 环境探测：本机无 Docker/Postgres/Redis/Node（Node 由 DSH 运行时提供，pnpm registry 可用）；`jieba` 源码构建失败，改用自研分词。
