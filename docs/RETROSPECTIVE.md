# 给 AI 售后系统装上刹车：HITL 审批与 RLS 的四个坑

> 已校对版本，基于 TicketPilot 的实现与 Docker/PostgreSQL 实测。发布到外部平台时，可按平台要求
> 删改内部路径与演示账号；技术结论以本仓库代码和 `scripts/pg_smoke.py` 为准。

## 为什么需要“刹车”

售后 Agent 最危险的不是答错一句话，而是**做错一件事**：自动退款、自动建单、自动改地址。大模型可以生成看起来很合理的工具调用，但它不承担资金和履约责任。因此 TicketPilot 把写操作统一收口到 `ActionRequest`：

- Agent 只能“申请”执行，不能直接执行；
- 人工在管理后台批准/拒绝；
- 批准与执行在同一事务里完成，失败则整体回滚；
- 每一步写审计与用量，支持幂等键防重复。

听上去是一个标准的状态机，真正做起来，坑集中在**事务边界、并发和权限**三处。

## 坑一：审批失败后，动作“消失”了

最早的实现是：

```python
action.status = "approved"
await execute_tool(action)
action.status = "executed"
await session.commit()
```

如果 `execute_tool` 抛异常，外层统一 `rollback()`，数据库会回到“审批前”。但用户已经在界面上点了批准，动作却重新变回 `pending`——看起来像“点了没反应”，运营会重复点。

更糟的是，如果工具已经产生外部副作用（比如支付网关已受理），数据库回滚并不能撤销外部副作用。

**修正**：把“执行失败”当成一个必须落库的终态，而不是让异常把整个事务吞掉。

- 执行失败时先 `rollback()` 释放当前事务；
- 用同一 session 重新读取动作，写 `status=failed`、`error`、`reviewed_at`；
- 再单独 `commit()`；
- 审计也独立提交，保证失败也有记录。

对应代码在 `app/services/approval.py`。这件事的教训是：**失败路径和成功路径一样重要，必须显式设计终态**。

## 坑二：两个管理员同时点“批准”

第二个坑是并发。两个标签页同时点批准，早期逻辑是“先查 pending，再改 approved”，两个请求都能查到 pending，然后都执行一次退款。

**修正**：用条件 UPDATE 做 CAS（compare-and-swap）：

```sql
UPDATE action_requests
SET status = 'approved', reviewed_by = :user, reviewed_at = now()
WHERE id = :id AND status = 'pending'
RETURNING id
```

只有拿到 `RETURNING` 的请求才能继续执行；拿不到的直接返回“已被处理”。如果再叠加客户端 `Idempotency-Key`，重复点击和网络重试都不会重复执行。

这里还有一个容易忽略的点：**幂等键的作用域**。如果把 `Idempotency-Key` 只按动作 id 存，不同用户对同一动作的重复请求会共享结果；如果只按用户存，又会把不同动作混在一起。最终用 `(tenant_id, action_id, actor_id, key)` 组合约束，既防重复，也不越权。

## 坑三：申请者批准自己的动作

权限校验最初只检查“是不是 admin”，但申请退款的人往往就是 admin。结果就是自己申请、自己批准，HITL 形同虚设。

**修正**：

- 禁止 `requested_by_user_id == reviewed_by_user_id`；
- 高风险工具（退款、发券、注销）只允许 owner/admin 批准；
- 审批记录写 `reviewed_by` 和审计，便于追责。

职责分离不是“多此一举”，而是 HITL 的核心价值：**让另一个有权限的人承担判断责任**。

## 坑四：RLS 开了，但根本没生效

多租户隔离做了两层：应用层所有查询强制 `tenant_id`，PostgreSQL 再加 RLS。迁移里对 11 张租户表执行了：

```sql
ALTER TABLE ... ENABLE ROW LEVEL SECURITY;
ALTER TABLE ... FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ... USING (
  tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
);
```

看起来没问题，但第一次用 `psql` 验证时发现：**超级用户和表 owner 会绕过 RLS**。Compose 里应用用的正是初始化超级用户，所以策略开着，实际不生效。

**修正与验证**：

- 明确生产必须使用非 owner 的受限应用角色；迁移用 owner，运行用 app role；
- 在 CI 里启动 `pgvector/pgvector:pg16`，执行迁移后创建 `NOSUPERUSER NOBYPASSRLS` 的探针角色；
- 设置 `app.tenant_id=A` 只能看到 A 的数据；
- 未设置租户上下文时看到 0 行；
- 以 A 的上下文插入 B 的数据必须被 `WITH CHECK` 拒绝。

对应脚本是 `scripts/pg_smoke.py`，CI job 是 `.github/workflows/ci.yml` 的 `postgres-rls`。

这件事的教训：**安全机制不能只验证“配置存在”，必须验证“以正确角色执行时行为正确”**。RLS 的文档写了 owner bypass，但只有实际用受限角色跑一遍，才会发现自己的部署方式把它架空了。

另一个细节是租户上下文的事务边界：`SET LOCAL app.tenant_id` 只在当前事务有效。连接池复用连接时，如果先执行了 `SET LOCAL` 再 `commit`，后续查询就丢上下文。我们在 `app/core/db.py` 用 `after_begin` 事件从 `session.info` 重放租户 id，保证每个事务开始都设置；同时登录审计、后台任务等“还没有租户上下文”的路径使用独立会话并显式设置。

## 可复用的检查清单

如果你也在做带工具调用的 Agent：

1. 写操作是否全部经过 `ActionRequest`，而不是直接执行？
2. 执行失败是否有显式终态和审计，而不是整体回滚？
3. 批准是否有 CAS/唯一约束，能否承受并发与重试？
4. 是否禁止自批？高风险操作是否提升到 owner/admin？
5. 幂等键的作用域是否同时包含租户、动作、操作者？
6. 审批、执行、审计是否在同一事务？跨外部系统时是否有补偿？
7. 数据库隔离是否用**非 owner 角色**验证过？没有租户上下文时是否返回空集？
8. 连接池复用下，租户上下文是否每个事务都重放？

## 结果

TicketPilot 最终用 19 个后端测试覆盖了审批回滚、并发批准、自批、跨租户、公开 Widget token、SSE 移除后的契约等路径；PostgreSQL RLS 已在 Docker `pgvector/pgvector:pg16` 上实际跑通：迁移、seed、`scripts/pg_smoke.py` 的非 owner 探针角色、跨租户写入拒绝均通过。CI 的 `postgres-rls` job 仍需要 GitHub remote 才能触发，不能把“本地实测”说成“CI 已验证”。离线 mock 评测 180/180；真实 DeepSeek + bge-m3 评测 178/180；holdout 27/30（mock 基线），红队 30/30。

这些数字不代表模型“聪明”，只代表工程链路在已知攻击面下没有明显漏洞。真正的生产系统还需要人工抽检、外部支付沙箱、审计留存和灰度发布——HITL 不是一次性的功能，而是一套持续运营的流程。
