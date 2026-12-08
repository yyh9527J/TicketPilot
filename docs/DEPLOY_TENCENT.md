# 腾讯云公开 Demo 部署清单（控制台方式）

> 目标：用最低成本把 TicketPilot 跑在腾讯云上，给招聘方一个可访问的 `/admin/` 和 `/widget.js`。
> 本文按“腾讯云控制台 + 一台轻量应用服务器”写；不使用 CLI，也不需要本机 Docker。

## 1. 选型

| 方案 | 适用 | 成本/限制 |
| --- | --- | --- |
| 轻量应用服务器 2C2G + Docker Compose | 推荐，最快 | 约几十元/月；需开放 80/443；大陆地域需备案 |
| CVM 2C4G + Docker Compose | 需要更多内存/固定 IP | 略贵；安全组配置更灵活 |
| 腾讯云托管（TKE/CloudBase） | 不想运维 | 配置复杂，demo 不划算 |

如果域名没有 ICP 备案，优先选**中国香港**或**新加坡**地域；大陆地域的 80/443 会被拦截。

## 2. 创建服务器

1. 控制台 → 轻量应用服务器 → 新建：Ubuntu 24.04 LTS，2C2G，40GB。
2. 防火墙/安全组放行：22（你的 IP）、80、443。不要对公网放 5432/6379/8000。
3. 记录公网 IP，用 SSH 登录：

```bash
ssh ubuntu@<公网IP>
```

## 3. 安装 Docker

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl git
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo tee /etc/apt/keyrings/docker.asc >/dev/null
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
sudo usermod -aG docker $USER
newgrp docker
```

## 4. 拉代码与配置

```bash
git clone <你的仓库URL> TicketPilot
cd TicketPilot
cp .env.example .env
```

编辑 `.env`（只列必须改的）：

```dotenv
TP_ENV=prod
TP_JWT_SECRET=<openssl rand -hex 32 的输出>
TP_METRICS_TOKEN=<随机串，仅监控用>
TP_LLM_PROVIDER=openai
TP_LLM_BASE_URL=https://api.deepseek.com/v1
TP_LLM_API_KEY=<DeepSeek key>
TP_LLM_MODEL=deepseek-chat
TP_EMBEDDING_PROVIDER=openai
TP_EMBEDDING_BASE_URL=https://api.siliconflow.cn/v1
TP_EMBEDDING_API_KEY=<SiliconFlow key>
TP_EMBEDDING_MODEL=BAAI/bge-m3
TP_EMBEDDING_DIM=1024
TP_PUBLIC_BASE_URL=https://<你的域名>
```

生成随机串：

```bash
openssl rand -hex 32
```

> 不要把 `.env` 提交到 Git；仓库已忽略它。demo 账号密码也建议改掉，或在演示后停服。

## 5. 起服务

```bash
docker compose up --build -d
docker compose ps
docker compose logs -f app
```

健康检查：

```bash
curl -fsS http://127.0.0.1:8000/health/live
curl -fsS http://127.0.0.1:8000/health/ready
curl -fsS -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/admin/
```

首次访问前执行迁移（compose 的 app 命令已包含 `alembic upgrade head`）：

```bash
docker compose exec app alembic current
```

## 6. 域名与 HTTPS

最省事的是用 Caddy 反代：

```bash
sudo apt-get install -y caddy
sudo tee /etc/caddy/Caddyfile >/dev/null <<'EOF'
demo.example.com {
    reverse_proxy 127.0.0.1:8000
}
EOF
sudo systemctl reload caddy
```

把域名 A 记录指向公网 IP；Caddy 会自动申请证书。然后在腾讯云防火墙放行 443。

## 7. 公网冒烟

```bash
curl -fsS https://demo.example.com/health/live
curl -fsS -o /dev/null -w "%{http_code}\n" https://demo.example.com/admin/
curl -fsS https://demo.example.com/api/v1/public/config \
  -H "X-Publishable-Key: <seed 输出的 key>"
```

浏览器打开 `/admin/`，用演示账号登录；再打开 `web/widget/demo.html` 的线上版本（需要把 API base 指到公网域名）。

## 8. Demo 安全

- `TP_METRICS_TOKEN` 必须设置；不要把 `/metrics` 暴露给公网。
- 演示账号使用只读或受限角色；演示结束停容器，避免被刷 LLM 额度。
- 设置云监控预算告警；DeepSeek/SiliconFlow 都设消费上限。
- 不要在公网保留 `.env`、`data/*.db`、`alembic.ini` 的敏感值。
- 公开 demo 只放演示租户，不接真实客户数据。

## 9. 需要你提供的信息

1. 腾讯云地域（大陆/香港/新加坡）。
2. 公网 IP、SSH 用户名与登录方式（密码或 key）。
3. 是否已有域名；没有域名可以先用 `http://IP:8000` 临时演示。
4. DeepSeek/SiliconFlow key 是否已经写入服务器 `.env`（不要把 key 发聊天）。
