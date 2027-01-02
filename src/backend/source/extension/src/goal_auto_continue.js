// Goal 模式网页端自动续跑：检测 Gemini 因工具调用上限暂停时，调用后端 goal.check_pause 并在允许时自动切换回 Neon 模型并发送续跑指令。
(() => {
  if (globalThis.__GEMINI_BRIDGE_GOAL_AUTO_CONTINUE__) return;
  globalThis.__GEMINI_BRIDGE_GOAL_AUTO_CONTINUE__ = true;

  const ext = globalThis.browser ?? globalThis.chrome;
  if (!ext?.runtime?.sendMessage) return;

  const CHANNEL = "gemini-bridge-v1";
  const CHECK_INTERVAL_MS = 3500;
  const PREFS_TTL_MS = 15000;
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
  const EXCLUDED_SEND_BTN_RE = /反馈|feedback|thumb|点赞|踩|允许|拒绝|approve|deny|allow|stop|停止/i;

  let trackedPath = location.pathname || "/";
  let armedPath = null;
  let armedLastNode = null;
  let armedLastText = "";
  let cachedGoalEnabled = false;
  let cachedConnectorName = "";
  let prefsFetchedAt = 0;
  let lastHandledKey = "";
  let lastSentAt = 0;
  let lastDismissAt = 0;
  let checking = false;
  let debounceTimer = 0;

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  function isHomePath(p) {
    const clean = String(p || "/").replace(/\/+$/, "") || "/";
    return clean === "/" || clean === "/app";
  }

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

  function sendBg(op, fields = {}) {
    const payload = { channel: CHANNEL, op, ...fields };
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

  async function refreshPrefs(force = false) {
    const now = Date.now();
    if (!force && now - prefsFetchedAt < PREFS_TTL_MS) return;
    prefsFetchedAt = now;
    try {
      const reply = await sendBg("dashboard.get");
      const prefs = reply?.ok ? reply.data?.preferences : null;
      if (prefs && typeof prefs === "object") {
        cachedGoalEnabled = prefs.goalModeEnabled === true;
        if (typeof prefs.connectorName === "string" && prefs.connectorName.trim()) {
          cachedConnectorName = prefs.connectorName.trim();
        }
      }
    } catch {
      // 后端离线时保持上次缓存
    }
  }

  function formatPrefix(raw) {
    const clean = String(raw || "").trim().replace(/^@+/, "");
    return clean ? `@${clean} ` : "@Gemini Bridge ";
  }

  function getConnectorPrefix(overrideName = "") {
    if (overrideName && String(overrideName).trim()) {
      return Promise.resolve(formatPrefix(overrideName));
    }
    if (cachedConnectorName) {
      return Promise.resolve(formatPrefix(cachedConnectorName));
    }
    const area = ext?.storage?.local;
    if (!area) return Promise.resolve("@Gemini Bridge ");
    if (globalThis.browser?.storage?.local?.get) {
      return area.get(CONNECTOR_NAME_KEY).then((r) => formatPrefix(r && r[CONNECTOR_NAME_KEY])).catch(() => "@Gemini Bridge ");
    }
    return new Promise((resolve) => {
      try {
        area.get([CONNECTOR_NAME_KEY], (r) => {
          if (globalThis.chrome?.runtime?.lastError) return resolve("@Gemini Bridge ");
          resolve(formatPrefix(r && r[CONNECTOR_NAME_KEY]));
        });
      } catch {
        resolve("@Gemini Bridge ");
      }
    });
  }

  function queryResponseNodes() {
    const primary = document.querySelectorAll('model-response, [data-message-author-role="model"]');
    if (primary && primary.length > 0) return primary;
    return document.querySelectorAll("message-content, .model-response-text, .response-container-content");
  }

  function getLastAssistantNodeAndText() {
    const nodes = queryResponseNodes();
    if (!nodes || !nodes.length) return { node: null, text: "", count: 0 };
    const last = nodes[nodes.length - 1];
    const text = String((last && (last.innerText || last.textContent)) || "").trim();
    return { node: last, text, count: nodes.length };
  }

  function syncPath() {
    const cur = location.pathname || "/";
    if (cur === trackedPath) return;
    trackedPath = cur;
    armedLastNode = null;
    armedLastText = "";
    if (isHomePath(cur)) {
      armedPath = null;
      return;
    }
    // 切进旧对话时默认不武装，避免把历史限流提示当作新停顿误发
    armedPath = null;
    const { text, count } = getLastAssistantNodeAndText();
    if (text) {
      const tail = text.slice(-400);
      if (TOOL_LIMIT_RE.some((re) => re.test(tail))) {
        lastHandledKey = `${cur}#${count}:${tail.slice(-180)}`;
      }
    }
  }

  function armCurrentPath() {
    const cur = location.pathname || "/";
    syncPath();
    if (isHomePath(cur)) return;
    if (armedPath === cur) return;
    const { node, text } = getLastAssistantNodeAndText();
    armedPath = cur;
    armedLastNode = node;
    armedLastText = text;
  }

  function isGenerating() {
    if (document.querySelector('model-response[aria-busy="true"], [data-message-author-role="model"][aria-busy="true"]')) {
      return true;
    }
    const stopBtns = document.querySelectorAll('button[aria-label*="Stop" i], button[aria-label*="停止"]');
    for (const btn of stopBtns) {
      if (isElementVisible(btn)) return true;
    }
    return false;
  }

  function dismissRestDialog() {
    if (!cachedGoalEnabled) return false;
    if (Date.now() - lastDismissAt < 4000) return false;
    const dialogs = document.querySelectorAll(
      '[role="dialog"], [role="alertdialog"], [aria-modal="true"], mat-dialog-container, .cdk-overlay-pane'
    );
    for (const dlg of dialogs) {
      if (!isElementVisible(dlg)) continue;
      if (dlg.closest("[data-gemini-bridge-host]")) continue;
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

  function findComposer() {
    const selectors = [
      'rich-textarea .ql-editor[contenteditable="true"]',
      '.ql-editor[contenteditable="true"]',
      'div[contenteditable="true"][role="textbox"]',
      "textarea[placeholder]",
      "textarea",
    ];
    for (const sel of selectors) {
      const candidates = document.querySelectorAll(sel);
      for (const el of candidates) {
        if (el.closest('[role="search"], [data-gemini-bridge-host], mat-dialog-container')) continue;
        if (isElementVisible(el)) return el;
      }
    }
    return null;
  }

  function findSendButton() {
    const selectors = [
      'button.send-button',
      'button[aria-label*="Send" i]',
      'button[aria-label*="发送"]',
    ];
    for (const sel of selectors) {
      const candidates = document.querySelectorAll(sel);
      for (const el of candidates) {
        if (el.closest("[data-gemini-bridge-host]")) continue;
        if (!isElementVisible(el)) continue;
        if (el.disabled || el.getAttribute("aria-disabled") === "true") continue;
        const label = `${el.getAttribute("aria-label") || ""} ${el.innerText || el.textContent || ""}`.trim();
        if (EXCLUDED_SEND_BTN_RE.test(label)) continue;
        return el;
      }
    }
    return null;
  }

  async function ensureNeonModel() {
    const pickerSelectors = [
      'button.input-area-switch',
      '.input-area-switch button',
      'bard-mode-switcher button',
      'button[data-test-id*="model"]',
      'button[aria-label*="模式" i]',
      'button[aria-label*="model" i]',
    ];
    let pickerBtn = null;
    for (const sel of pickerSelectors) {
      for (const el of document.querySelectorAll(sel)) {
        if (el.closest("[data-gemini-bridge-host]") || !isElementVisible(el)) continue;
        const txt = `${el.innerText || el.textContent || ""} ${el.getAttribute("aria-label") || ""}`.trim();
        if (/\b(?:Helium|Neon|Carbon|Flash|Pro|Thinking|Fast)\b|快速|思考|模式/i.test(txt)) {
          pickerBtn = el;
          break;
        }
      }
      if (pickerBtn) break;
    }
    if (!pickerBtn) return;
    const curLabel = `${pickerBtn.innerText || pickerBtn.textContent || ""} ${pickerBtn.getAttribute("aria-label") || ""}`;
    if (/\bNeon\b/i.test(curLabel)) return;

    pickerBtn.click();
    await sleep(250);
    const items = document.querySelectorAll(
      '.cdk-overlay-pane [role="menuitemradio"], .cdk-overlay-pane [role="menuitem"], .cdk-overlay-pane [role="option"], .cdk-overlay-pane button'
    );
    let switched = false;
    for (const item of items) {
      if (!isElementVisible(item)) continue;
      if (item.disabled || item.getAttribute("aria-disabled") === "true") continue;
      const txt = `${item.innerText || item.textContent || ""} ${item.getAttribute("aria-label") || ""}`;
      if (/\bNeon\b/i.test(txt)) {
        item.click();
        switched = true;
        break;
      }
    }
    if (switched) {
      await sleep(350);
    } else {
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true }));
      await sleep(120);
    }
  }

  async function submitPrompt(prompt) {
    const composer = findComposer();
    if (!composer) return false;
    await ensureNeonModel();
    const target = findComposer() || composer;
    target.focus();
    if (target.tagName === "TEXTAREA") {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
      if (setter) setter.call(target, prompt);
      else target.value = prompt;
      target.dispatchEvent(new Event("input", { bubbles: true }));
    } else {
      try {
        document.execCommand("selectAll", false, null);
        document.execCommand("insertText", false, prompt);
      } catch {
        target.textContent = prompt;
      }
      target.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: prompt }));
    }
    for (let i = 0; i < 10; i++) {
      await sleep(150);
      const btn = findSendButton();
      if (btn) {
        btn.click();
        return true;
      }
    }
    target.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true })
    );
    return true;
  }

  async function inspectPause() {
    if (checking) return;
    syncPath();
    await refreshPrefs(false);
    dismissRestDialog();
    if (!cachedGoalEnabled) return;
    const curPath = location.pathname || "/";
    if (isHomePath(curPath)) return;
    if (isGenerating()) {
      armCurrentPath();
      return;
    }
    if (Date.now() - lastSentAt < COOLDOWN_MS) return;

    const { node, text, count } = getLastAssistantNodeAndText();
    if (!text) return;
    const tail = text.slice(-400);
    if (!TOOL_LIMIT_RE.some((re) => re.test(tail))) return;
    const key = `${curPath}#${count}:${tail.slice(-180)}`;
    if (armedPath !== curPath) {
      // 未武装（刚进入历史对话）只记基线不自动续跑
      lastHandledKey = key;
      return;
    }
    if (armedLastNode && node === armedLastNode && text === armedLastText) return;
    if (key === lastHandledKey) return;

    checking = true;
    try {
      const reply = await sendBg("goal.check_pause", { text: tail });
      const data = reply && reply.ok ? reply.data : null;
      if (!data || !data.shouldContinue || !data.prompt) return;
      const rawPrompt = String(data.prompt);
      const prefix = await getConnectorPrefix(data.connectorName || "");
      const fullPrompt = rawPrompt.trimStart().startsWith("@") ? rawPrompt : `${prefix}${rawPrompt}`;
      const sent = await submitPrompt(fullPrompt);
      if (sent) {
        lastHandledKey = key;
        lastSentAt = Date.now();
        armedLastNode = node;
        armedLastText = text;
        sendBg("goal.update", { bumpTurn: true }).catch(() => {});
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

  // 用户手动发送消息时武装当前对话路径
  document.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
      const composer = findComposer();
      if (composer && (e.target === composer || composer.contains(e.target))) {
        armCurrentPath();
      }
    }
  }, true);
  document.addEventListener("click", (e) => {
    const btn = e.target?.closest?.('button.send-button, button[aria-label*="Send" i], button[aria-label*="发送"]');
    if (btn && !btn.closest("[data-gemini-bridge-host]")) {
      armCurrentPath();
    }
  }, true);

  const observer = new MutationObserver(() => {
    if (!document.hidden) scheduleInspect();
  });
  if (document.body) {
    observer.observe(document.body, { childList: true, subtree: true, characterData: true });
  }
  setInterval(() => { inspectPause(); }, CHECK_INTERVAL_MS);
})();
