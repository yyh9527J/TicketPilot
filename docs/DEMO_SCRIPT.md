# TicketPilot 3 分钟演示脚本（无旁白）

> 目标：招聘方/评审在 3 分钟内看到“多租户 + RAG + 工具调用 + 人工审批 + 审计”完整闭环。
> 形式：自动录屏，无真人配音；用字幕卡和鼠标轨迹表达叙事。

## 已录制成品

- 视频：[docs/demo/ticketpilot-demo.mp4](demo/ticketpilot-demo.mp4)，时长 3:03，1280×720，H.264，约 2 MB。
- 内容：登录 → Dashboard → 知识库/混合检索 → 会话引用 → 工单 → HITL 审批 → 设置 → 公开 Widget 真实问答 → 评测/边界结束卡。
- 录制脚本：[scripts/record_demo.py](../scripts/record_demo.py)；自动用本机 Edge 无头录制，再由 ffmpeg 转 MP4。
- 该版本中的 Widget 走真实 DeepSeek + SiliconFlow embedding，不是 mock。

## 录制前准备

```powershell
cd TicketPilot
start.bat nobrowser
```

- 分辨率：1440×900 或 1280×800，浏览器缩放 100%。
- 演示账号：`owner@acme-demo.com` / `Demo12345!`。
- 演示订单：`A10001`（已签收，可退款）。
- 预热一次登录和知识检索，避免首次加载抖动。
- 录制时隐藏书签栏，只保留地址栏和页面。

## 分镜

| 时间 | 画面 | 操作 | 字幕卡 |
| --- | --- | --- | --- |
| 0:00–0:12 | 项目 README 的架构图 | 缓慢滚动到 Agent 流程图 | TicketPilot：多租户 AI 售后工单系统 |
| 0:12–0:30 | `/admin/` 登录页 | 点击“使用演示账号” → 登录 | 演示账号一键进入；JWT + 租户上下文 |
| 0:30–0:50 | Dashboard | 停留 3 秒，展示会话/工单/待审批/用量 | 多租户隔离 + 审计 + 观测 |
| 0:50–1:25 | 对话页 | 输入“A10001 签收 3 天了，能退款吗？” | 检索政策 → 引用来源 → 工具查询订单 |
| 1:25–1:50 | 对话结果 | 展示引用卡片、退款政策、订单状态 | 答案必须带证据；写操作只生成待审批 |
| 1:50–2:15 | 审批页 | 打开待审批 → 查看参数 → 点击批准 | 人工审批 + CAS 防重复 + 职责分离 |
| 2:15–2:35 | 工单页 / 审计页 | 展示新工单或退款结果、审计记录 | 审批、执行、审计同一链路 |
| 2:35–2:50 | Widget 演示页 | 第三方页面右下角 widget，发一条“发票怎么开？” | 可嵌入第三方站点；publishable key + Origin 白名单 |
| 2:50–3:00 | 评测报告/README | 滚动到评测数字与 Known limitations | 真实 LLM+embedding dev 178/180；holdout 27/30；RLS 待 CI 验证 |

## 自动录制（已实现）

```powershell
# 前提：Docker 栈已启动；本机安装 Edge；安装 dev 依赖
$env:TMP='E:\TicketPilot\.cache\tmp'; $env:TEMP=$env:TMP
.venv\Scripts\python.exe scripts\record_demo.py
```

- 输出 `docs/demo/ticketpilot-demo.mp4`；脚本会清理 WebM 中间文件。
- 需要完整进程权限：无头 Edge 启动和 ffmpeg 编码会被工作区沙箱拦截。
- Playwright 若提示缺少 ffmpeg，可把任意可用的 ffmpeg.exe 复制到
  `%LOCALAPPDATA%\ms-playwright\ffmpeg-1013\ffmpeg-win64.exe`，绕过其 CDN 下载。
- 字幕卡用 DOM overlay 注入，不依赖后期剪辑；结束卡直接展示真实评测/已验证边界。
- 若要重录：先确认 `data/ticketpilot.db` 已 seed，登录账号可正常进入；Widget 的租户
  `allowed_origins` 需包含 `http://127.0.0.1:8000`。

## 失败兜底

- 真实 LLM/embedding 不可用时，用默认 mock + hashing 录制，并在字幕注明“离线 mock 基线”；不要假装是真实模型。
- 审批动作若 409，刷新审批列表后重录；不要剪辑成“成功”，演示应展示真实幂等/冲突行为。
- 公开 demo 未部署时，README 只放本地启动 GIF，视频标题注明“本地演示”。
