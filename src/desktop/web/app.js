/* Gemini Bridge Desktop — Tauri 2 + WebView2 前端逻辑（Apple HIG 风格界面） */
'use strict';

const TAURI = window.__TAURI__ || {};
const invoke = (cmd, args) => {
  if (!TAURI.core || !TAURI.core.invoke) {
    return Promise.reject(new Error('Tauri 桥接不可用'));
  }
  return TAURI.core.invoke(cmd, args || {});
};
const listen = (evt, cb) => {
  if (TAURI.event && TAURI.event.listen) {
    return TAURI.event.listen(evt, cb).catch(() => {});
  }
  return Promise.resolve();
};

const HOTKEY_LABEL = 'Alt + Shift + G';
const NAV_ITEMS = [
  {
    id: 'overview', label: '概览',
    icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 10.5 12 4l8 6.5V20a1 1 0 0 1-1 1h-4.5v-6h-5v6H5a1 1 0 0 1-1-1z"/></svg>',
  },
  {
    id: 'approvals', label: '审批',
    icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="m8.5 12.2 2.4 2.4 4.6-5"/></svg>',
  },
  {
    id: 'memory', label: '记忆',
    icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M5 4.5h11a3 3 0 0 1 3 3V21H8a3 3 0 0 1-3-3z"/><path d="M5 18a3 3 0 0 1 3-3h11"/><path d="M8.5 8h7"/></svg>',
  },
  {
    id: 'permissions', label: '权限',
    icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="10" width="14" height="10" rx="2"/><path d="M8 10V8a4 4 0 0 1 8 0v2"/><path d="M12 14v2"/></svg>',
  },
  {
    id: 'settings', label: '设置',
    icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h10"/><path d="M18 7h2"/><circle cx="16" cy="7" r="2"/><path d="M4 12h3"/><path d="M11 12h9"/><circle cx="9" cy="12" r="2"/><path d="M4 17h10"/><path d="M18 17h2"/><circle cx="16" cy="17" r="2"/></svg>',
  },
];
const POLICY_LABELS = [
  ['read', '项目只读'],
  ['write', '项目写入'],
  ['delete', '移入回收站'],
  ['command', '项目命令'],
  ['push', 'Git 推送'],
  ['plugin:machine_ops', '全机读写与任意目录命令'],
  ['plugin:web', '内置浏览器与 Web 预览'],
];
const DECISION_CHOICES = [['allow', '允许'], ['ask', '询问'], ['deny', '禁止']];
const KIND_META = {
  pin: ['置顶', 'ok'],
  pitfall: ['避坑', 'warn'],
  asset: ['资产', 'accent'],
  fact: ['事实', 'muted'],
};

const state = {
  cfg: null,
  system: { version: '0.3.1', hotkeyRegistered: null, hotkey: HOTKEY_LABEL },
  dashboard: null,
  approvals: [],
  activities: [],
  lastError: '',
  lastPollHHMM: '',
  page: 'overview',
  selectedProjectId: '',
  autoApprovedCount: 0,
  updateInfo: null,
  updateChecking: false,
  seenApprovalIds: new Set(),
  activeCallIds: new Set(),
  activeCallSince: 0,
  memory: { tab: 'memories', search: '', data: null, loading: false, loaded: false, error: '' },
  pageSig: '',
  polling: false,
  pollTimer: null,
  manualRefresh: false,
  toastTimer: null,
  modalMode: '',
  modalResolve: null,
  modalReturnFocus: null,
  booted: false,
};

/* ---------------- 基础工具 ---------------- */

function esc(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
function errText(e) {
  if (e == null) return '';
  if (typeof e === 'string') return e;
  if (e.message) return String(e.message);
  try { return JSON.stringify(e); } catch (_) { return String(e); }
}
// 把后端 / 网络的技术错误翻译成用户能理解、知道下一步怎么做的话（不暴露原始英文异常）
function friendlyError(e, op = '') {
  const raw = errText(e).trim();
  const lower = raw.toLowerCase();
  if (!raw) return '操作未完成，请稍后重试。';
  if (lower.includes('unknown native operation')) {
    if (op === 'memory.list') return '当前后端版本较旧，暂不支持读取记忆。请更新后端后重试。';
    return '当前后端版本较旧，暂不支持此操作。请更新后端后重试。';
  }
  if (lower.includes('unexpected or missing native message fields') || lower.includes('invalid_request')) {
    return '请求未通过校验，请确认桌面端与后端版本一致后重试。';
  }
  if (lower.includes('invalid cursor') || lower.includes('invalid_cursor')) return '列表已发生变化，请重试。';
  if (raw.includes('Native Host 入口')) return '未找到本机后端入口，请确认 Gemini Bridge 后端已正确安装。';
  if (raw.includes('Native Host') || lower.includes('failed to fill whole buffer') || lower.includes('broken pipe')) {
    return '与本机后端通信中断，请重试；若仍失败，请重启 Gemini Bridge 后端服务。';
  }
  if (lower.includes('failed to fetch') || lower.includes('networkerror') || lower.includes('network error') || lower.includes('load failed')) {
    return '网络连接失败，请检查网络后重试。';
  }
  if (/^http \d+/i.test(raw)) return `服务暂时不可用（${raw}），请稍后重试。`;
  return raw;
}
function hhmm() {
  const d = new Date();
  return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
}
function bridge(op, fields) {
  return invoke('bridge_request', { op, fields: fields || {} });
}
function isPending(a) {
  return (a && a.status ? a.status : 'pending') === 'pending';
}
function displayHotkey(value) {
  return String(value || HOTKEY_LABEL).replace(/\+/g, ' + ');
}
function mentionPrefix(name) {
  const clean = String(name || '').trim().replace(/^@+/, '').trim() || 'Gemini Bridge';
  return '@' + clean + ' ';
}
function compareVersions(a, b) {
  const pa = String(a || '').replace(/^v/i, '').split('-')[0].split('.').map((x) => parseInt(x, 10) || 0);
  const pb = String(b || '').replace(/^v/i, '').split('-')[0].split('.').map((x) => parseInt(x, 10) || 0);
  for (let i = 0; i < 3; i++) {
    const d = (pa[i] || 0) - (pb[i] || 0);
    if (d !== 0) return d > 0 ? 1 : -1;
  }
  return 0;
}
function flatten(s) {
  return String(s || '').replace(/\s+/g, ' ').trim();
}
function snippet(s, n) {
  const t = flatten(s);
  return t.length > n ? t.slice(0, n) + '…' : t;
}

/* ---------------- 主题 / 配置 ---------------- */

function applyTheme() {
  const theme = (state.cfg && state.cfg.theme) || 'auto';
  document.documentElement.setAttribute('data-theme', theme);
}
async function saveConfig(patch) {
  const merged = Object.assign({}, state.cfg, patch);
  try {
    const saved = await invoke('save_config', { config: merged });
    state.cfg = saved;
    return saved;
  } catch (e) {
    toast('保存设置失败：' + friendlyError(e, 'save_config'), 'danger', 4500);
    return state.cfg;
  }
}
async function refreshSystemStatus() {
  try {
    const s = await invoke('get_system_status');
    if (s && typeof s === 'object') state.system = Object.assign({}, state.system, s);
  } catch (_) { /* ignore */ }
}

/* ---------------- Toast / 声音 ---------------- */

function toast(text, tone = 'ok', duration = 2800) {
  const el = document.getElementById('toast');
  if (!el) return;
  const msg = el.querySelector('.msg');
  el.className = 'toast ' + (tone === 'ok' ? 'ok' : tone);
  if (msg) msg.textContent = text;
  el.hidden = false;
  void el.offsetWidth;
  el.classList.add('show');
  clearTimeout(state.toastTimer);
  // 出错信息稍作停留；时间到后自动淡出，也可点击提示立即关闭
  const ms = tone === 'danger' ? Math.max(duration, 4500) : duration;
  state.toastTimer = setTimeout(hideToast, ms);
}
function hideToast() {
  const el = document.getElementById('toast');
  if (!el) return;
  clearTimeout(state.toastTimer);
  el.classList.remove('show');
  setTimeout(() => { if (!el.classList.contains('show')) el.hidden = true; }, 200);
}

let audioCtx = null;
function playChime(level = 'normal', volume = 80) {
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    audioCtx = audioCtx || new AC();
    if (audioCtx.state === 'suspended') audioCtx.resume();
    const notes = level === 'high'
      ? [[660, 0.09], [880, 0.09], [1174.66, 0.14]]
      : (level === 'done' ? [[523.25, 0.08], [659.25, 0.08], [783.99, 0.15]] : [[587.33, 0.10], [880, 0.14]]);
    const gainBase = Math.max(0.0001, (Number(volume) || 0) / 100 * 0.22);
    let t = audioCtx.currentTime + 0.01;
    for (const [freq, dur] of notes) {
      const osc = audioCtx.createOscillator();
      const g = audioCtx.createGain();
      osc.type = 'sine';
      osc.frequency.value = freq;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(gainBase, t + 0.015);
      g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
      osc.connect(g);
      g.connect(audioCtx.destination);
      osc.start(t);
      osc.stop(t + dur + 0.02);
      t += dur;
    }
  } catch (_) { /* 音频不可用时静默 */ }
}

/* ---------------- 模态框 ---------------- */

function hideModal(result) {
  const backdrop = document.getElementById('backdrop');
  const dialog = document.getElementById('dialog');
  backdrop.hidden = true;
  dialog.innerHTML = '';
  dialog.className = 'dialog';
  dialog.removeAttribute('role');
  dialog.removeAttribute('aria-modal');
  dialog.removeAttribute('aria-labelledby');
  dialog.removeAttribute('aria-describedby');
  const mode = state.modalMode;
  state.modalMode = '';
  const resolve = state.modalResolve;
  state.modalResolve = null;
  const back = state.modalReturnFocus;
  state.modalReturnFocus = null;
  if (mode === 'confirm' && resolve) resolve(Boolean(result));
  if (back && typeof back.focus === 'function' && document.contains(back)) {
    setTimeout(() => { try { back.focus(); } catch (_) { /* ignore */ } }, 0);
  }
}

function confirmDialog({ title, message, confirmLabel = '确定', destructive = false }) {
  return new Promise((resolve) => {
    const backdrop = document.getElementById('backdrop');
    const dialog = document.getElementById('dialog');
    state.modalReturnFocus = document.activeElement;
    state.modalMode = 'confirm';
    state.modalResolve = resolve;
    dialog.className = 'dialog';
    dialog.setAttribute('role', 'alertdialog');
    dialog.setAttribute('aria-modal', 'true');
    dialog.setAttribute('aria-labelledby', 'dialogTitle');
    dialog.setAttribute('aria-describedby', 'dialogMessage');
    dialog.innerHTML = `
      <h3 class="dialog-title" id="dialogTitle">${esc(title)}</h3>
      <p class="dialog-message" id="dialogMessage">${esc(message)}</p>
      <div class="dialog-actions">
        <button class="btn secondary sm" data-dialog="cancel">取消</button>
        <button class="btn ${destructive ? 'destructive' : 'primary'} sm" data-dialog="ok">${esc(confirmLabel)}</button>
      </div>`;
    backdrop.hidden = false;
    dialog.querySelector('[data-dialog="cancel"]').onclick = () => hideModal(false);
    dialog.querySelector('[data-dialog="ok"]').onclick = () => hideModal(true);
    setTimeout(() => {
      const target = destructive ? dialog.querySelector('[data-dialog="cancel"]') : dialog.querySelector('[data-dialog="ok"]');
      if (target) target.focus();
    }, 30);
  });
}

function openMemoryEditor(rec) {
  const backdrop = document.getElementById('backdrop');
  const dialog = document.getElementById('dialog');
  state.modalReturnFocus = document.activeElement;
  state.modalMode = 'editor';
  state.modalResolve = null;
  const editing = Boolean(rec && rec.id);
  const kinds = [['pin', '置顶'], ['pitfall', '避坑'], ['asset', '资产'], ['fact', '事实']];
  dialog.className = 'dialog wide';
  dialog.setAttribute('role', 'dialog');
  dialog.setAttribute('aria-modal', 'true');
  dialog.setAttribute('aria-labelledby', 'dialogTitle');
  dialog.innerHTML = `
    <h3 class="dialog-title" id="dialogTitle">${editing ? '编辑记忆' : '新建记忆'}</h3>
    <div class="form-field">
      <label for="mTitle">标题</label>
      <input class="input" id="mTitle" maxlength="120" placeholder="简短明确的标题" value="${esc(rec ? rec.title : '')}">
    </div>
    <div class="form-field">
      <label for="mContent">正文</label>
      <textarea class="input" id="mContent" rows="7" placeholder="规则、路径约定、踩坑结论…">${esc(rec ? rec.content : '')}</textarea>
    </div>
    <div class="form-grid">
      <div class="form-field">
        <label for="mKind">类型</label>
        <select class="input" id="mKind">
          ${kinds.map(([v, l]) => `<option value="${v}" ${(rec && rec.kind === v) || (!rec && v === 'pin') ? 'selected' : ''}>${l}</option>`).join('')}
        </select>
      </div>
      <div class="form-field">
        <label for="mProject">项目库</label>
        <input class="input" id="mProject" placeholder="global" value="${esc(rec ? rec.project : 'global')}">
      </div>
    </div>
    <div class="form-field">
      <label for="mTags">标签（逗号分隔）</label>
      <input class="input" id="mTags" placeholder="ui,资产" value="${esc(rec && Array.isArray(rec.tags) ? rec.tags.join(', ') : '')}">
    </div>
    <div class="form-field">
      <label for="mRefs">关联文件路径（每行一个）</label>
      <textarea class="input" id="mRefs" rows="2" placeholder="D:\\path\\to\\file">${esc(rec && Array.isArray(rec.refs) ? rec.refs.join('\n') : '')}</textarea>
    </div>
    <div class="form-error" id="mError" role="alert"></div>
    <div class="dialog-actions">
      <button class="btn secondary sm" id="mCancel">取消</button>
      <button class="btn primary sm" id="mSave">${editing ? '保存修改' : '保存记忆'}</button>
    </div>`;
  backdrop.hidden = false;
  const errEl = dialog.querySelector('#mError');
  const saveBtn = dialog.querySelector('#mSave');
  let saving = false;
  dialog.querySelector('#mCancel').onclick = () => hideModal(false);
  const save = async () => {
    if (saving) return;
    const titleEl = dialog.querySelector('#mTitle');
    const contentEl = dialog.querySelector('#mContent');
    const title = titleEl.value.trim();
    const content = contentEl.value.trim();
    if (!title) { errEl.textContent = '请填写记忆标题。'; titleEl.focus(); return; }
    if (!content) { errEl.textContent = '请填写记忆正文。'; contentEl.focus(); return; }
    const kind = dialog.querySelector('#mKind').value;
    const project = dialog.querySelector('#mProject').value.trim() || 'global';
    const tags = dialog.querySelector('#mTags').value.trim();
    const refs = dialog.querySelector('#mRefs').value.split(/\r?\n/).map((x) => x.trim()).filter(Boolean);
    const payload = { title, content, kind, project, tags, refs };
    if (editing) payload.id = rec.id;
    saving = true;
    saveBtn.disabled = true;
    saveBtn.textContent = '保存中…';
    try {
      errEl.textContent = '';
      await bridge('memory.save', payload);
      hideModal(true);
      toast(editing ? '记忆已更新' : '记忆已保存', 'ok');
      await loadMemory(true);
      await refreshAndRender(false);
      if (state.page === 'memory') renderMemoryList();
    } catch (e) {
      errEl.textContent = '保存失败：' + friendlyError(e, 'memory.save');
      saveBtn.disabled = false;
      saveBtn.textContent = editing ? '保存修改' : '保存记忆';
      saving = false;
    }
  };
  saveBtn.onclick = save;
  dialog.querySelectorAll('input').forEach((input) => {
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); save(); }
    });
  });
  setTimeout(() => {
    const t = dialog.querySelector('#mTitle');
    if (t) t.focus();
  }, 30);
}

/* ---------------- 后端数据 ---------------- */

async function fetchBackend() {
  let dash = null;
  try {
    dash = await bridge('dashboard.get');
    state.lastError = '';
  } catch (e) {
    state.lastError = friendlyError(e, 'dashboard.get');
    state.dashboard = null;
    state.approvals = [];
    state.activities = [];
    return;
  }
  state.dashboard = dash;
  const svc = (dash && dash.service) || {};
  if (svc.state === 'ready') {
    let pending = [];
    try {
      const a = await bridge('approvals.list');
      pending = (a.items || []).filter(isPending);
    } catch (e) {
      state.lastError = friendlyError(e, 'approvals.list');
    }
    if (state.cfg.autoApproveAll && pending.length) {
      let lastApproved = null;
      for (const item of pending) {
        if (!item || !item.id) continue;
        try {
          await bridge('approvals.decide', { id: item.id, decision: 'allow_once' });
          state.autoApprovedCount += 1;
          lastApproved = item;
        } catch (_) { /* 下一轮再试 */ }
      }
      if (lastApproved) {
        const label = snippet(lastApproved.summary || lastApproved.action || '本机操作', 26);
        toast('已自动放行：' + label, 'ok', 1800);
      }
      try {
        const a2 = await bridge('approvals.list');
        pending = (a2.items || []).filter(isPending);
      } catch (_) { /* ignore */ }
    }
    state.approvals = pending;
    try {
      const act = await bridge('activity.list');
      state.activities = (act.items || []).slice(0, 20);
    } catch (_) { /* ignore */ }
  } else {
    state.approvals = [];
    state.activities = [];
  }
  const projs = dash.projects || [];
  if (projs.length && !projs.some((p) => p.id === state.selectedProjectId)) {
    const def = projs.find((p) => p.isDefault) || projs[0];
    state.selectedProjectId = def ? def.id : '';
  }
  handleApprovalNotifications();
  handleTaskDoneChime();
}

function handleApprovalNotifications() {
  const ids = new Set(state.approvals.map((a) => String(a.id || '')).filter(Boolean));
  const newIds = [...ids].filter((id) => !state.seenApprovalIds.has(id));
  state.seenApprovalIds = ids;
  if (!newIds.length) return;
  const first = state.approvals.find((a) => newIds.includes(String(a.id))) || state.approvals[0];
  if (state.cfg.soundEnabled) {
    const riskHigh = first && (String(first.impact || '').toLowerCase() === 'high' || String(first.impact || '').toLowerCase() === 'critical' || String(first.action || '').startsWith('machine_') || ['delete', 'push', 'power'].includes(String(first.action || '')));
    playChime(riskHigh ? 'high' : 'normal', state.cfg.soundVolume);
  }
  const summary = snippet((first && (first.summary || first.action)) || '本机操作', 64);
  invoke('notify_if_hidden', { title: 'Gemini Bridge · 待审批', body: summary }).catch(() => {});
  if (state.booted && state.page !== 'approvals') toast('有新的本机操作待确认', 'warn', 2400);
}

function handleTaskDoneChime() {
  const calls = (state.dashboard && state.dashboard.activeCalls) || [];
  const ids = new Set(calls.map((c) => String(c.id || c.action || '')));
  const now = Date.now();
  if (ids.size) {
    if (!state.activeCallIds.size) state.activeCallSince = now;
    state.activeCallIds = ids;
    return;
  }
  if (state.activeCallIds.size) {
    const elapsed = now - state.activeCallSince;
    state.activeCallIds = new Set();
    state.activeCallSince = 0;
    if (elapsed >= 2000 && state.approvals.length === 0 && state.cfg.taskDoneSound) {
      playChime('done', state.cfg.soundVolume);
      toast('本机工具任务已完成', 'ok', 2400);
    }
  }
}

async function refreshAndRender(force) {
  await fetchBackend();
  state.lastPollHHMM = hhmm();
  renderNav();
  renderPage(Boolean(force));
}

async function pollTick() {
  if (state.polling) return;
  state.polling = true;
  try {
    await fetchBackend();
    state.lastPollHHMM = hhmm();
    state.manualRefresh = false;
    state.lastPollHHMM = hhmm();
    state.booted = true;
    renderNav();
    renderPage(false);
  } finally {
    state.polling = false;
    const interval = state.cfg.autoApproveAll ? 600 : (state.approvals.length ? 1000 : 1800);
    clearTimeout(state.pollTimer);
    state.pollTimer = setTimeout(pollTick, interval);
  }
}

async function manualRefresh() {
  state.manualRefresh = true;
  if (state.polling) return;
  clearTimeout(state.pollTimer);
  if (state.manualRefresh && !state.booted) {
    await pollTick();
    return;
  }
  state.pollTimer = setTimeout(pollTick, 0);
}

/* ---------------- 导航与页面渲染 ---------------- */

function renderNav() {
  const ready = Boolean(state.dashboard && state.dashboard.service && state.dashboard.service.state === 'ready' && !state.lastError);
  const checking = !state.dashboard && !state.lastError;
  const sub = document.getElementById('sideStatus');
  if (sub) {
    sub.textContent = `桌面伴侣 v${state.system.version} · ${ready ? '已连接' : (checking ? '连接中…' : '未连接')}`;
    sub.className = 'sub ' + (ready ? 'ok' : (checking ? '' : 'err'));
  }
  const nav = document.getElementById('nav');
  if (!nav) return;
  nav.innerHTML = NAV_ITEMS.map((item) => {
    const selected = state.page === item.id ? ' selected' : '';
    const badge = item.id === 'approvals' && state.approvals.length
      ? `<span class="nav-badge">${state.approvals.length > 99 ? '99+' : state.approvals.length}</span>` : '';
    const aria = state.page === item.id ? ' aria-current="page"' : '';
    return `<button type="button" class="nav-item${selected}" data-page="${item.id}"${aria}>${item.icon}<span class="label">${item.label}</span>${badge}</button>`;
  }).join('');
}

function go(page) {
  if (!NAV_ITEMS.some((n) => n.id === page)) return;
  const changed = state.page !== page;
  state.page = page;
  state.pageSig = '';
  renderNav();
  const scrollEl = document.getElementById('scroll');
  if (changed && scrollEl) scrollEl.scrollTop = 0;
  renderPage(true);
  if (page === 'memory') {
    loadMemory(state.memory.loaded).then(() => { if (state.page === 'memory') renderMemoryList(); });
  }
  if (page === 'settings') {
    refreshSystemStatus().then(() => { if (state.page === 'settings') renderPage(true); });
  }
}

function pageSignature() {
  const d = state.dashboard || {};
  const svc = d.service || {};
  const mi = d.memoryInfo || {};
  const base = [
    state.page,
    svc.state || '',
    state.lastError,
    state.updateChecking,
    state.updateInfo ? JSON.stringify(state.updateInfo) : '',
    state.cfg ? state.cfg.autoApproveAll : '',
    state.system.hotkeyRegistered,
    state.system.version,
  ].join('|');
  if (state.page === 'overview') {
    return [base,
      state.approvals.map((a) => a.id).join(','),
      (d.activeCalls || []).map((c) => c.id || c.action).join(','),
      state.activities.slice(0, 5).map((a) => `${a.id || a.seq}:${a.status}`).join(','),
      state.selectedProjectId, mi.memoryCount, state.cfg.pasteDirectlyIntoGemini, state.cfg.hotkeyEnabled,
      state.autoApprovedCount, state.lastPollHHMM,
    ].join('|');
  }
  if (state.page === 'approvals') {
    return base + '|' + state.approvals.map((a) => `${a.id}:${a.status || 'pending'}`).join('|');
  }
  if (state.page === 'memory') {
    return [base, state.memory.tab, mi.enabled, mi.memoryCount, mi.checkpointCount,
      state.memory.data ? (state.memory.data.memories || []).length + ':' + (state.memory.data.checkpoints || []).length : ''].join('|');
  }
  if (state.page === 'permissions') {
    const pols = d.policies || [];
    const projs = d.projects || [];
    return [base, state.selectedProjectId,
      pols.map((p) => `${p.projectId}:${p.revision}`).join(','),
      projs.map((p) => p.id).join(','), state.autoApprovedCount].join('|');
  }
  if (state.page === 'settings') {
    const c = state.cfg || {};
    return [base, c.connectorName, c.hotkeyEnabled, c.pasteDirectlyIntoGemini, c.soundEnabled,
      c.taskDoneSound, c.autoCheckUpdates, c.theme, c.soundVolume].join('|');
  }
  return base;
}

function syncPageSig() {
  state.pageSig = pageSignature();
}

function renderPage(force) {
  if (!state.cfg) return;
  const sig = pageSignature();
  if (!force && sig === state.pageSig) return;
  const pageEl = document.getElementById('page');
  const scrollEl = document.getElementById('scroll');
  if (!pageEl) return;
  const top = scrollEl ? scrollEl.scrollTop : 0;
  const builders = {
    overview: overviewHTML,
    approvals: approvalsHTML,
    memory: memoryHTML,
    permissions: permissionsHTML,
    settings: settingsHTML,
  };
  const builder = builders[state.page] || overviewHTML;
  pageEl.innerHTML = builder();
  state.pageSig = pageSignature();
  if (scrollEl) scrollEl.scrollTop = top;
  if (state.page === 'memory') renderMemoryList();
}

function pageHeader(title, sub, actionsHTML = '') {
  return `<div class="page-head"><div><h1 class="page-title">${esc(title)}</h1>${sub ? `<p class="page-sub">${esc(sub)}</p>` : ''}</div>${actionsHTML ? `<div class="page-actions">${actionsHTML}</div>` : ''}</div>`;
}

/* ---------------- 概览页 ---------------- */

function overviewHTML() {
  const d = state.dashboard || {};
  const svc = d.service || {};
  const mi = d.memoryInfo || {};
  const projects = d.projects || [];
  const proj = projects.find((p) => p.id === state.selectedProjectId) || projects.find((p) => p.isDefault) || projects[0];
  const projName = (proj && proj.id) || '未登记项目';
  const active = d.activeCalls || [];
  const ready = svc.state === 'ready' && !state.lastError;
  const checking = !state.dashboard && !state.lastError;
  let dotClass = 'danger', title = '未连接到本机服务', desc = state.lastError || '请确认 GeminiBridgeMCPService 服务正在运行（端口 47645），稍后会自动重试。';
  if (checking) {
    dotClass = 'accent pulse';
    title = '正在连接本机服务';
    desc = '正在读取本机 MCP 服务状态…';
  } else if (state.approvals.length) {
    dotClass = 'warn';
    title = `等待确认（${state.approvals.length} 项）`;
    desc = '允许或拒绝后，Gemini 才会继续执行本机操作。';
  } else if (active.length) {
    dotClass = 'accent';
    title = `正在执行：${String(active[0].action || '本机操作').slice(0, 16)}`;
    desc = 'Gemini 正在调用本机工具，结束后这里会自动更新。';
  } else if (ready) {
    dotClass = '';
    title = '已连接';
    desc = `当前项目 ${projName} · 通道 native_stdio · 本机 MCP 服务运行正常。`;
  }
  const hint = state.cfg.hotkeyEnabled ? `全局热键 ${displayHotkey(state.system.hotkey)}` : '热键已关闭';
  const actions = `${!ready ? '<button class="btn secondary" data-action="manual-refresh">重新连接</button>' : ''}<button class="btn primary" data-action="paste-mention">贴 @ 到 Gemini</button>`;
  let approvalsPreview = '';
  if (state.approvals.length) {
    approvalsPreview = `<div class="section-title">需要确认<span class="hint">${state.approvals.length > 1 ? `共 ${state.approvals.length} 项` : ''}</span></div>` +
      approvalCardHTML(state.approvals[0]) +
      (state.approvals.length > 1 ? '<button class="btn tinted sm" data-page="approvals" style="margin-bottom:14px">查看全部待审批</button>' : '');
  }
  let activityHTML = '';
  if (!state.activities.length) {
    activityHTML = '<div class="card flush"><div class="empty-inline">暂无本机工具调用记录。在 Gemini 桌面端输入 @Gemini Bridge 调用本机工具后，记录会显示在这里。</div></div>';
  } else {
    const rows = state.activities.slice(0, 5).map((item) => activityRowHTML(item)).join('');
    activityHTML = `<div class="card flush">${rows}</div>`;
  }
  return `${pageHeader('概览', '查看本机服务状态，并向 Gemini 桌面端发送指令。')}
    <div class="card status-card">
      <div class="status-left">
        <div class="status-top"><span class="status-dot ${dotClass}"></span><span class="status-title">${esc(title)}</span></div>
        <div class="status-desc">${esc(desc)}</div>
      </div>
      <div class="status-actions">
        <div class="status-actions-row">${actions}</div>
        <div class="hotkey-hint">${esc(hint)}</div>
      </div>
    </div>
    <div class="tiles">
      <div class="tile"><div class="label">待审批</div><div class="value-row"><span class="value">${state.approvals.length}</span><span class="unit">项</span></div></div>
      <div class="tile"><div class="label">近期工具调用</div><div class="value-row"><span class="value">${state.activities.length}</span><span class="unit">次</span></div></div>
      <div class="tile"><div class="label">记忆</div><div class="value-row"><span class="value">${Number(mi.memoryCount || 0)}</span><span class="unit">条</span></div></div>
    </div>
    ${approvalsPreview}
    <div class="section-title">最近活动<span class="hint">${state.lastPollHHMM ? `更新于 ${state.lastPollHHMM}` : ''}</span><span class="spacer"></span><button class="btn ghost sm" data-action="manual-refresh">刷新</button></div>
    ${activityHTML}`;
}

function activityRowHTML(item) {
  const map = {
    succeeded: ['成功', 'ok'], failed: ['失败', 'danger'], denied: ['已拒绝', 'danger'], running: ['执行中', 'accent'],
  };
  const st = String(item.status || '');
  const [stText, stCls] = map[st] || [st || '完成', 'muted'];
  const summary = flatten(item.summary || '');
  return `<div class="activity-row">
    <div class="activity-top"><span class="mono activity-action">${esc(item.action || 'tool')}</span><span class="status-text ${stCls}">${esc(stText)}</span></div>
    ${summary ? `<div class="activity-summary">${esc(snippet(summary, 110))}</div>` : ''}
  </div>`;
}

/* ---------------- 审批页 ---------------- */

function approvalRisk(a) {
  const action = String((a && a.action) || '');
  const impact = String((a && a.impact) || '').toLowerCase();
  if (['high', 'critical'].includes(impact) || action.startsWith('machine_') || ['delete', 'push', 'power'].includes(action)) {
    return ['高权限操作', 'danger'];
  }
  return ['需要本机确认', ''];
}

function approvalCardHTML(a) {
  const [riskLabel, riskCls] = approvalRisk(a);
  const targets = (a.targets || []).slice(0, 4).join('\n');
  const options = (a.allowOptions && a.allowOptions.length ? a.allowOptions : [{ decision: 'allow_once', label: '允许一次' }]).slice(0, 2);
  const buttons = options.map((opt, idx) => {
    const dec = String(opt.decision || 'allow_once');
    const label = String(opt.label || (idx === 0 ? '允许一次' : '允许全部'));
    return `<button class="btn ${idx === 0 ? 'primary' : 'tinted'} sm" data-action="approve" data-id="${esc(a.id || '')}" data-decision="${esc(dec)}">${esc(label)}</button>`;
  }).join('');
  return `<div class="card" data-approval-id="${esc(a.id || '')}">
    <div class="approval-head">
      <span class="badge ${riskCls}">${esc(riskLabel)}</span>
      <span class="mono approval-action">${esc(a.action || '')}</span>
      ${state.approvals.length > 1 ? `<span class="approval-count">共 ${state.approvals.length} 项待确认</span>` : ''}
    </div>
    <div class="approval-summary">${esc(a.summary || '请求执行本机操作')}</div>
    ${targets ? `<div class="approval-targets">${esc(targets)}</div>` : ''}
    <div class="approval-actions">
      ${buttons}<span class="spacer"></span>
      <button class="btn destructive sm" data-action="approve" data-id="${esc(a.id || '')}" data-decision="deny">拒绝</button>
    </div>
  </div>`;
}

function approvalsHTML() {
  const header = pageHeader('审批', '以下本机操作正在等待你的确认。允许后 Gemini 才会继续执行。');
  if (!state.approvals.length) {
    return header + `<div class="card empty-card">
      <div class="empty-title">没有待审批的操作</div>
      <div class="empty-desc">需要你确认的本机工具调用会出现在这里，并会播放提示音提醒。</div>
      <button class="btn secondary sm" data-page="permissions">打开权限设置</button>
    </div>`;
  }
  return header + state.approvals.map((a) => approvalCardHTML(a)).join('');
}

/* ---------------- 记忆页 ---------------- */

function memoryInfo() {
  return (state.dashboard && state.dashboard.memoryInfo) || (state.memory.data && state.memory.data.memoryInfo) || {};
}

async function loadMemory(force = false) {
  if (state.memory.loading) return;
  if (state.memory.loaded && !force && !state.memory.error) return;
  state.memory.loading = true;
  state.memory.error = '';
  if (state.page === 'memory') renderMemoryList();
  try {
    const data = await bridge('memory.list', { limit: 300 });
    state.memory.data = data || { memories: [], projects: [], checkpoints: [], memoryInfo: {} };
    state.memory.loaded = true;
    state.memory.error = '';
  } catch (e) {
    state.memory.error = friendlyError(e, 'memory.list');
  } finally {
    state.memory.loading = false;
    if (state.page === 'memory') renderMemoryList();
  }
}

function memoryHTML() {
  const mi = memoryInfo();
  const enabled = mi.enabled !== false;
  const header = pageHeader('记忆', '浏览、搜索并一键注入项目记忆与检查点快照。',
    '<button class="btn secondary sm" data-action="mem-open-dir">记忆文件夹</button><button class="btn primary sm" data-action="mem-new">新建记忆</button>');
  const tabs = [['memories', '记忆'], ['checkpoints', '快照'], ['projects', '项目包']].map(([v, l]) =>
    `<button role="tab" aria-selected="${state.memory.tab === v}" class="${state.memory.tab === v ? 'selected' : ''}" data-mem-tab="${v}">${l}</button>`).join('');
  return `${header}
    <div class="toolbar">
      <div class="search-box">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.2-4.2"/></svg>
        <input class="input" id="memSearch" type="search" aria-label="搜索记忆" placeholder="搜索记忆标题、正文或路径…" value="${esc(state.memory.search)}">
      </div>
      <div class="seg" role="tablist" aria-label="记忆视图">${tabs}</div>
    </div>
    <div id="memList"></div>
    <div class="card">
      <div class="mem-active-row">
        <div>
          <div class="mem-active-title">自动防失忆</div>
          <div class="mem-active-desc">开启后会在会话中自动维护记忆与检查点。</div>
        </div>
        <div class="mem-active-controls">
          <button class="btn secondary sm" data-action="mem-change-dir">更改位置</button>
          <button class="btn secondary sm" data-action="mem-compact">/compact 存档</button>
          <button class="switch ${enabled ? 'on' : ''}" role="switch" aria-checked="${enabled}" aria-label="自动防失忆" data-action="mem-toggle-auto"><span class="knob"></span></button>
        </div>
      </div>
    </div>`;
}

function renderMemoryList() {
  const listEl = document.getElementById('memList');
  if (!listEl) return;
  if (state.memory.loading && !state.memory.loaded) {
    listEl.innerHTML = `<div class="card state-card"><div class="state-loading"><span class="spinner" aria-hidden="true"></span><span>正在读取记忆…</span></div></div>`;
    return;
  }
  if (state.memory.error && !state.memory.loaded) {
    listEl.innerHTML = `<div class="card state-card">
      <div class="state-title">无法读取记忆</div>
      <div class="state-desc">${esc(state.memory.error)}</div>
      <button class="btn primary sm" data-action="mem-retry">重试</button>
    </div>`;
    return;
  }
  const data = state.memory.data || { memories: [], checkpoints: [], projects: [] };
  const q = state.memory.search.trim().toLowerCase();
  const tab = state.memory.tab;
  const matches = (parts) => !q || parts.join(' ').toLowerCase().includes(q);
  const errBanner = state.memory.error
    ? `<div class="inline-error" role="alert"><span>${esc(state.memory.error)}</span><button class="btn ghost sm" data-action="mem-retry">重试</button></div>`
    : '';
  const clearBtn = q ? '<button class="btn secondary sm" data-action="mem-clear-search">清除搜索</button>' : '';
  let out = errBanner;
  if (tab === 'checkpoints') {
    const items = (data.checkpoints || []).filter((c) => matches([c.id, c.title, c.workspace, c.preview]));
    if (!items.length) {
      out += `<div class="card empty-card"><div class="empty-title">${q ? '没有匹配的检查点快照' : '暂无检查点快照'}</div><div class="empty-desc">${q ? '换一个关键词试试。' : '可在下方点击「/compact 存档」生成检查点。'}</div>${clearBtn}</div>`;
      listEl.innerHTML = out;
      return;
    }
    out += items.slice(0, 40).map((c) => `<div class="card">
      <div class="mem-card-head">
        <div class="mem-meta"><span class="mem-kind accent">${c.auto ? '自动快照' : '检查点'}</span><span>${esc(String(c.createdAt || '').slice(0, 16))}</span></div>
        <div class="mem-actions">
          <button class="btn ghost sm" data-action="ck-delete" data-id="${esc(c.id)}">删除</button>
          <button class="btn secondary sm" data-action="ck-inject" data-id="${esc(c.id)}">注入</button>
          <button class="btn tinted sm" data-action="ck-inject-new" data-id="${esc(c.id)}">新对话</button>
        </div>
      </div>
      <div class="mem-title">${esc(c.title || c.id)}</div>
      ${c.preview ? `<div class="mem-snippet">${esc(snippet(c.preview, 110))}</div>` : ''}
    </div>`).join('');
    listEl.innerHTML = out;
    return;
  }
  if (tab === 'projects') {
    let items = data.projects || [];
    if (q) items = items.filter((p) => String(p.name || '').toLowerCase().includes(q));
    if (!items.length) {
      out += `<div class="card empty-card"><div class="empty-title">${q ? '没有匹配的项目记忆库' : '还没有项目记忆库'}</div><div class="empty-desc">${q ? '换一个关键词试试。' : '在 Gemini 中保存记忆后会自动按项目分组。'}</div>${clearBtn}</div>`;
      listEl.innerHTML = out;
      return;
    }
    out += items.slice(0, 30).map((p) => `<div class="card">
      <div class="mem-active-row">
        <div><div class="mem-title" style="margin:0">${esc(p.name)}</div><div class="mem-snippet" style="margin-top:3px">共 ${Number(p.count || 0)} 条记忆</div></div>
        <div class="mem-active-controls">
          <button class="btn secondary sm" data-action="proj-inject" data-project="${esc(p.name)}">注入当前</button>
          <button class="btn tinted sm" data-action="proj-inject-new" data-project="${esc(p.name)}">新对话注入</button>
        </div>
      </div>
    </div>`).join('');
    listEl.innerHTML = out;
    return;
  }
  const items = (data.memories || []).filter((m) => {
    const tags = Array.isArray(m.tags) ? m.tags : (m.tags ? String(m.tags).split(/[,，]/) : []);
    return matches([m.title, m.content, m.project, tags.join(' '), (m.refs || []).join(' ')]);
  });
  if (!items.length) {
    out += `<div class="card empty-card"><div class="empty-title">${q ? '没有匹配的记忆' : '还没有记忆'}</div><div class="empty-desc">${q ? '换一个关键词试试，或按 Esc 清空搜索。' : '点击右上角「新建记忆」创建第一条本地记忆。'}</div>${clearBtn}</div>`;
    listEl.innerHTML = out;
    return;
  }
  out += items.slice(0, 40).map((m) => {
    const [label, tone] = KIND_META[m.kind] || KIND_META.fact;
    const tags = Array.isArray(m.tags) ? m.tags : (m.tags ? String(m.tags).split(/[,，]/).map((x) => x.trim()).filter(Boolean) : []);
    return `<div class="card">
      <div class="mem-card-head">
        <div class="mem-meta"><span class="mem-kind ${tone}">${label}</span><span>${esc(String(m.project || 'global').slice(0, 18))}</span></div>
        <div class="mem-actions">
          <button class="btn ghost sm" data-action="mem-edit" data-id="${esc(m.id)}">编辑</button>
          <button class="btn ghost sm" data-action="mem-delete" data-id="${esc(m.id)}">删除</button>
          <button class="btn secondary sm" data-action="mem-inject" data-id="${esc(m.id)}">注入</button>
          <button class="btn tinted sm" data-action="mem-inject-new" data-id="${esc(m.id)}">新对话</button>
        </div>
      </div>
      <div class="mem-title">${esc(m.title || '')}</div>
      <div class="mem-snippet">${esc(snippet(m.content || '', 100))}</div>
      ${tags.length ? `<div class="mem-tags">标签：${esc(tags.join('、'))}</div>` : ''}
    </div>`;
  }).join('');
  listEl.innerHTML = out;
}

function buildMemoriesPrompt(records) {
  const prefix = mentionPrefix(state.cfg.connectorName);
  if (!records || !records.length) return `${prefix}请先调用 machine_memory_recall 检索当前项目的长期记忆后继续。`;
  const header = `${prefix}以下是我从本机记忆库主动注入的上下文记忆（共 ${records.length} 条）。请直接吸收并严格遵守其中的规则、路径与经验，完成后简短确认「已加载记忆」即可等待我下一步指令：\n`;
  const parts = [header];
  let used = header.length;
  const maxTotal = 5500;
  records.forEach((rec, idx) => {
    const [label] = KIND_META[rec.kind] || KIND_META.fact;
    const meta = `[${label} | 项目: ${rec.project || 'global'}]`;
    const lines = [`\n### ${idx + 1}. ${rec.title || ''} ${meta}`];
    if (rec.tags && rec.tags.length) lines.push(`标签：${rec.tags.join(', ')}`);
    if (rec.refs && rec.refs.length) lines.push('关联文件：' + rec.refs.slice(0, 5).join(' ; '));
    const remaining = maxTotal - used - 240;
    if (remaining <= 120) {
      lines.push(`（内容精简，详情可调 machine_memory_recall 搜索「${rec.title || ''}」）`);
      parts.push(lines.join('\n'));
      return;
    }
    let body = String(rec.content || '').trim();
    if (body.length > remaining) body = body.slice(0, remaining) + `\n...(已截断，完整内容可调 machine_memory_recall 搜索「${rec.title || ''}」)`;
    lines.push(body);
    const chunk = lines.join('\n');
    parts.push(chunk);
    used += chunk.length;
  });
  return parts.join('\n') + '\n';
}

function buildCompactPrompt() {
  const prefix = mentionPrefix(state.cfg.connectorName);
  return `${prefix}请立刻调用 \`machine_checkpoint_save\` 把当前会话进度整理为本地检查点存档（包含：已完成改动、核心决策与约束、未完成待办、涉及文件路径与下次续接指令），完成后只返回检查点编号与简短摘要。`;
}

async function pasteAction(text, label, newChat = false) {
  try {
    const msg = await invoke('paste_to_gemini', {
      text,
      newChat: Boolean(newChat),
      paste: Boolean(state.cfg.pasteDirectlyIntoGemini),
    });
    toast(`${label}：${msg}`, 'ok', 3200);
  } catch (e) {
    toast(`${label} 失败：${friendlyError(e)}`, 'danger', 3600);
  }
}

async function injectCheckpoint(ckId, newChat) {
  const data = state.memory.data || {};
  const ck = (data.checkpoints || []).find((c) => c.id === ckId);
  if (!ck) { toast('未找到该检查点', 'danger'); return; }
  const prefix = mentionPrefix(state.cfg.connectorName);
  const wsNote = ck.workspace ? `（工作区：${ck.workspace}）` : '';
  try {
    if (Number(ck.chars || 0) > 3200) {
      const prompt = `${prefix}请调用 machine_load_checkpoint(checkpoint_id="${ck.id}") 读取交接检查点「${ck.title || ck.id}」${wsNote}，然后简明总结当前进度与下一步计划，等待我指示继续。\n快照摘要：${String(ck.preview || '').slice(0, 300)}\n`;
      await pasteAction(prompt, `快照·${String(ck.title || ck.id).slice(0, 12)}`, newChat);
      return;
    }
    const res = await bridge('memory.checkpoint_read', { id: ck.id, maxChars: 3200 });
    const body = String((res && res.body) || ck.preview || '');
    const prompt = `${prefix}以下是我从本机检查点「${ck.title || ck.id}」（ID: ${ck.id}）${wsNote}注入的交接上下文，请直接恢复状态、简明复述下一步计划并等待我继续指令：\n\n${body}\n`;
    await pasteAction(prompt, `快照·${String(ck.title || ck.id).slice(0, 12)}`, newChat);
  } catch (e) {
    toast('读取检查点失败：' + friendlyError(e), 'danger', 3600);
  }
}

async function injectMemory(memId, newChat) {
  const data = state.memory.data || {};
  const rec = (data.memories || []).find((m) => m.id === memId);
  if (!rec) { toast('未找到该记忆', 'danger'); return; }
  await pasteAction(buildMemoriesPrompt([rec]), `注入·${String(rec.title || '').slice(0, 12)}`, newChat);
}

async function injectProject(project, newChat) {
  const data = state.memory.data || {};
  const all = (data.memories || []).filter((m) => (m.project || 'global') === project);
  const pins = all.filter((m) => m.kind === 'pin');
  const extras = all.filter((m) => m.kind !== 'pin').slice(0, 3);
  const chosen = (pins.length ? pins.slice(0, 8).concat(extras) : all.slice(0, 8)).slice(0, 10);
  await pasteAction(buildMemoriesPrompt(chosen), `项目包·${String(project).slice(0, 12)}`, newChat);
}

/* ---------------- 权限页 ---------------- */

function permissionsHTML() {
  const header = pageHeader('权限', '控制 Gemini 调用本机工具时是否需要确认，改动会立即生效。');
  const autoOn = Boolean(state.cfg.autoApproveAll);
  const policies = (state.dashboard && state.dashboard.policies) || [];
  const projects = (state.dashboard && state.dashboard.projects) || [];
  let html = header;
  html += `<div class="card auto-card ${autoOn ? 'on' : ''}">
    <div class="auto-main">
      <div class="auto-title">完全自动审批</div>
      <div class="auto-desc">开启后会把所有项目策略设为「允许」，并在 0.4 秒内自动放行新到的本机审批。只影响本机 MCP 操作，可随时关闭。</div>
      ${autoOn ? `<div class="auto-count">本次运行已自动放行 ${state.autoApprovedCount} 次</div>` : ''}
    </div>
    <button class="switch ${autoOn ? 'on' : ''}" role="switch" aria-checked="${autoOn}" aria-label="完全自动审批" data-action="toggle-auto-approve"><span class="knob"></span></button>
  </div>`;
  if (!autoOn) {
    html += `<div style="margin:-6px 0 14px"><button class="btn secondary sm" data-action="reset-policies">恢复默认询问策略</button></div>`;
  }
  const entry = policies.find((p) => p.projectId === state.selectedProjectId) || policies[0];
  if (!entry) {
    return html + `<div class="card empty-card"><div class="empty-title">未找到项目权限策略</div><div class="empty-desc">请确认本机 Gemini Bridge 服务正在运行，并已登记工作区项目。</div><button class="btn secondary sm" data-action="manual-refresh">重新检测</button></div>`;
  }
  const pid = String(entry.projectId || '');
  const rev = Number(entry.revision || 1);
  const policy = entry.policy || {};
  const plugins = policy.plugins || {};
  const projSeg = projects.length > 1 ? `<div class="seg">${projects.slice(0, 4).map((p) => `<button class="${String(p.id) === pid ? 'selected' : ''}" data-action="select-project" data-project="${esc(p.id)}">${esc(String(p.id).slice(0, 12))}</button>`).join('')}</div>` : '';
  html += `<div class="section-title">项目权限<span class="hint">项目：${esc(pid)}</span>${projSeg ? `<span class="spacer"></span>${projSeg}` : ''}</div>`;
  html += '<div class="card policy-card">';
  POLICY_LABELS.forEach(([key, label]) => {
    const cur = key.startsWith('plugin:') ? (plugins[key.split(':')[1]] || 'ask') : (policy[key] || 'ask');
    const seg = DECISION_CHOICES.map(([val, txt]) => `<button class="${cur === val ? 'selected' : ''}" data-action="set-policy" data-project="${esc(pid)}" data-revision="${rev}" data-key="${esc(key)}" data-val="${val}">${txt}</button>`).join('');
    html += `<div class="policy-row"><span class="policy-label">${esc(label)}</span><div class="seg">${seg}</div></div>`;
  });
  html += '</div>';
  return html;
}

/* ---------------- 设置页 ---------------- */

function settingsHTML() {
  const c = state.cfg;
  const header = pageHeader('设置', '连接、通知、外观与软件更新。');
  const hkName = displayHotkey(state.system.hotkey);
  const mention = mentionPrefix(c.connectorName).trim();
  let hotkeyDesc = `在任意窗口按下 ${hkName}，即可将 ${mention} 贴入 Gemini 输入框。`;
  if (!c.hotkeyEnabled) {
    hotkeyDesc = '全局热键已关闭。';
  } else if (state.system.hotkeyRegistered === false) {
    hotkeyDesc = '当前注册失败：快捷键可能被其他程序占用，可继续使用托盘或页面按钮。';
  } else if (c.hotkeyEnabled && state.system.hotkeyFallback) {
    hotkeyDesc = `默认热键 Alt + Shift + G 被其他程序占用，已自动切换为 ${hkName}；在任意窗口按下即可将 ${mention} 贴入 Gemini 输入框。`;
  }
  const hotkeyCls = c.hotkeyEnabled && state.system.hotkeyRegistered === false ? 'row-desc danger' : 'row-desc';
  const themeOpts = [['auto', '跟随系统'], ['light', '浅色'], ['dark', '深色']].map(([v, l]) =>
    `<button type="button" aria-pressed="${c.theme === v}" class="${c.theme === v ? 'selected' : ''}" data-action="set-theme" data-theme="${v}">${l}</button>`).join('');
  const toggleRow = (title, desc, key, value) => `<div class="row"><div class="row-left"><div class="row-title">${title}</div><div class="row-desc">${desc}</div></div>
    <div class="row-control"><button type="button" class="switch ${value ? 'on' : ''}" role="switch" aria-checked="${Boolean(value)}" aria-label="${title}" data-setting-toggle="${key}"><span class="knob"></span></button></div></div>`;
  const upd = state.updateInfo;
  let updTxt = `当前版本 v${state.system.version}`, updCls = 'muted', hasUpd = false;
  if (state.updateChecking) { updTxt = '正在检查更新…'; updCls = 'muted'; }
  else if (upd && upd.hasUpdate) { updTxt = `发现新版本 v${upd.latestVersion}（当前 v${state.system.version}）`; updCls = 'warn'; hasUpd = true; }
  else if (upd && upd.error) { updTxt = `检查更新失败：${friendlyError(upd.error)}`; updCls = 'danger'; }
  else if (upd && upd.checked) { updTxt = `已是最新版本 v${state.system.version}`; updCls = 'ok'; }
  const releaseUrl = (upd && upd.releaseUrl) || 'https://github.com/which0113/gemini-bridge-desktop/releases';
  return `${header}
    <div class="section-title">连接</div>
    <div class="card tight">
      <div class="row">
        <div class="row-left"><div class="row-title">连接器名称</div><div class="row-desc">贴 @ 时使用的名称，需要与 Gemini 内的连接器名称一致。</div></div>
        <div class="row-control"><input class="input" id="connectorName" aria-label="连接器名称" style="width:170px" value="${esc(c.connectorName)}"><button type="button" class="btn primary sm" id="saveConnector" data-action="save-connector" disabled>保存</button></div>
      </div>
      <div class="row">
        <div class="row-left"><div class="row-title">全局热键</div><div class="${hotkeyCls}" id="hotkeyDesc">${esc(hotkeyDesc)}</div></div>
        <div class="row-control"><button class="switch ${c.hotkeyEnabled ? 'on' : ''}" role="switch" aria-checked="${Boolean(c.hotkeyEnabled)}" aria-label="全局热键" data-setting-toggle="hotkeyEnabled"><span class="knob"></span></button></div>
      </div>
    </div>
    <div class="section-title">通用</div>
    <div class="card tight">
      ${toggleRow('直接粘贴进 Gemini', '开启后「贴 @」会自动聚焦 Gemini 并粘贴；关闭时只写入剪贴板。', 'pasteDirectlyIntoGemini', c.pasteDirectlyIntoGemini)}
      ${toggleRow('待审批时播放提示音', '有新的本机操作等待确认时提醒。', 'soundEnabled', c.soundEnabled)}
      ${toggleRow('任务完成时播放提示音', '后台本机工具调用结束后提醒。', 'taskDoneSound', c.taskDoneSound)}
      ${toggleRow('自动检查更新', '启动后与每 6 小时在后台检查新版本。', 'autoCheckUpdates', c.autoCheckUpdates)}
      <div class="row"><div class="row-left"><div class="row-title">外观</div><div class="row-desc">默认跟随 Windows 系统浅色 / 深色设置。</div></div>
        <div class="row-control"><div class="seg" id="themeSeg">${themeOpts}</div></div></div>
      <div class="row"><div class="row-left"><div class="row-title">提示音量</div></div>
        <div class="row-control">
          <button class="btn secondary sm" data-action="test-approval-sound">试听审批</button>
          <button class="btn secondary sm" data-action="test-done-sound">试听完成</button>
          <input class="slider" id="volumeSlider" type="range" min="0" max="100" value="${Number(c.soundVolume || 0)}">
          <span class="inline-label" id="volumeLabel">${Number(c.soundVolume || 0)}%</span>
        </div>
      </div>
    </div>
    <div class="section-title">软件更新</div>
    <div class="card update-card ${hasUpd ? 'warn' : ''}">
      <div class="update-row" style="display:flex;align-items:flex-start;justify-content:space-between;gap:14px">
        <div><div class="card-title">版本与更新</div><div class="update-line ${updCls}">${esc(updTxt)}</div></div>
        <div class="row-control">
          ${hasUpd ? '<button class="btn primary sm" data-action="open-release">下载新版本</button>' : ''}
          <button class="btn secondary sm" data-action="check-update" ${state.updateChecking ? 'disabled' : ''}>${state.updateChecking ? '检查中…' : '检查更新'}</button>
          <button class="btn ghost sm" data-action="open-release">发布页</button>
        </div>
      </div>
    </div>
    <div class="card">
      <div class="settings-actions">
        <div><div class="card-title">关于</div><div class="card-desc">Gemini Bridge Desktop v${state.system.version} · 关闭窗口后会最小化到系统托盘并在后台继续运行；如需彻底退出请点击右侧按钮。</div></div>
        <button class="btn destructive sm" data-action="quit-app">退出应用</button>
      </div>
    </div>`;
}

/* ---------------- 操作处理 ---------------- */

async function submitApproval(id, decision) {
  try {
    await bridge('approvals.decide', { id, decision });
    toast(decision === 'deny' ? '已拒绝该操作' : '已批准并放行', 'ok');
    await refreshAndRender(true);
  } catch (e) {
    toast('审批提交失败：' + friendlyError(e), 'danger', 3500);
  }
}

async function bulkPolicy(decision, keepReadAllow) {
  const policies = (state.dashboard && state.dashboard.policies) || [];
  for (const entry of policies) {
    const pid = String(entry.projectId || '');
    if (!pid) continue;
    const rev = Number(entry.revision || 1);
    const nextPolicy = JSON.parse(JSON.stringify(entry.policy || {}));
    const plugins = Object.assign({}, nextPolicy.plugins || {});
    for (const [key] of POLICY_LABELS) {
      const val = (keepReadAllow && key === 'read') ? 'allow' : decision;
      if (key.startsWith('plugin:')) plugins[key.split(':')[1]] = val;
      else nextPolicy[key] = val;
    }
    nextPolicy.plugins = plugins;
    await bridge('policy.save', { projectId: pid, policy: nextPolicy, revision: rev });
  }
}

async function setPolicyField(el) {
  const pid = el.dataset.project;
  const rev = Number(el.dataset.revision);
  const key = el.dataset.key;
  const val = el.dataset.val;
  const policies = (state.dashboard && state.dashboard.policies) || [];
  const entry = policies.find((p) => String(p.projectId) === pid);
  if (!entry) return;
  const nextPolicy = JSON.parse(JSON.stringify(entry.policy || {}));
  if (key.startsWith('plugin:')) {
    nextPolicy.plugins = Object.assign({}, nextPolicy.plugins || {}, { [key.split(':')[1]]: val });
  } else {
    nextPolicy[key] = val;
  }
  try {
    await bridge('policy.save', { projectId: pid, policy: nextPolicy, revision: rev });
    toast('权限已生效', 'ok', 1800);
    await refreshAndRender(true);
  } catch (e) {
    toast('保存权限失败：' + friendlyError(e), 'danger', 3500);
    await refreshAndRender(true);
  }
}

async function setAutoApprove(enabled) {
  await saveConfig({ autoApproveAll: Boolean(enabled) });
  if (enabled) {
    try {
      await bulkPolicy('allow', false);
      toast('已开启完全自动审批：所有本机 MCP 操作免确认放行', 'ok', 3200);
    } catch (e) {
      toast('批量更新策略失败：' + friendlyError(e), 'danger', 3600);
    }
    await refreshAndRender(true);
  } else {
    toast('已关闭完全自动审批（已有策略保持不变）', 'ok');
    await refreshAndRender(true);
  }
}

async function resetPolicies() {
  await saveConfig({ autoApproveAll: false });
  try {
    await bulkPolicy('ask', true);
    toast('已恢复默认安全询问策略（只读保持允许）', 'ok', 3200);
  } catch (e) {
    toast('批量更新策略失败：' + friendlyError(e), 'danger', 3600);
  }
  await refreshAndRender(true);
}

async function toggleSetting(key, el) {
  const next = !Boolean(state.cfg[key]);
  el.classList.toggle('on', next);
  el.setAttribute('aria-checked', String(next));
  state.cfg = Object.assign({}, state.cfg, { [key]: next });
  await saveConfig({ [key]: next });
  if (key === 'hotkeyEnabled') {
    try {
      const res = await invoke('set_hotkey_enabled', { enabled: next });
      state.system.hotkeyRegistered = Boolean(res && res.hotkeyRegistered);
      if (res && res.hotkey) state.system.hotkey = res.hotkey;
      state.system.hotkeyFallback = Boolean(res && res.hotkeyFallback);
    } catch (_) {
      state.system.hotkeyRegistered = false;
    }
    const desc = document.getElementById('hotkeyDesc');
    if (desc) {
      const failed = next && state.system.hotkeyRegistered === false;
      const hkName = displayHotkey(state.system.hotkey);
      const mention = mentionPrefix(state.cfg.connectorName).trim();
      let descText;
      if (!next) descText = '全局热键已关闭。';
      else if (failed) descText = '当前注册失败：快捷键可能被其他程序占用，可继续使用托盘或页面按钮。';
      else if (state.system.hotkeyFallback) descText = `默认热键 Alt + Shift + G 被其他程序占用，已自动切换为 ${hkName}；在任意窗口按下即可将 ${mention} 贴入 Gemini 输入框。`;
      else descText = `在任意窗口按下 ${hkName}，即可将 ${mention} 贴入 Gemini 输入框。`;
      desc.textContent = descText;
      desc.className = failed ? 'row-desc danger' : 'row-desc';
    }
    toast(next ? (state.system.hotkeyRegistered ? '全局热键已开启' : '热键注册失败：可能被其他程序占用') : '全局热键已关闭', next && !state.system.hotkeyRegistered ? 'warn' : 'ok');
  }
  syncPageSig();
}

async function checkUpdate(force = false) {
  if (state.updateChecking) return;
  state.updateChecking = true;
  if (state.page === 'settings') renderPage(true);
  try {
    const res = await fetch('https://api.github.com/repos/which0113/gemini-bridge-desktop/releases/latest', {
      headers: { Accept: 'application/vnd.github+json' },
    });
    if (res.status === 404) {
      state.updateInfo = { checked: true, hasUpdate: false, latestVersion: '', error: force ? '暂无已发布版本' : '', releaseUrl: 'https://github.com/which0113/gemini-bridge-desktop/releases' };
    } else if (!res.ok) {
      throw new Error('HTTP ' + res.status);
    } else {
      const rel = await res.json();
      const tag = String(rel.tag_name || '').replace(/^v/i, '');
      const cmp = compareVersions(tag, state.system.version);
      state.updateInfo = { checked: true, hasUpdate: cmp > 0, latestVersion: tag, error: '', releaseUrl: rel.html_url || 'https://github.com/which0113/gemini-bridge-desktop/releases' };
      if (cmp > 0) toast(`发现新版本 v${tag}`, 'warn', 4000);
      else if (force) toast(`当前已是最新版本 v${state.system.version}`, 'ok', 2400);
    }
  } catch (e) {
    state.updateInfo = Object.assign({}, state.updateInfo || {}, { checked: true, error: friendlyError(e) });
    if (force) toast('检查更新失败：' + friendlyError(e), 'danger', 3200);
  } finally {
    state.updateChecking = false;
    if (state.page === 'settings') renderPage(true);
  }
}

async function handleAction(action, el) {
  switch (action) {
    case 'manual-refresh':
      await manualRefresh();
      break;
    case 'paste-mention':
      await pasteAction(mentionPrefix(state.cfg.connectorName), '@' + state.cfg.connectorName.replace(/^@+/, ''));
      break;
    case 'approve':
      await submitApproval(el.dataset.id, el.dataset.decision);
      break;
    case 'toggle-auto-approve':
      await setAutoApprove(!state.cfg.autoApproveAll);
      break;
    case 'reset-policies':
      await resetPolicies();
      break;
    case 'set-policy':
      await setPolicyField(el);
      break;
    case 'select-project':
      state.selectedProjectId = el.dataset.project || '';
      renderPage(true);
      break;
    case 'save-connector': {
      const input = document.getElementById('connectorName');
      const name = (input ? input.value : '').trim() || 'Gemini Bridge';
      if (input) input.value = name;
      if (name === state.cfg.connectorName) {
        const sb = document.getElementById('saveConnector');
        if (sb) sb.disabled = true;
        break;
      }
      await saveConfig({ connectorName: name });
      toast('连接器名称已保存', 'ok', 2200);
      const sb = document.getElementById('saveConnector');
      if (sb) sb.disabled = true;
      syncPageSig();
      break;
    }
    case 'set-theme': {
      const theme = el.dataset.theme;
      await saveConfig({ theme });
      applyTheme();
      const seg = document.getElementById('themeSeg');
      if (seg) seg.querySelectorAll('button').forEach((b) => {
        const on = b.dataset.theme === theme;
        b.classList.toggle('selected', on);
        b.setAttribute('aria-pressed', String(on));
      });
      syncPageSig();
      break;
    }
    case 'test-approval-sound':
      playChime('normal', state.cfg.soundVolume);
      break;
    case 'test-done-sound':
      playChime('done', state.cfg.soundVolume);
      break;
    case 'check-update':
      await checkUpdate(true);
      break;
    case 'open-release':
      await invoke('open_external', { target: (state.updateInfo && state.updateInfo.releaseUrl) || 'https://github.com/which0113/gemini-bridge-desktop/releases' }).catch(() => {});
      break;
    case 'quit-app':
      await invoke('quit_app').catch(() => {});
      break;
    case 'mem-open-dir':
      try { await bridge('memory.open_dir', { kind: 'memory' }); toast('已打开记忆文件夹', 'ok'); }
      catch (e) { toast('打开目录失败：' + friendlyError(e), 'danger', 3200); }
      break;
    case 'mem-new':
      openMemoryEditor(null);
      break;
    case 'mem-retry':
      await loadMemory(true);
      break;
    case 'mem-clear-search': {
      state.memory.search = '';
      renderPage(true);
      const searchEl = document.getElementById('memSearch');
      if (searchEl) searchEl.focus();
      break;
    }
    case 'mem-edit': {
      const rec = ((state.memory.data && state.memory.data.memories) || []).find((m) => m.id === el.dataset.id);
      if (rec) openMemoryEditor(rec);
      break;
    }
    case 'mem-delete': {
      const ok = await confirmDialog({ title: '删除这条记忆？', message: '删除后无法恢复，关联的参考图路径也会一并移除。', confirmLabel: '删除', destructive: true });
      if (!ok) break;
      try {
        await bridge('memory.delete', { id: el.dataset.id });
        toast('记忆已删除', 'ok');
        state.memory.loaded = false;
        await loadMemory(true);
        await refreshAndRender(false);
        if (state.page === 'memory') renderMemoryList();
      } catch (e) { toast('删除失败：' + friendlyError(e), 'danger', 3500); }
      break;
    }
    case 'mem-inject':
      await injectMemory(el.dataset.id, false);
      break;
    case 'mem-inject-new':
      await injectMemory(el.dataset.id, true);
      break;
    case 'ck-inject':
      await injectCheckpoint(el.dataset.id, false);
      break;
    case 'ck-inject-new':
      await injectCheckpoint(el.dataset.id, true);
      break;
    case 'ck-delete': {
      const ok = await confirmDialog({ title: '删除这个检查点？', message: '删除后无法恢复该快照及其索引记录。', confirmLabel: '删除', destructive: true });
      if (!ok) break;
      try {
        await bridge('memory.checkpoint_delete', { id: el.dataset.id });
        toast('检查点已删除', 'ok');
        state.memory.loaded = false;
        await loadMemory(true);
        await refreshAndRender(false);
        if (state.page === 'memory') renderMemoryList();
      } catch (e) { toast('删除失败：' + friendlyError(e), 'danger', 3500); }
      break;
    }
    case 'proj-inject':
      await injectProject(el.dataset.project, false);
      break;
    case 'proj-inject-new':
      await injectProject(el.dataset.project, true);
      break;
    case 'mem-compact':
      await pasteAction(buildCompactPrompt(), '/compact');
      break;
    case 'mem-toggle-auto': {
      const next = !Boolean(memoryInfo().enabled !== false);
      try {
        await bridge('settings.set', { autoMemoryAnchor: next });
        if (state.dashboard) state.dashboard.memoryInfo = Object.assign({}, state.dashboard.memoryInfo || {}, { enabled: next });
        el.classList.toggle('on', next);
        el.setAttribute('aria-checked', String(next));
        toast(`自动防失忆已${next ? '开启' : '关闭'}`, 'ok', 1800);
        await refreshAndRender(false);
      } catch (e) { toast('切换失败：' + friendlyError(e), 'danger', 3200); }
      break;
    }
    case 'mem-change-dir': {
      try {
        const def = memoryInfo().memoryDir || '';
        const picked = await invoke('pick_folder', { defaultPath: def });
        if (!picked) break;
        const res = await bridge('settings.set', { customMemoryDir: String(picked) });
        toast(`已切换记忆库位置（同步 ${Number((res && res.migratedFiles) || 0)} 项数据）`, 'ok', 3200);
        state.memory.loaded = false;
        await refreshAndRender(false);
        await loadMemory(true);
        if (state.page === 'memory') renderMemoryList();
      } catch (e) { toast('更改位置失败：' + friendlyError(e), 'danger', 3600); }
      break;
    }
    default:
      break;
  }
}

/* ---------------- 事件绑定 ---------------- */

function bindEvents() {
  document.getElementById('nav').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-page]');
    if (btn) go(btn.dataset.page);
  });
  const pageEl = document.getElementById('page');
  pageEl.addEventListener('click', (e) => {
    const tab = e.target.closest('[data-mem-tab]');
    if (tab) {
      state.memory.tab = tab.dataset.memTab;
      state.pageSig = '';
      renderPage(true);
      return;
    }
    const pageBtn = e.target.closest('[data-page]');
    if (pageBtn) { go(pageBtn.dataset.page); return; }
    const toggle = e.target.closest('[data-setting-toggle]');
    if (toggle) { toggleSetting(toggle.dataset.settingToggle, toggle); return; }
    const actionEl = e.target.closest('[data-action]');
    if (actionEl) handleAction(actionEl.dataset.action, actionEl);
  });
  pageEl.addEventListener('input', (e) => {
    const t = e.target;
    if (t.id === 'memSearch') {
      state.memory.search = t.value;
      renderMemoryList();
    } else if (t.id === 'connectorName') {
      const sb = document.getElementById('saveConnector');
      if (sb) {
        const name = t.value.trim() || 'Gemini Bridge';
        sb.disabled = name === state.cfg.connectorName;
      }
    } else if (t.id === 'volumeSlider') {
      const v = Math.max(0, Math.min(100, parseInt(t.value, 10) || 0));
      state.cfg.soundVolume = v;
      const lbl = document.getElementById('volumeLabel');
      if (lbl) lbl.textContent = v + '%';
    }
  });
  pageEl.addEventListener('change', async (e) => {
    const t = e.target;
    if (t.id === 'volumeSlider') {
      const v = Math.max(0, Math.min(100, parseInt(t.value, 10) || 0));
      state.cfg.soundVolume = v;
      await saveConfig({ soundVolume: v });
      syncPageSig();
    }
  });
  pageEl.addEventListener('keydown', (e) => {
    const segBtn = e.target.closest ? e.target.closest('.seg button') : null;
    if (segBtn && ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) {
      const btns = [...segBtn.parentElement.querySelectorAll('button:not([disabled])')];
      const idx = btns.indexOf(segBtn);
      if (idx >= 0) {
        e.preventDefault();
        const step = (e.key === 'ArrowLeft' || e.key === 'ArrowUp') ? -1 : 1;
        const next = btns[(idx + step + btns.length) % btns.length];
        if (next) { next.focus(); next.click(); }
      }
      return;
    }
    if (e.target && e.target.id === 'connectorName' && e.key === 'Enter') {
      e.preventDefault();
      handleAction('save-connector', e.target);
    } else if (e.target && e.target.id === 'memSearch' && e.key === 'Escape') {
      e.target.value = '';
      state.memory.search = '';
      renderMemoryList();
    }
  });
  const toastEl = document.getElementById('toast');
  if (toastEl) toastEl.addEventListener('click', hideToast);
  const backdrop = document.getElementById('backdrop');
  backdrop.addEventListener('mousedown', (e) => {
    if (e.target === backdrop && state.modalMode) hideModal(false);
  });
  document.addEventListener('keydown', (e) => {
    if (state.modalMode) {
      const dialog = document.getElementById('dialog');
      if (e.key === 'Escape') {
        e.preventDefault();
        hideModal(false);
        return;
      }
      if (e.key === 'Tab' && dialog) {
        const focusables = [...dialog.querySelectorAll('button, input, select, textarea, [tabindex]:not([tabindex="-1"])')]
          .filter((el) => !el.disabled && el.offsetParent !== null);
        if (!focusables.length) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
      return;
    }
    const tag = (e.target && e.target.tagName) || '';
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey) {
      if (e.key >= '1' && e.key <= '5') {
        e.preventDefault();
        const item = NAV_ITEMS[Number(e.key) - 1];
        if (item) go(item.id);
      } else if (e.key === ',') {
        e.preventDefault();
        go('settings');
      }
    } else if (e.key === 'F5') {
      e.preventDefault();
      manualRefresh();
    }
  });
  listen('navigate', (event) => {
    const page = typeof event.payload === 'string' ? event.payload : (event.payload && event.payload.page);
    if (page) go(page);
  });
}

/* ---------------- 初始化 ---------------- */

async function init() {
  bindEvents();
  try {
    state.cfg = await invoke('get_config');
  } catch (e) {
    state.cfg = {
      connectorName: 'Gemini Bridge', theme: 'auto', soundEnabled: true, taskDoneSound: true,
      autoCheckUpdates: true, soundVolume: 80, hotkeyEnabled: true, pasteDirectlyIntoGemini: true,
      autoApproveAll: false, contextLimitTokens: 256000, bridgeStateDir: '', windowGeometry: '',
    };
  }
  applyTheme();
  await refreshSystemStatus();
  renderNav();
  renderPage(true);
  await pollTick();
  if (state.cfg.autoCheckUpdates) setTimeout(() => { checkUpdate(false); }, 4000);
  setInterval(() => { if (state.cfg.autoCheckUpdates) checkUpdate(false); }, 6 * 3600 * 1000);
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}
