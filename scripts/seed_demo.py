from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _upgrade_schema() -> None:
    """Use the same Alembic migrations as production; never infer schema."""
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    command.upgrade(cfg, "head")


from sqlalchemy import func, select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.db import build_database  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.models import (  # noqa: E402
    Conversation,
    KnowledgeSource,
    Membership,
    Order,
    Tenant,
    Ticket,
    User,
)
from app.models.action import ActionRequest  # noqa: E402
from app.services.container import build_container, shutdown_container  # noqa: E402

DEMO_PASSWORD = "Demo12345!"

POLICIES: dict[str, list[tuple[str, str]]] = {
    "acme": [
        (
            "退款政策",
            "退款政策：订单在签收后 7 天内支持无理由退款；已支付未发货订单可以随时申请退款。"
            "已发货订单需要先拒收或寄回，退款将在仓库签收后 3 个工作日内原路退回。"
            "定制商品、已激活的软件和超过 7 天的订单不支持无理由退款。",
        ),
        (
            "配送与物流",
            "配送说明：默认使用顺丰/京东物流，现货订单 48 小时内发出，偏远地区 3-5 天送达。"
            "订单发货后可以在订单详情中查看物流单号。",
        ),
        (
            "发票说明",
            "发票说明：支持开具电子普通发票，订单完成后在后台提交抬头和税号，1 个工作日内发送到邮箱。",
        ),
    ],
    "globex": [
        (
            "退换货政策",
            "Globex 退换货政策：签收后 15 天内支持换货，7 天内支持退款。"
            "商品需保持完好并附带包装。退款审核通过后 5 个工作日内原路退回。",
        ),
        (
            "配送时效",
            "Globex 配送：工作日 16:00 前下单当天发出，华东地区次日达，其他地区 2-3 天。",
        ),
    ],
    "initech": [
        (
            "服务条款",
            "Initech 企业服务条款：订阅按自然月计费，支持提前 7 天取消续费。"
            "企业版包含 99.9% 可用性保障和工单支持。",
        ),
        (
            "密码重置",
            "密码重置：在登录页点击忘记密码，输入注册邮箱后会收到重置链接，链接 30 分钟内有效。"
            "如果邮箱不可用，请联系管理员在成员管理中重置。",
        ),
    ],
}

ORDERS: dict[str, list[dict]] = {
    "acme": [
        {
            "order_no": "A10001",
            "status": "delivered",
            "amount_cents": 25900,
            "days_ago": 2,
            "deadline_days": 5,
        },
        {
            "order_no": "A10002",
            "status": "paid",
            "amount_cents": 39900,
            "days_ago": 12,
            "deadline_days": -5,
        },
    ],
    "globex": [
        {
            "order_no": "G20001",
            "status": "shipped",
            "amount_cents": 12800,
            "days_ago": 1,
            "deadline_days": 6,
        }
    ],
    "initech": [
        {
            "order_no": "I30001",
            "status": "paid",
            "amount_cents": 9900,
            "days_ago": 0,
            "deadline_days": 7,
        }
    ],
}

TENANTS = [
    ("Acme Support", "acme", "owner@acme-demo.com"),
    ("Globex", "globex", "owner@globex-demo.com"),
    ("Initech", "initech", "owner@initech-demo.com"),
]

QUESTIONS = [
    "你们的退款政策是什么？",
    "订单 A10001 现在是什么状态？",
    "订单 A10002 能退款吗？",
    "怎么重置密码？",
    "我要提交问题：登录一直报错，请帮我建个工单",
    "你们的服务太差了，我要投诉！",
    "发票怎么开？",
    "配送一般要多久？",
    "我想申请退款，需要什么条件？",
    "订单 G20001 发货了吗？",
]


async def _create_tenant(session, name: str, slug: str, email: str) -> tuple[Tenant, User]:
    tenant = Tenant(
        name=name,
        slug=slug,
        plan="pro",
        allowed_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    )
    session.add(tenant)
    await session.flush()
    user = User(
        email=email,
        password_hash=hash_password(DEMO_PASSWORD),
        name=f"{name} Owner",
    )
    session.add(user)
    await session.flush()
    session.add(Membership(tenant_id=tenant.id, user_id=user.id, role="owner"))
    await session.flush()
    return tenant, user


async def _seed_knowledge(session, container, tenant: Tenant) -> int:
    sources = POLICIES[tenant.slug]
    for title, content in sources:
        source = await container.ingestion.create_text_source(
            session, tenant.id, "faq", title, content
        )
        await session.commit()
        await container.ingestion.process_source(session, {"source_id": str(source.id)})
    result = await session.execute(
        select(func.count(KnowledgeSource.id)).where(KnowledgeSource.tenant_id == tenant.id)
    )
    return int(result.scalar_one())


async def _seed_orders(session, tenant: Tenant) -> int:
    now = datetime.now(UTC)
    for spec in ORDERS[tenant.slug]:
        purchased = now - timedelta(days=spec["days_ago"])
        session.add(
            Order(
                tenant_id=tenant.id,
                order_no=spec["order_no"],
                customer_name=f"Demo Customer {spec['order_no'][-2:]}",
                customer_phone="13800000000",
                status=spec["status"],
                amount_cents=spec["amount_cents"],
                currency="CNY",
                items=[{"name": "示例商品", "qty": 1}],
                purchased_at=purchased,
                refund_deadline=purchased + timedelta(days=spec["deadline_days"]),
                meta={"seed": True},
            )
        )
    await session.commit()
    return len(ORDERS[tenant.slug])


async def _seed_conversations(
    session, container, tenant: Tenant, user: User, count: int, offset: int
) -> int:
    created = 0
    for index in range(count):
        question = QUESTIONS[(offset + index) % len(QUESTIONS)]
        await container.agent.handle_chat(
            session,
            tenant_id=tenant.id,
            actor_id=user.id,
            conversation_id=None,
            message=question,
            channel="api",
            end_user_id=f"demo-{tenant.slug}-{offset + index:02d}",
            request_id=f"seed-{tenant.slug}-{offset + index}",
        )
        created += 1
    return created


async def seed(reset: bool) -> dict:
    settings = get_settings()
    settings.ensure_dirs()
    if reset:
        if not settings.is_sqlite:
            raise SystemExit("--reset is only supported for the SQLite demo database")
        db_path = settings.database_url.split("///", 1)[-1]
        await asyncio.to_thread(Path(db_path).unlink, missing_ok=True)

    await asyncio.to_thread(_upgrade_schema)
    db = build_database(settings)
    container = await build_container(settings, db=db, start_consumer=False, with_queue=False)
    summary: dict[str, object] = {}

    try:
        async with db.session() as session:
            existing = await session.execute(select(func.count(Tenant.id)))
            if int(existing.scalar_one()) > 0:
                print("Database already contains tenants; use --reset to rebuild the demo.")
                return {"skipped": True}

            tenant_rows: list[tuple[Tenant, User]] = []
            for name, slug, email in TENANTS:
                tenant_rows.append(await _create_tenant(session, name, slug, email))
            await session.commit()

            conversations = 0
            for position, (tenant, user) in enumerate(tenant_rows):
                await _seed_knowledge(session, container, tenant)
                await _seed_orders(session, tenant)
                count = 20 if position < 2 else 10
                conversations += await _seed_conversations(
                    session, container, tenant, user, count, offset=position * 20
                )
                # A couple of human-curated tickets for the board.
                session.add(
                    Ticket(
                        tenant_id=tenant.id,
                        title=f"{tenant.name} 示例工单",
                        description="由 seed 脚本创建的示例工单。",
                        status="open",
                        priority="normal",
                    )
                )
                await session.commit()

            def count_query(model):
                return select(func.count(model.id))

            summary = {
                "tenants": len(tenant_rows),
                "memberships": 3,
                "knowledge_sources": int(
                    (await session.execute(count_query(KnowledgeSource))).scalar_one()
                ),
                "orders": int((await session.execute(count_query(Order))).scalar_one()),
                "conversations": int(
                    (await session.execute(count_query(Conversation))).scalar_one()
                ),
                "tickets": int((await session.execute(count_query(Ticket))).scalar_one()),
                "pending_actions": int(
                    (
                        await session.execute(
                            select(func.count(ActionRequest.id)).where(
                                ActionRequest.status == "pending"
                            )
                        )
                    ).scalar_one()
                ),
                "seeded_conversations": conversations,
            }
    finally:
        await shutdown_container(container)
        await db.dispose()

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed TicketPilot with a demo workspace")
    parser.add_argument(
        "--reset", action="store_true", help="delete and rebuild the SQLite demo DB"
    )
    args = parser.parse_args()
    summary = asyncio.run(seed(reset=args.reset))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\nLogin: {TENANTS[0][2]} / {DEMO_PASSWORD}")


if __name__ == "__main__":
    main()
