(function () {
  "use strict";
  var script = document.currentScript;
  if (!script) return;
  var url = new URL(script.src);
  var key = url.searchParams.get("key");
  if (!key) {
    console.warn("[TicketPilot] widget is missing ?key= publishable key");
    return;
  }
  var base = url.origin;
  var storageKey = "tp_conversation_" + key;
  var tokenKey = "tp_conversation_token_" + key;
  var endUserKey = "tp_end_user";

  function endUser() {
    var id = localStorage.getItem(endUserKey);
    if (!id) {
      id = "web-" + Math.random().toString(36).slice(2, 10);
      localStorage.setItem(endUserKey, id);
    }
    return id;
  }

  var host = document.createElement("div");
  host.style.all = "initial";
  document.body.appendChild(host);
  var root = host.attachShadow ? host.attachShadow({ mode: "open" }) : host;

  var style = document.createElement("style");
  style.textContent = [
    ":host { all: initial; }",
    ".tp-btn { position: fixed; right: 20px; bottom: 20px; width: 56px; height: 56px; border-radius: 50%;",
    "  border: none; cursor: pointer; background: #2563eb; color: #fff; font-size: 24px; box-shadow: 0 8px 24px rgba(0,0,0,.2); z-index: 2147483000; }",
    ".tp-btn:hover { background: #1d4ed8; }",
    ".tp-panel { position: fixed; right: 20px; bottom: 88px; width: 360px; max-width: calc(100vw - 32px);",
    "  height: 520px; max-height: calc(100vh - 120px); background: #fff; border-radius: 16px; display: none;",
    "  flex-direction: column; overflow: hidden; box-shadow: 0 16px 48px rgba(0,0,0,.25); z-index: 2147483000;",
    "  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'PingFang SC', 'Microsoft YaHei', sans-serif; }",
    ".tp-panel.tp-open { display: flex; }",
    ".tp-head { padding: 14px 16px; background: #1e3a8a; color: #fff; font-size: 15px; font-weight: 600; }",
    ".tp-head small { display: block; font-weight: 400; opacity: .75; font-size: 11px; margin-top: 2px; }",
    ".tp-body { flex: 1; overflow-y: auto; padding: 12px; background: #f8fafc; }",
    ".tp-msg { display: flex; margin-bottom: 10px; }",
    ".tp-msg.user { justify-content: flex-end; }",
    ".tp-bubble { max-width: 82%; padding: 9px 12px; border-radius: 12px; font-size: 13px; line-height: 1.5;",
    "  white-space: pre-wrap; word-break: break-word; background: #fff; color: #0f172a; border: 1px solid #e2e8f0; }",
    ".tp-msg.user .tp-bubble { background: #2563eb; color: #fff; border-color: #2563eb; }",
    ".tp-cites { margin-top: 6px; font-size: 11px; color: #475569; }",
    ".tp-cites span { display: inline-block; background: #eef2ff; color: #3730a3; border-radius: 6px; padding: 1px 6px; margin: 2px 4px 0 0; }",
    ".tp-note { color: #b45309; background: #fffbeb; border: 1px solid #fde68a; padding: 6px 8px; border-radius: 8px; font-size: 11px; margin-bottom: 10px; }",
    ".tp-foot { display: flex; gap: 8px; padding: 10px; border-top: 1px solid #e2e8f0; background: #fff; }",
    ".tp-input { flex: 1; border: 1px solid #cbd5e1; border-radius: 10px; padding: 9px 10px; font-size: 13px; outline: none; resize: none; max-height: 80px; }",
    ".tp-input:focus { border-color: #2563eb; }",
    ".tp-send { border: none; background: #2563eb; color: #fff; border-radius: 10px; padding: 0 14px; cursor: pointer; font-size: 13px; }",
    ".tp-send:disabled { opacity: .5; cursor: default; }",
    ".tp-typing { color: #64748b; font-size: 12px; padding: 4px 2px; }",
    "@media (max-width: 480px) { .tp-panel { right: 8px; bottom: 80px; width: calc(100vw - 16px); height: 70vh; } .tp-btn { right: 12px; bottom: 12px; } }"
  ].join("\n");
  root.appendChild(style);

  var btn = document.createElement("button");
  btn.className = "tp-btn";
  btn.setAttribute("aria-label", "Open support chat");
  btn.textContent = "💬";
  root.appendChild(btn);

  var panel = document.createElement("div");
  panel.className = "tp-panel";
  panel.setAttribute("role", "dialog");
  panel.setAttribute("aria-label", "Support chat");
  panel.innerHTML =
    '<div class="tp-head">在线客服<small>AI 助手 · 可转人工</small></div>' +
    '<div class="tp-body"></div>' +
    '<div class="tp-foot"><textarea class="tp-input" rows="1" placeholder="请输入您的问题…"></textarea>' +
    '<button class="tp-send">发送</button></div>';
  root.appendChild(panel);

  var body = panel.querySelector(".tp-body");
  var input = panel.querySelector(".tp-input");
  var send = panel.querySelector(".tp-send");
  var conversationId = localStorage.getItem(storageKey) || null;
  var conversationToken = localStorage.getItem(tokenKey) || null;
  if (!conversationToken) {
    conversationId = null;
    localStorage.removeItem(storageKey);
  }
  var busy = false;

  function add(role, text, citations) {
    var row = document.createElement("div");
    row.className = "tp-msg " + role;
    var bubble = document.createElement("div");
    bubble.className = "tp-bubble";
    bubble.textContent = text;
    if (citations && citations.length) {
      var cites = document.createElement("div");
      cites.className = "tp-cites";
      citations.forEach(function (c, i) {
        var tag = document.createElement("span");
        tag.textContent = "[" + (i + 1) + "] " + (c.title || "知识库");
        tag.title = c.snippet || "";
        cites.appendChild(tag);
      });
      bubble.appendChild(cites);
    }
    row.appendChild(bubble);
    body.appendChild(row);
    body.scrollTop = body.scrollHeight;
    return row;
  }

  function note(text) {
    var div = document.createElement("div");
    div.className = "tp-note";
    div.textContent = text;
    body.appendChild(div);
    body.scrollTop = body.scrollHeight;
  }

  function resetConversation() {
    conversationId = null;
    conversationToken = null;
    localStorage.removeItem(storageKey);
    localStorage.removeItem(tokenKey);
  }

  function delay(ms) {
    return new Promise(function (resolve) { setTimeout(resolve, ms); });
  }

  async function call(message, attempt, resetAttempt) {
    attempt = attempt || 0;
    var controller = new AbortController();
    var timer = setTimeout(function () { controller.abort(); }, 20000);
    var res;
    try {
      res = await fetch(base + "/api/v1/public/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Publishable-Key": key },
        signal: controller.signal,
        body: JSON.stringify({
          message: message,
          conversation_id: conversationId,
          conversation_token: conversationToken,
          end_user_id: endUser()
        })
      });
    } catch (err) {
      clearTimeout(timer);
      if (err && err.name === "AbortError") {
        // A slow request is not a transient network blip: retrying the same
        // 20s request only doubles the wait.
        throw new Error("请求超时，请检查网络后重试。");
      }
      if (attempt < 2) {
        await delay(500 * Math.pow(2, attempt));
        return call(message, attempt + 1, resetAttempt);
      }
      throw new Error("网络异常，请稍后再试。");
    }
    clearTimeout(timer);
    if (res.status === 403 && conversationId && !resetAttempt) {
      resetConversation();
      return call(message, attempt, true);
    }
    if ((res.status === 429 || res.status === 503) && attempt < 2) {
      var retryAfter = Number(res.headers.get("Retry-After"));
      var wait = retryAfter > 0 ? Math.min(retryAfter * 1000, 5000) : 700 * Math.pow(2, attempt);
      await delay(wait);
      return call(message, attempt + 1, resetAttempt);
    }
    var data = await res.json().catch(function () { return {}; });
    if (!res.ok) {
      if (res.status === 403) resetConversation();
      throw new Error((data.error && data.error.message) || "请求失败，请稍后再试");
    }
    if (data.conversation_id && data.conversation_token) {
      conversationId = data.conversation_id;
      conversationToken = data.conversation_token;
      localStorage.setItem(storageKey, conversationId);
      localStorage.setItem(tokenKey, conversationToken);
    }
    return data;
  }

  function submit() {
    var text = input.value.trim();
    if (!text || busy) return;
    input.value = "";
    add("user", text);
    busy = true;
    send.disabled = true;
    var typing = document.createElement("div");
    typing.className = "tp-typing";
    typing.textContent = "正在输入…";
    body.appendChild(typing);
    body.scrollTop = body.scrollHeight;
    call(text, 0, false)
      .then(function (data) {
        typing.remove();
        add("assistant", data.answer || "抱歉，我暂时无法回答。", data.citations || []);
        if (data.status === "escalated") note("已为您转接人工客服，请稍候。");
        if (data.action && data.action.status === "pending") note("已提交工单申请，等待人工审核。");
        if (data.degraded) note("当前为降级回答模式。");
      })
      .catch(function (err) {
        typing.remove();
        add("assistant", err.message || "网络异常，请稍后再试。");
      })
      .then(function () {
        busy = false;
        send.disabled = false;
        input.focus();
      });
  }

  btn.addEventListener("click", function () {
    panel.classList.toggle("tp-open");
    if (panel.classList.contains("tp-open")) {
      if (!body.dataset.greeted) {
        body.dataset.greeted = "1";
        add("assistant", "您好，我是 TicketPilot 智能客服，请问有什么可以帮您？");
      }
      input.focus();
    }
  });
  send.addEventListener("click", submit);
  input.addEventListener("keydown", function (event) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  });
})();
