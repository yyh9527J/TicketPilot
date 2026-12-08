"""Record a 3-minute TicketPilot admin demo with Playwright + local Edge.

Run with full process access (Edge launch is blocked by the workspace sandbox):
  TMP=E:\\TicketPilot\\.cache\\tmp TEMP=... .venv/Scripts/python.exe scripts/record_demo.py
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

BASE = "http://127.0.0.1:8000"
EMAIL = "owner@acme-demo.com"
PASSWORD = "Demo12345!"
KEY = "pk_QkRNaINAHkQKnNwpm6zPYeP7FnOJlsaJ"
OUT = Path("docs/demo")
OUT.mkdir(parents=True, exist_ok=True)


def caption(page: Page, text: str) -> None:
    page.evaluate(
        """(t) => {
          let el = document.getElementById('__cap');
          if (!el) {
            el = document.createElement('div');
            el.id = '__cap';
            el.style.cssText = 'position:fixed;left:24px;bottom:24px;z-index:2147483647;'
              + 'background:rgba(15,23,42,.92);color:#fff;font:600 22px/1.4 system-ui;'
              + 'padding:12px 18px;border-radius:10px;box-shadow:0 8px 24px rgba(0,0,0,.35);';
            document.body.appendChild(el);
          }
          el.textContent = t;
        }""",
        text,
    )


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, channel="msedge")
        context = browser.new_context(
            viewport={"width": 1280, "height": 720},
            record_video_dir=str(OUT / "raw"),
            record_video_size={"width": 1280, "height": 720},
        )
        page = context.new_page()

        # 1. 开场与登录
        page.goto(f"{BASE}/admin/#/login", wait_until="networkidle", timeout=60000)
        caption(page, "TicketPilot · 多租户 AI 售后工单系统")
        page.wait_for_timeout(5000)
        page.fill("input[type=email]", EMAIL)
        page.fill("input[type=password]", PASSWORD)
        caption(page, "登录后进入租户隔离的客服控制台")
        page.click("button[type=submit]")
        page.wait_for_timeout(3500)

        # 2. 仪表盘
        caption(page, "Dashboard：会话、工单、待审批、知识库与用量")
        page.wait_for_timeout(9000)
        page.mouse.wheel(0, 500)
        page.wait_for_timeout(9000)

        # 3. 知识库与混合检索
        page.goto(f"{BASE}/admin/#/knowledge", wait_until="networkidle")
        caption(page, "知识库：文档入库 → 分块 → pgvector + 词法混合检索")
        page.wait_for_timeout(14000)
        page.mouse.wheel(0, 600)
        page.wait_for_timeout(12000)

        # 4. 会话与引用
        page.goto(f"{BASE}/admin/#/conversations", wait_until="networkidle")
        caption(page, "会话：每次回答带引用，可追溯命中切片")
        page.wait_for_timeout(12000)
        try:
            page.locator(".conversation-item").first.click(timeout=4000)
            page.wait_for_timeout(10000)
        except Exception:
            page.wait_for_timeout(8000)
        page.mouse.wheel(0, 500)
        page.wait_for_timeout(8000)

        # 5. 工单
        page.goto(f"{BASE}/admin/#/tickets", wait_until="networkidle")
        caption(page, "工单：租户内流转，转人工原因可审计")
        page.wait_for_timeout(12000)
        page.mouse.wheel(0, 500)
        page.wait_for_timeout(9000)

        # 6. 人工审批（HITL）
        page.goto(f"{BASE}/admin/#/approvals", wait_until="networkidle")
        caption(page, "写操作默认不直接执行：先落 pending，再人工审批")
        page.wait_for_timeout(12000)
        try:
            page.get_by_text("查看", exact=True).first.click(timeout=4000)
            page.wait_for_timeout(9000)
        except Exception:
            page.wait_for_timeout(8000)
        page.wait_for_timeout(7000)

        # 7. 设置 / 租户隔离
        page.goto(f"{BASE}/admin/#/settings", wait_until="networkidle")
        caption(page, "租户隔离：JWT 租户声明 + 请求级 RLS 上下文")
        page.wait_for_timeout(12000)

        # 8. 公开 Widget（真实 LLM）
        page.goto(f"{BASE}/admin/#/dashboard", wait_until="networkidle")
        caption(page, "公开渠道：一行 script 嵌入 Widget，真实模型回答并带引用")
        page.evaluate(
            """(args) => {
              localStorage.removeItem('tp_conversation_' + args.key);
              localStorage.removeItem('tp_conversation_token_' + args.key);
              const s = document.createElement('script');
              s.src = args.base + '/widget.js?key=' + args.key;
              document.body.appendChild(s);
            }""",
            {"base": BASE, "key": KEY},
        )
        page.wait_for_timeout(2500)
        page.locator(".tp-btn").click()
        page.wait_for_timeout(2500)
        page.locator(".tp-input").fill("配送一般要多久？")
        page.locator(".tp-send").click()
        caption(page, "回答基于知识库并附引用，可继续追问或转人工")
        page.wait_for_timeout(18000)

        # 9. 结束卡：真实数字与已验证边界
        page.set_content(
            """<!doctype html><html><body style="margin:0;background:#0f172a;color:#e2e8f0;
            font:20px/1.6 system-ui;display:flex;align-items:center;justify-content:center;height:100vh">
            <div style="max-width:980px;padding:48px">
              <div style="font-size:40px;font-weight:700;color:#fff">TicketPilot</div>
              <div style="color:#93c5fd;margin-bottom:28px">多租户 AI 售后工单系统 · 可验证的边界</div>
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:18px">
                <div style="background:#1e293b;padding:20px;border-radius:12px">
                  <b style="color:#86efac">真实评测 dev 178/180</b><br>
                  DeepSeek + BAAI/bge-m3；QA 可答/拒答/多轮 100%
                </div>
                <div style="background:#1e293b;padding:20px;border-radius:12px">
                  <b style="color:#86efac">Docker + PG + pgvector</b><br>
                  4 个迁移、seed、RLS 跨租户写入拒绝均实测通过
                </div>
                <div style="background:#1e293b;padding:20px;border-radius:12px">
                  <b style="color:#fcd34d">HITL 写操作审批</b><br>
                  默认 pending；CAS 防重复；职责分离
                </div>
                <div style="background:#1e293b;padding:20px;border-radius:12px">
                  <b style="color:#fcd34d">已知限制</b><br>
                  RLS owner 绕过；CI 需 GitHub remote；2 条工具契约失败
                </div>
              </div>
              <div style="margin-top:28px;color:#94a3b8;font-size:16px">FastAPI · React · PostgreSQL/pgvector · Redis · pytest/ruff</div>
            </div></body></html>"""
        )
        page.wait_for_timeout(12000)

        video = page.video.path()
        context.close()
        browser.close()

        mp4 = OUT / "ticketpilot-demo.mp4"
        ffmpeg = __import__("imageio_ffmpeg").get_ffmpeg_exe()
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-i",
                video,
                "-c:v",
                "libx264",
                "-preset",
                "medium",
                "-crf",
                "23",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(mp4),
            ],
            check=True,
        )
        os.remove(video)
        print(f"video: {mp4} ({mp4.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
