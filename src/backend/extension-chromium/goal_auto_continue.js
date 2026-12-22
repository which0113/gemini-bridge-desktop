// Goal 模式网页端自动续跑：检测 Gemini 因工具调用上限暂停时，调用后端 goal.check_pause 并在允许时自动发送续跑指令。
(() => {
  if (globalThis.__GEMINI_BRIDGE_GOAL_AUTO_CONTINUE__) return;
  globalThis.__GEMINI_BRIDGE_GOAL_AUTO_CONTINUE__ = true;

  const ext = globalThis.browser ?? globalThis.chrome;
  if (!ext?.runtime?.sendMessage) return;

  const CHANNEL = "gemini-bridge-v1";
  const CHECK_INTERVAL_MS = 3500;
  const COOLDOWN_MS = 12000;
  const TOOL_LIMIT_RE = [
    /工具调用.{0,8}(?:上限|用完|次数已满|达到限制)/i,
    /本轮.{0,10}(?:调用|工具).{0,8}(?:上限|用完|已达)/i,
    /回复\s*[「"'“]?继续[」"'”]?\s*(?:以|来)?\s*(?:继续|完成)?/i,
    /tool[\s_-]?call(?:s)?\s+limit/i,
    /maximum\s+number\s+of\s+tool\s+calls/i,
    /reached\s+the\s+limit\s+of\s+tool/i,
    /(?:reply|type|say)\s+["'`]?continue["'`]?\s+to\s+proceed/i,
  ];

  const CONNECTOR_NAME_KEY = "gemini_bridge_connector_name";
  const REST_DIALOG_RE = /休息一下|休息一会|休息一会儿|休息片刻|注意休息|稍微休息|聊了好一会儿|而不是真人|长时间.{0,6}(?:使用|对话)|take\s+a\s+break|time\s+for\s+a\s+break|step\s+away|been\s+chatting\s+for/i;
  const UNSAFE_DIALOG_RE = /风险|权限|命令|敏感|允许|拒绝|删除|risk|permission|command|approve|deny|delete|security/i;
  const REST_CONFIRM_BTN_RE = /^(?:我知道了|知道了|继续|继续聊天|确定|好的|继续使用|关闭|got\s+it|continue|ok|okay|dismiss|keep\s+going|close)$/i;

  let lastHandledKey = "";
  let lastSentAt = 0;
  let lastDismissAt = 0;
  let checking = false;
  let debounceTimer = 0;

  function isElementVisible(el) {
    if (!el || !(el instanceof HTMLElement)) return false;
    if (el.hidden) return false;
    const st = getComputedStyle(el);
    if (st.display === "none" || st.visibility === "hidden" || st.opacity === "0") return false;
    const rect = el.getBoundingClientRect();
    if (rect.width > 0 && rect.height > 0) return true;
    if (document.hidden) {
      let cur = el.parentElement;
      while (cur && cur !== document.body && cur !== document.documentElement) {
        if (cur.hidden) return false;
        const pst = getComputedStyle(cur);
        if (pst.display === "none" || pst.visibility === "hidden" || pst.opacity === "0") return false;
        cur = cur.parentElement;
      }
      return true;
    }
    return false;
  }

  function getConnectorPrefix() {
    const area = ext?.storage?.local;
    const fallback = "@Gemini Bridge ";
    if (!area) return Promise.resolve(fallback);
    const format = (raw) => {
      const clean = String(raw || "Gemini Bridge").trim().replace(/^@+/, "");
      return clean ? `@${clean} ` : fallback;
    };
    if (globalThis.browser?.storage?.local?.get) {
      return area.get(CONNECTOR_NAME_KEY).then((r) => format(r && r[CONNECTOR_NAME_KEY])).catch(() => fallback);
    }
    return new Promise((resolve) => {
      try {
        area.get([CONNECTOR_NAME_KEY], (r) => {
          if (globalThis.chrome?.runtime?.lastError) return resolve(fallback);
          resolve(format(r && r[CONNECTOR_NAME_KEY]));
        });
      } catch {
        resolve(fallback);
      }
    });
  }

  function dismissRestDialog() {
    if (Date.now() - lastDismissAt < 4000) return false;
    const dialogs = document.querySelectorAll(
      '[role="dialog"], [role="alertdialog"], [aria-modal="true"], mat-dialog-container, .cdk-overlay-pane'
    );
    for (const dlg of dialogs) {
      if (!isElementVisible(dlg)) continue;
      const text = (dlg.innerText || dlg.textContent || "").trim();
      if (!text || text.length > 600 || !REST_DIALOG_RE.test(text) || UNSAFE_DIALOG_RE.test(text)) continue;
      const buttons = dlg.querySelectorAll('button, [role="button"]');
      for (const btn of buttons) {
        if (!btn || btn.disabled || btn.getAttribute("aria-disabled") === "true" || !isElementVisible(btn)) continue;
        const label = (btn.innerText || btn.textContent || btn.getAttribute("aria-label") || "").trim();
        if (REST_CONFIRM_BTN_RE.test(label)) {
          btn.click();
          lastDismissAt = Date.now();
          return true;
        }
      }
    }
    return false;
  }

  function sendCheckPause(text) {
    const payload = { channel: CHANNEL, op: "goal.check_pause", text };
    if (globalThis.browser?.runtime?.sendMessage) {
      return globalThis.browser.runtime.sendMessage(payload);
    }
    return new Promise((resolve, reject) => {
      try {
        globalThis.chrome.runtime.sendMessage(payload, (reply) => {
          const err = globalThis.chrome.runtime.lastError;
          if (err) {
            reject(new Error(err.message || "扩展后台通信失败"));
            return;
          }
          resolve(reply);
        });
      } catch (e) {
        reject(e);
      }
    });
  }

  function isGenerating() {
    const stopBtn = document.querySelector(
      'button[aria-label*="Stop" i], button[aria-label*="停止"]'
    );
    return Boolean(stopBtn && stopBtn.offsetParent !== null);
  }

  function getLastAssistantText() {
    const selectors = [
      "message-content",
      ".model-response-text",
      '[data-message-author-role="model"]',
      ".response-container-content",
    ];
    for (const sel of selectors) {
      const nodes = document.querySelectorAll(sel);
      if (nodes.length) {
        const last = nodes[nodes.length - 1];
        const text = (last && (last.innerText || last.textContent) || "").trim();
        if (text) return text;
      }
    }
    return "";
  }

  function findComposer() {
    const selectors = [
      'rich-textarea .ql-editor[contenteditable="true"]',
      '.ql-editor[contenteditable="true"]',
      'div[contenteditable="true"][role="textbox"]',
      'textarea[placeholder]',
      "textarea",
    ];
    for (const sel of selectors) {
      const el = document.querySelector(sel);
      if (el && el.offsetParent !== null) return el;
    }
    return null;
  }

  function findSendButton() {
    const selectors = [
      'button[aria-label*="Send" i]',
      'button[aria-label*="发送"]',
      "button.send-button",
    ];
    for (const sel of selectors) {
      const el = document.querySelector(sel);
      if (el && el.offsetParent !== null && !el.disabled && el.getAttribute("aria-disabled") !== "true") {
        return el;
      }
    }
    return null;
  }

  function submitPrompt(prompt) {
    const composer = findComposer();
    if (!composer) return false;
    composer.focus();
    if (composer.tagName === "TEXTAREA") {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
      if (setter) setter.call(composer, prompt);
      else composer.value = prompt;
      composer.dispatchEvent(new Event("input", { bubbles: true }));
    } else {
      try {
        document.execCommand("selectAll", false, null);
        document.execCommand("insertText", false, prompt);
      } catch {
        composer.textContent = prompt;
      }
      composer.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: prompt }));
    }
    setTimeout(() => {
      const btn = findSendButton();
      if (btn) {
        btn.click();
        return;
      }
      composer.dispatchEvent(
        new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true })
      );
    }, 180);
    return true;
  }

  async function inspectPause() {
    dismissRestDialog();
    if (checking || document.hidden || isGenerating()) return;
    if (Date.now() - lastSentAt < COOLDOWN_MS) return;
    const text = getLastAssistantText();
    if (!text) return;
    const tail = text.slice(-400);
    if (!TOOL_LIMIT_RE.some((re) => re.test(tail))) return;
    const key = `${text.length}:${tail.slice(-180)}`;
    if (key === lastHandledKey) return;

    checking = true;
    try {
      const reply = await sendCheckPause(tail);
      const data = reply && reply.ok ? reply.data : null;
      if (!data || !data.shouldContinue || !data.prompt) return;
      const rawPrompt = String(data.prompt);
      const prefix = await getConnectorPrefix();
      const fullPrompt = rawPrompt.trimStart().startsWith("@") ? rawPrompt : `${prefix}${rawPrompt}`;
      if (submitPrompt(fullPrompt)) {
        lastHandledKey = key;
        lastSentAt = Date.now();
      }
    } catch {
      // 后端未连接或扩展上下文重载时静默跳过
    } finally {
      checking = false;
    }
  }

  function scheduleInspect() {
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(() => { inspectPause(); }, 900);
  }

  const observer = new MutationObserver(() => {
    if (!document.hidden) scheduleInspect();
  });
  if (document.body) {
    observer.observe(document.body, { childList: true, subtree: true, characterData: true });
  }
  setInterval(() => { inspectPause(); }, CHECK_INTERVAL_MS);
})();
