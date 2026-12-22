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

  let lastHandledKey = "";
  let lastSentAt = 0;
  let checking = false;
  let debounceTimer = 0;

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
      if (submitPrompt(String(data.prompt))) {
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
