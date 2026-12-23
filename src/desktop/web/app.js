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
function getAppWindow() {
  try {
    const w = TAURI.window;
    return w && typeof w.getCurrentWindow === 'function' ? w.getCurrentWindow() : null;
  } catch (_) {
    return null;
  }
}
async function syncWindowMaximized() {
  const win = getAppWindow();
  if (!win || typeof win.isMaximized !== 'function') return;
  try {
    const max = Boolean(await win.isMaximized());
    const bar = document.getElementById('titlebar');
    if (bar) bar.classList.toggle('maximized', max);
    const btn = bar && bar.querySelector('[data-win-action="maximize"]');
    if (btn) {
      const label = max ? '向下还原' : '最大化';
      btn.setAttribute('aria-label', label);
      btn.title = label;
    }
  } catch (_) { /* ignore */ }
}

const HOTKEY_LABEL = 'Alt + Shift + G';
const NAV_ITEMS = [
  {
    id: 'overview', label: '首页',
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
  system: { version: '0.6.2', hotkeyRegistered: null, hotkey: HOTKEY_LABEL },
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
  seenActivityIds: null,
  lastActivitySeq: null,
  lastTotalToolCalls: null,
  activeCallIds: new Set(),
  activeCallSince: 0,
  lastTaskDoneId: null,
  activeGoal: null,
  goalCheckAt: 0,
  goalNudgedKey: '',
  goalStalled: false,
  goalAutoSending: false,
  goalNudgedAt: 0,
  goalNudgedCount: 0,
  goalFailBackoffUntil: 0,
  runCmdCheckAt: 0,
  runCmdChecking: false,
  memory: { tab: 'memories', search: '', data: null, loading: false, loaded: false, error: '', reqSeq: 0 },
  pageSig: '',
  navSig: '',
  navThumbReady: false,
  navThumbPage: '',
  hotkeyRecording: false,
  resizeRaf: 0,
  polling: false,
  pollTimer: null,
  manualRefresh: false,
  manualRefreshKind: 'refresh',
  activityRefreshing: false,
  connectorTimer: null,
  connectorSavedTimer: null,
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
    return '与本机后端通信中断，请重试。若仍失败，请重启 Gemini Bridge 后端服务。';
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

/* ---------------- 分段控件滑块 / 自定义弹出选择器 ---------------- */

function positionSegThumb(seg, instant = false) {
  if (!seg) return;
  let thumb = seg.querySelector(':scope > .seg-thumb');
  if (!thumb) {
    thumb = document.createElement('span');
    thumb.className = 'seg-thumb';
    thumb.setAttribute('aria-hidden', 'true');
    seg.prepend(thumb);
  }
  const btn = seg.querySelector('button.selected');
  if (!btn) { thumb.classList.remove('ready'); return; }
  const place = () => {
    thumb.style.width = btn.offsetWidth + 'px';
    thumb.style.transform = `translateX(${btn.offsetLeft}px)`;
    thumb.classList.add('ready');
  };
  if (instant) {
    thumb.style.transition = 'none';
    place();
    void thumb.offsetWidth;
    thumb.style.transition = '';
  } else {
    place();
  }
}

function initSegs(root = document) {
  const segs = [...root.querySelectorAll('.seg')];
  const pending = [];
  segs.forEach((seg) => {
    let thumb = seg.querySelector(':scope > .seg-thumb');
    if (!thumb) {
      thumb = document.createElement('span');
      thumb.className = 'seg-thumb';
      thumb.setAttribute('aria-hidden', 'true');
      seg.prepend(thumb);
    }
    const btn = seg.querySelector('button.selected');
    if (!btn) { thumb.classList.remove('ready'); return; }
    pending.push([thumb, btn]);
  });
  if (!pending.length) return;
  // 批量读取几何再一次写入，避免每个分段控件都触发同步重排
  const dims = pending.map(([, btn]) => [btn.offsetWidth, btn.offsetLeft]);
  pending.forEach(([thumb], i) => {
    thumb.style.transition = 'none';
    thumb.style.width = dims[i][0] + 'px';
    thumb.style.transform = `translateX(${dims[i][1]}px)`;
    thumb.classList.add('ready');
  });
  requestAnimationFrame(() => {
    pending.forEach(([thumb]) => { thumb.style.transition = ''; });
  });
}

function positionNavThumb(nav, instant = false) {
  if (!nav) return;
  const thumb = nav.querySelector(':scope > .nav-thumb');
  if (!thumb) return;
  const btn = nav.querySelector('.nav-item.selected');
  if (!btn) { thumb.classList.remove('ready'); return; }
  const apply = () => {
    const w = btn.offsetWidth + 'px';
    const h = btn.offsetHeight + 'px';
    if (thumb.style.width !== w) thumb.style.width = w;
    if (thumb.style.height !== h) thumb.style.height = h;
    thumb.style.transform = `translate3d(${btn.offsetLeft}px, ${btn.offsetTop}px, 0)`;
    thumb.classList.add('ready');
  };
  if (instant) {
    thumb.style.transition = 'none';
    apply();
    requestAnimationFrame(() => { thumb.style.transition = ''; });
  } else {
    apply();
  }
}

function normalizeHotkey(value) {
  const parts = String(value || '').split('+').map((x) => x.trim()).filter(Boolean);
  if (!parts.length) return '';
  return parts.map((p) => {
    const l = p.toLowerCase();
    if (l === 'ctrl' || l === 'control') return 'Ctrl';
    if (l === 'alt' || l === 'option') return 'Alt';
    if (l === 'shift') return 'Shift';
    if (l === 'super' || l === 'win' || l === 'meta' || l === 'cmd' || l === 'command') return 'Super';
    if (['space', 'tab', 'enter', 'escape', 'backspace', 'delete', 'insert', 'home', 'end', 'pageup', 'pagedown', 'up', 'down', 'left', 'right'].includes(l)) {
      return l.charAt(0).toUpperCase() + l.slice(1);
    }
    if (/^f([1-9]|1[0-2])$/i.test(l)) return l.toUpperCase();
    if (p.length === 1) return p.toUpperCase();
    return p;
  }).join('+');
}

function updateHotkeyRecorderUi(text = '', stateCls = '') {
  const rec = document.getElementById('hotkeyRecorder');
  const disp = document.getElementById('hotkeyDisplay');
  if (!rec || !disp) return;
  rec.disabled = !state.cfg.hotkeyEnabled;
  rec.classList.toggle('recording', Boolean(state.hotkeyRecording));
  rec.classList.toggle('error', stateCls === 'error');
  if (state.hotkeyRecording) {
    disp.textContent = text || '请按下组合键…';
  } else {
    disp.textContent = displayHotkey(state.system.hotkey || 'Alt+Shift+G');
  }
}

function startHotkeyRecording() {
  if (!state.cfg.hotkeyEnabled) return;
  state.hotkeyRecording = true;
  updateHotkeyRecorderUi('请按下组合键…');
  const rec = document.getElementById('hotkeyRecorder');
  if (rec) rec.focus();
}

function cancelHotkeyRecording() {
  if (!state.hotkeyRecording) return;
  state.hotkeyRecording = false;
  updateHotkeyRecorderUi();
}

function codeToHotkeyKey(code) {
  const c = String(code || '');
  if (/^Key[A-Z]$/.test(c)) return c.slice(3);
  if (/^Digit[0-9]$/.test(c)) return c.slice(5);
  if (/^F([1-9]|1[0-9]|2[0-4])$/.test(c)) return c;
  if (/^Numpad[0-9]$/.test(c)) return 'Numpad' + c.slice(6);
  const map = {
    Space: 'Space', Enter: 'Enter', NumpadEnter: 'NumpadEnter', Tab: 'Tab', Backspace: 'Backspace',
    Delete: 'Delete', Insert: 'Insert', Home: 'Home', End: 'End', PageUp: 'PageUp', PageDown: 'PageDown',
    ArrowUp: 'Up', ArrowDown: 'Down', ArrowLeft: 'Left', ArrowRight: 'Right', CapsLock: 'CapsLock',
    PrintScreen: 'PrintScreen', ScrollLock: 'ScrollLock', Pause: 'Pause', NumLock: 'NumLock',
    Backquote: 'Backquote', Minus: 'Minus', Equal: 'Equal', BracketLeft: 'BracketLeft', BracketRight: 'BracketRight',
    Backslash: 'Backslash', Semicolon: 'Semicolon', Quote: 'Quote', Comma: 'Comma', Period: 'Period', Slash: 'Slash',
    NumpadAdd: 'NumpadAdd', NumpadSubtract: 'NumpadSubtract', NumpadMultiply: 'NumpadMultiply',
    NumpadDivide: 'NumpadDivide', NumpadDecimal: 'NumpadDecimal',
  };
  return map[c] || '';
}

function keyEventToHotkey(e) {
  const mods = [];
  if (e.ctrlKey) mods.push('Ctrl');
  if (e.altKey) mods.push('Alt');
  if (e.shiftKey) mods.push('Shift');
  if (e.metaKey) mods.push('Super');
  const token = codeToHotkeyKey(e.code);
  if (!token) return { combo: '', error: '不支持该按键，请换一个组合。' };
  if (!mods.length && !/^F([1-9]|1[0-9]|2[0-4])$/.test(token)) {
    return { combo: '', error: '请同时按住 Ctrl / Alt / Shift' };
  }
  return { combo: [...mods, token].join('+'), error: '' };
}

async function applyRecordedHotkey(raw) {
  const hk = normalizeHotkey(raw);
  if (!hk) return;
  state.hotkeyRecording = false;
  if (hk === state.system.hotkey) {
    updateHotkeyRecorderUi();
    return;
  }
  const rec = document.getElementById('hotkeyRecorder');
  const disp = document.getElementById('hotkeyDisplay');
  if (rec) { rec.classList.add('recording'); rec.classList.remove('error'); }
  if (disp) disp.textContent = '应用中…';
  try {
    const res = await invoke('set_hotkey', { hotkey: hk });
    state.system.hotkey = (res && res.hotkey) || hk;
    state.system.hotkeyRegistered = Boolean(res && res.hotkeyRegistered);
    state.system.hotkeyFallback = Boolean(res && res.hotkeyFallback);
    state.cfg = Object.assign({}, state.cfg, { hotkey: state.system.hotkey });
    syncPageSig();
    updateHotkeyRecorderUi();
    toast(`全局热键已更新为 ${displayHotkey(state.system.hotkey)}`, 'ok', 2000);
  } catch (e) {
    updateHotkeyRecorderUi();
    toast('设置热键失败：' + friendlyError(e), 'danger', 3600);
  }
}

function updateProjectPickerUi() {
  const el = document.getElementById('projectPickerText');
  if (el) el.textContent = state.selectedProjectId || '未登记项目';
}

async function chooseProject(id) {
  if (!id) return;
  state.selectedProjectId = String(id);
  state.cfg = Object.assign({}, state.cfg, { currentProject: String(id) });
  updateProjectPickerUi();
  syncPageSig();
  await saveConfig({ currentProject: String(id) });
  syncPageSig();
  toast(`当前项目已切换为 ${id}`, 'ok', 1800);
}

async function saveConnectorName(raw) {
  if (!state.cfg) return;
  const name = String(raw || '').trim() || 'Gemini Bridge';
  const input = document.getElementById('connectorName');
  if (input && input.value.trim() === '') input.value = name;
  if (name === state.cfg.connectorName) {
    if (input && document.activeElement !== input && input.value !== name) input.value = name;
    return;
  }
  const prevName = state.cfg.connectorName;
  const merged = Object.assign({}, state.cfg, { connectorName: name });
  try {
    const saved = await invoke('save_config', { config: merged });
    state.cfg = saved || merged;
    syncPageSig();
    if (state.cfg.connectorName === name) {
      if (input) input.title = name;
      const hint = document.getElementById('connectorSaved');
      if (hint) {
        hint.textContent = '已保存';
        hint.classList.add('show');
        clearTimeout(state.connectorSavedTimer);
        state.connectorSavedTimer = setTimeout(() => hint.classList.remove('show'), 1600);
      }
    }
  } catch (e) {
    state.cfg = Object.assign({}, state.cfg, { connectorName: prevName });
    syncPageSig();
    if (input) input.value = prevName;
    toast('保存连接器名称失败：' + friendlyError(e, 'save_config'), 'danger', 3600);
  }
}

async function addProjectFlow() {
  try {
    const picked = await invoke('pick_folder', { defaultPath: '' });
    if (!picked) return;
    const before = new Set(((state.dashboard && state.dashboard.projects) || []).map((p) => String(p.id)));
    await bridge('projects.add', { path: String(picked) });
    await fetchBackend();
    const list = (state.dashboard && state.dashboard.projects) || [];
    const norm = (v) => String(v || '').replace(/\\/g, '/').replace(/\/+$/, '').toLowerCase();
    const added = list.find((p) => !before.has(String(p.id))) || list.find((p) => norm(p.path) === norm(picked));
    if (added) await chooseProject(String(added.id));
    else toast('项目已添加，请重新选择', 'ok', 2200);
    if (state.page === 'settings') { state.pageSig = ''; renderPage(true); }
  } catch (e) {
    toast('添加项目失败：' + friendlyError(e), 'danger', 3600);
  }
}

let pickerState = null;
function closePickerMenu() {
  if (!pickerState) return;
  const { menu, anchor, onClose } = pickerState;
  pickerState = null;
  menu.remove();
  if (anchor) anchor.setAttribute('aria-expanded', 'false');
  if (onClose) onClose();
}
function openPickerMenu(anchor, options, value, onSelect, config = {}) {
  if (pickerState && pickerState.anchor === anchor) { closePickerMenu(); return; }
  closePickerMenu();
  const menu = document.createElement('div');
  menu.className = 'picker-menu';
  menu.setAttribute('role', 'listbox');
  const showCheck = config.showCheck !== false;
  const checkSvg = '<svg class="check" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m3.2 8.4 3.1 3.1 6.5-7"/></svg>';
  menu.innerHTML = options.map((o) =>
    `<button type="button" class="picker-option" role="option" data-value="${esc(o.value)}" title="${esc(o.label)}" aria-selected="${o.value === value}"><span>${esc(o.label)}</span>${showCheck ? checkSvg : ''}</button>`).join('');
  document.body.appendChild(menu);
  const rect = anchor.getBoundingClientRect();
  const menuRect = menu.getBoundingClientRect();
  const margin = 8;
  const width = Math.min(Math.max(rect.width, 140), window.innerWidth - margin * 2);
  let left = rect.left;
  if (left + width > window.innerWidth - margin) left = window.innerWidth - margin - width;
  let top = rect.bottom + 6;
  if (top + menuRect.height > window.innerHeight - margin) top = Math.max(margin, rect.top - 6 - menuRect.height);
  Object.assign(menu.style, { left: `${Math.max(margin, left)}px`, top: `${top}px`, width: `${width}px` });
  anchor.setAttribute('aria-expanded', 'true');

  const state = { menu, anchor, onClose: null, outsideClick: null };
  const finish = (chosen) => {
    if (!pickerState) return;
    closePickerMenu();
    if (chosen !== undefined) onSelect(chosen);
    anchor.focus();
  };
  const optionsEls = [...menu.querySelectorAll('.picker-option')];
  const markActive = (el) => {
    optionsEls.forEach((o) => o.classList.toggle('active', o === el));
  };
  const setActive = (el) => {
    markActive(el);
    if (el) el.focus({ preventScroll: true });
  };
  optionsEls.forEach((opt) => {
    opt.addEventListener('click', () => finish(opt.dataset.value));
    opt.addEventListener('pointerenter', () => markActive(opt));
  });
  const selected = optionsEls.find((o) => o.getAttribute('aria-selected') === 'true') || optionsEls[0];
  menu.addEventListener('keydown', (e) => {
    e.stopPropagation();
    const cur = optionsEls.indexOf(document.activeElement);
    if (e.key === 'Escape') { e.preventDefault(); finish(); }
    else if (e.key === 'Tab') { e.preventDefault(); finish(); }
    else if (e.key === 'ArrowDown') { e.preventDefault(); setActive(optionsEls[(cur + 1 + optionsEls.length) % optionsEls.length]); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive(optionsEls[(cur - 1 + optionsEls.length) % optionsEls.length]); }
    else if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      const el = optionsEls[cur] || selected;
      if (el) finish(el.dataset.value);
    }
  });
  const outsideClick = (e) => {
    if (pickerState && !menu.contains(e.target) && !anchor.contains(e.target)) finish();
  };
  state.outsideClick = outsideClick;
  state.onClose = () => {
    document.removeEventListener('mousedown', outsideClick, true);
    window.removeEventListener('resize', onViewportChange);
  };
  const onViewportChange = () => { if (pickerState && pickerState.menu === menu) finish(); };
  document.addEventListener('mousedown', outsideClick, true);
  window.addEventListener('resize', onViewportChange);
  pickerState = state;
  requestAnimationFrame(() => setActive(selected));
}

function moveSegFocus(segBtn, key) {
  const btns = [...segBtn.parentElement.querySelectorAll('button:not([disabled])')];
  const idx = btns.indexOf(segBtn);
  if (idx < 0) return;
  const step = (key === 'ArrowLeft' || key === 'ArrowUp') ? -1 : 1;
  const next = btns[(idx + step + btns.length) % btns.length];
  if (next) { next.focus(); next.click(); }
}

/* ---------------- 主题 / 配置 ---------------- */

function applyTheme() {
  const theme = (state.cfg && state.cfg.theme) || 'auto';
  document.documentElement.setAttribute('data-theme', theme);
}
let _configQueue = Promise.resolve();
let _configPending = 0;
async function saveConfig(patch) {
  state.cfg = Object.assign({}, state.cfg, patch);
  _configPending++;
  const run = async () => {
    const merged = Object.assign({}, state.cfg);
    try {
      const saved = await invoke('save_config', { config: merged });
      if (_configPending === 1 && saved) state.cfg = saved;
      return saved;
    } catch (e) {
      toast('保存设置失败：' + friendlyError(e, 'save_config'), 'danger', 4500);
      return state.cfg;
    } finally {
      _configPending = Math.max(0, _configPending - 1);
    }
  };
  const next = _configQueue.then(run, run);
  _configQueue = next.catch(() => {});
  return next;
}
async function refreshSystemStatus() {
  try {
    const s = await invoke('get_system_status');
    if (s && typeof s === 'object') state.system = Object.assign({}, state.system, s);
  } catch (_) { /* ignore */ }
}

/* ---------------- Toast / 声音 ---------------- */

function toast(_text, _tone = 'ok', _duration = 2800) {
  clearTimeout(state.toastTimer);
  const el = document.getElementById('toast');
  if (el) {
    el.classList.remove('show');
    el.hidden = true;
  }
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
  closePickerMenu();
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
    hideToast();
    dialog.innerHTML = `
      <h3 class="dialog-title" id="dialogTitle">${esc(title)}</h3>
      <div class="dialog-body"><p class="dialog-message" id="dialogMessage">${esc(message)}</p></div>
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
  const kindLabels = Object.fromEntries(kinds);
  let selectedKind = rec && kindLabels[rec.kind] ? rec.kind : 'pin';
  // 所属项目下拉：默认「全局记忆」，并自动汇总已有记忆/项目中的项目名
  const projectMap = new Map([['global', '全局记忆']]);
  const addProject = (value) => {
    const v = String(value || '').trim();
    if (!v) return;
    if (!projectMap.has(v)) projectMap.set(v, v === 'global' ? '全局记忆' : v);
  };
  ((state.memory.data && state.memory.data.projects) || []).forEach((p) => addProject(p.name));
  ((state.memory.data && state.memory.data.memories) || []).forEach((m) => addProject(m.project));
  ((state.dashboard && state.dashboard.projects) || []).forEach((p) => addProject(p.id));
  addProject(rec && rec.project);
  let selectedProject = (rec && rec.project) || 'global';
  addProject(selectedProject);
  const projectLabels = Object.fromEntries(projectMap.entries());
  const projectOpts = [...projectMap.entries()].map(([value, label]) => ({ value, label }));
  dialog.className = 'dialog wide';
  dialog.setAttribute('role', 'dialog');
  dialog.setAttribute('aria-modal', 'true');
  dialog.setAttribute('aria-labelledby', 'dialogTitle');
  hideToast();
  dialog.innerHTML = `
    <h3 class="dialog-title" id="dialogTitle">${editing ? '编辑记忆' : '新建记忆'}</h3>
    <div class="dialog-body">
      <div class="form-field">
        <label for="mTitle">标题<span class="req" aria-hidden="true">*</span></label>
        <input class="input" id="mTitle" maxlength="120" required aria-required="true" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false" placeholder="简短明确的标题" value="${esc(rec ? rec.title : '')}">
      </div>
      <div class="form-field">
        <label for="mContent">正文<span class="req" aria-hidden="true">*</span></label>
        <div class="textarea-wrap"><textarea class="input" id="mContent" rows="4" required aria-required="true" autocomplete="off" spellcheck="false" placeholder="规则、路径约定、踩坑结论…">${esc(rec ? rec.content : '')}</textarea></div>
      </div>
      <div class="form-grid">
        <div class="form-field">
          <label id="mKindLabel">类型</label>
          <button type="button" class="input picker-btn" id="mKindBtn" aria-haspopup="listbox" aria-expanded="false" aria-labelledby="mKindLabel mKindBtnText">
            <span id="mKindBtnText">${esc(kindLabels[selectedKind])}</span>
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m4 6 4 4 4-4"/></svg>
          </button>
        </div>
        <div class="form-field">
          <label id="mProjectLabel">所属项目</label>
          <button type="button" class="input picker-btn" id="mProjectBtn" aria-haspopup="listbox" aria-expanded="false" aria-labelledby="mProjectLabel mProjectBtnText">
            <span id="mProjectBtnText">${esc(projectLabels[selectedProject] || selectedProject)}</span>
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m4 6 4 4 4-4"/></svg>
          </button>
        </div>
      </div>
      <div class="form-field">
        <label for="mTags">标签（逗号分隔）</label>
        <input class="input" id="mTags" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false" placeholder="ui,资产" value="${esc(rec && Array.isArray(rec.tags) ? rec.tags.join(', ') : '')}">
      </div>
      <div class="form-field">
        <label for="mRefs">关联文件路径（每行一个）</label>
        <div class="textarea-wrap"><textarea class="input" id="mRefs" rows="2" autocomplete="off" spellcheck="false" placeholder="D://path//to//file">${esc(rec && Array.isArray(rec.refs) ? rec.refs.join('\n') : '')}</textarea></div>
      </div>
      <div class="form-error" id="mError" role="alert"></div>
    </div>
    <div class="dialog-actions">
      <button class="btn secondary sm" id="mCancel">取消</button>
      <button class="btn primary sm" id="mSave">保存</button>
    </div>`;
  backdrop.hidden = false;
  const errEl = dialog.querySelector('#mError');
  const saveBtn = dialog.querySelector('#mSave');
  const kindBtn = dialog.querySelector('#mKindBtn');
  const projectBtn = dialog.querySelector('#mProjectBtn');
  const titleEl = dialog.querySelector('#mTitle');
  const contentEl = dialog.querySelector('#mContent');
  let saving = false;
  dialog.querySelector('#mCancel').onclick = () => hideModal(false);
  kindBtn.onclick = () => {
    openPickerMenu(kindBtn, kinds.map(([value, label]) => ({ value, label })), selectedKind, (value) => {
      selectedKind = value;
      const labelEl = dialog.querySelector('#mKindBtnText');
      if (labelEl) labelEl.textContent = kindLabels[value] || value;
    });
  };
  projectBtn.onclick = () => {
    openPickerMenu(projectBtn, projectOpts, selectedProject, (value) => {
      selectedProject = value;
      const labelEl = dialog.querySelector('#mProjectBtnText');
      if (labelEl) labelEl.textContent = projectLabels[value] || value;
    });
  };
  [titleEl, contentEl].forEach((el) => {
    el.addEventListener('input', () => {
      el.classList.remove('invalid');
      if (errEl.textContent) errEl.textContent = '';
    });
  });
  const save = async () => {
    if (saving) return;
    const title = titleEl.value.trim();
    const content = contentEl.value.trim();
    const titleBad = !title;
    const contentBad = !content;
    titleEl.classList.toggle('invalid', titleBad);
    contentEl.classList.toggle('invalid', contentBad);
    if (titleBad || contentBad) {
      errEl.textContent = titleBad && contentBad
        ? '请填写标题和正文。'
        : (titleBad ? '请填写标题。' : '请填写正文。');
      (titleBad ? titleEl : contentEl).focus();
      return;
    }
    const project = selectedProject || 'global';
    const tags = dialog.querySelector('#mTags').value.trim();
    const refs = dialog.querySelector('#mRefs').value.split(/\r?\n/).map((x) => x.trim()).filter(Boolean);
    const payload = { title, content, kind: selectedKind, project, tags, refs };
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
      saveBtn.textContent = '保存';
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
    if (titleEl) titleEl.focus();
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
    const pendingCount = Number(dash.pendingCount || 0);
    if (pendingCount > 0 || state.approvals.length > 0) {
      try {
        const a = await bridge('approvals.list');
        pending = (a.items || []).filter(isPending);
      } catch (e) {
        state.lastError = friendlyError(e, 'approvals.list');
      }
    }
    let decidedThisPoll = 0;
    if (state.cfg.autoApproveAll && pending.length) {
      let lastApproved = null;
      for (const item of pending) {
        if (!item || !item.id) continue;
        try {
          await bridge('approvals.decide', { id: item.id, decision: 'allow_once' });
          state.autoApprovedCount += 1;
          decidedThisPoll += 1;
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
    const curTotal = Number(dash.totalToolCalls != null ? dash.totalToolCalls : 0);
    if (state.lastTotalToolCalls === null) {
      state.lastTotalToolCalls = curTotal;
    } else if (curTotal > state.lastTotalToolCalls) {
      const delta = curTotal - state.lastTotalToolCalls;
      state.lastTotalToolCalls = curTotal;
      if (state.cfg.autoApproveAll) {
        const extra = Math.max(0, delta - decidedThisPoll);
        if (extra > 0) state.autoApprovedCount += extra;
      }
    }
    const curActivitySeq = Number(dash.activitySeq || 0);
    if (Array.isArray(dash.recentActivities)) {
      const items = dash.recentActivities.slice(0, 10);
      state.activities = items;
      state.lastActivitySeq = curActivitySeq;
      if (state.seenActivityIds === null) {
        state.seenActivityIds = new Set(items.map((it) => String(it.id || it.seq || '')).filter(Boolean));
      }
    } else {
      const needFullList = state.seenActivityIds === null || state.activityRefreshing;
      if (needFullList) {
        try {
          const act = await bridge('activity.list', { cursor: null });
          state.activities = (act.items || []).slice(0, 10);
        } catch (_) {
          /* 即使单条日志超大触发 too_large，也不阻塞或死循环重试 */
        } finally {
          state.lastActivitySeq = curActivitySeq;
          if (state.seenActivityIds === null) {
            state.seenActivityIds = new Set(state.activities.map((it) => String(it.id || it.seq || '')).filter(Boolean));
          }
        }
      }
      const activeItems = (Array.isArray(dash.activeCalls) ? dash.activeCalls : []).map((c) => ({
        id: String(c.id || ''),
        action: c.action || 'tool',
        status: 'running',
        summary: c.summary || '',
        createdAt: c.startedAt || '',
      }));
      const lastCall = dash.lastToolCall && dash.lastToolCall.id ? {
        id: String(dash.lastToolCall.id),
        action: dash.lastToolCall.action || 'tool',
        status: dash.lastToolCall.status || 'succeeded',
        summary: dash.lastToolCall.summary || '',
        createdAt: dash.lastToolCall.createdAt || '',
      } : null;
      const hadRunning = state.activities.some((it) => it && it.status === 'running');
      if (curActivitySeq !== state.lastActivitySeq || activeItems.length > 0 || hadRunning || (!state.activities.length && lastCall)) {
        const merged = [];
        const seen = new Set();
        const pushItem = (it) => {
          if (!it) return;
          const key = String(it.id || '') || `${it.action || ''}:${it.createdAt || ''}`;
          if (key && seen.has(key)) return;
          if (key) seen.add(key);
          merged.push(it);
        };
        activeItems.forEach(pushItem);
        if (lastCall) pushItem(lastCall);
        state.activities.forEach((it) => {
          if (it && it.status !== 'running') pushItem(it);
        });
        state.activities = merged.slice(0, 10);
        state.lastActivitySeq = curActivitySeq;
      }
    }
  } else {
    state.approvals = [];
    state.activities = [];
    state.lastActivitySeq = null;
  }
  const projs = dash.projects || [];
  if (projs.length && !projs.some((p) => p.id === state.selectedProjectId)) {
    const preferred = String((state.cfg && state.cfg.currentProject) || '').trim();
    const chosen = (preferred && projs.find((p) => p.id === preferred)) || projs.find((p) => p.isDefault) || projs[0];
    state.selectedProjectId = chosen ? chosen.id : '';
  }
  handleApprovalNotifications();
  handleTaskDoneChime();
  await checkGoalStall(dash, svc.state === 'ready');
  checkGeminiRunCommandAutoAllow();
}

function geminiRunCmdPolicy() {
  const raw = String((state.cfg && state.cfg.geminiRunCommandPolicy) || '').trim().toLowerCase();
  if (raw === 'allow' || raw === 'ask' || raw === 'deny') return raw;
  return state.cfg && state.cfg.autoAllowGeminiRunCommand ? 'allow' : 'ask';
}

function checkGeminiRunCommandAutoAllow() {
  const pol = geminiRunCmdPolicy();
  if (pol === 'ask' || state.runCmdChecking) return;
  const now = Date.now();
  if (now - state.runCmdCheckAt < 2500) return;
  state.runCmdCheckAt = now;
  state.runCmdChecking = true;
  invoke('auto_allow_gemini_run_command', { decision: pol })
    .then((clicked) => {
      if (clicked && pol === 'allow') state.autoApprovedCount += 1;
    })
    .catch(() => {})
    .finally(() => { state.runCmdChecking = false; });
}

function buildGoalContinuePrompt(goal) {
  if (!goal || !goal.objective) return '';
  const prefix = mentionPrefix((state.cfg && state.cfg.connectorName) || 'Gemini Bridge');
  const criteria = Array.isArray(goal.criteria) ? goal.criteria : [];
  const criteriaText = criteria.length ? `；验收标准：${criteria.slice(0, 6).join(' / ')}` : '';
  return `${prefix}继续完成目标：${goal.objective}${criteriaText}。只要无硬性阻塞，请持续执行并轮询运行中的命令，不要停下等待回复；全部验收通过后调用 goal_finish。`;
}

async function checkGoalStall(dash, ready) {
  if (!ready || !state.cfg || !state.cfg.goalModeEnabled) {
    state.activeGoal = null;
    state.goalStalled = false;
    return;
  }
  const now = Date.now();
  if (now - state.goalCheckAt >= 10000) {
    state.goalCheckAt = now;
    try {
      const g = await bridge('goal.get');
      state.activeGoal = g && g.goal ? g.goal : null;
    } catch (_) { /* ignore */ }
  }
  const goal = state.activeGoal;
  const activeCalls = (dash && dash.activeCalls) || [];
  if (!goal || goal.status !== 'active' || activeCalls.length > 0) {
    state.goalStalled = false;
    state.goalNudgedKey = '';
    state.goalNudgedAt = 0;
    state.goalNudgedCount = 0;
    return;
  }
  const lastTool = dash && dash.lastToolCall;
  const lastTs = (lastTool && lastTool.createdAt ? Date.parse(lastTool.createdAt) : 0) || (Number(goal.updatedAt || 0) * 1000);
  const idleMs = lastTs ? (now - lastTs) : 0;
  const stalled = idleMs >= 120000;
  state.goalStalled = stalled;
  if (!stalled) return;
  if (state.goalAutoSending || now < state.goalFailBackoffUntil) return;
  const key = `${goal.goalId}:${goal.turnCount || 0}:${lastTs}`;
  const RETRY_COOLDOWN_MS = 180000;
  const MAX_RETRIES = 5;
  if (key !== state.goalNudgedKey) {
    state.goalNudgedKey = '';
    state.goalNudgedAt = 0;
    state.goalNudgedCount = 0;
  } else if (state.goalNudgedCount >= MAX_RETRIES || (now - state.goalNudgedAt) < RETRY_COOLDOWN_MS) {
    return;
  }
  // 若用户正在本软件输入框中编辑或弹窗打开，暂缓自动切窗发送
  const activeTag = document.activeElement && document.activeElement.tagName;
  if (!document.hidden && (activeTag === 'INPUT' || activeTag === 'TEXTAREA' || state.modalMode)) return;
  const prompt = buildGoalContinuePrompt(goal);
  if (!prompt) return;
  state.goalAutoSending = true;
  try {
    const res = await invoke('paste_to_gemini', {
      text: prompt,
      newChat: false,
      paste: true,
      autoSend: true,
      requireIdle: true,
      restorePrev: true,
      useUia: Boolean(state.cfg.goalBackgroundUia),
    });
    if (String(res || '').includes('暂缓')) {
      // 用户正在操作键鼠：不记为已处理，等空闲后再自动发送
      state.goalNudgedKey = '';
    } else {
      state.goalNudgedKey = key;
      state.goalNudgedAt = Date.now();
      state.goalNudgedCount += 1;
      state.goalStalled = false;
      if (state.cfg.soundEnabled) playChime('normal', state.cfg.soundVolume);
      invoke('notify_if_hidden', {
        title: 'Goal 模式自动续跑',
        body: snippet(goal.objective || '已自动发送续跑指令', 64),
      }).catch(() => {});
    }
  } catch (_) {
    // 发送异常时立刻解锁，15 秒退避后允许自动重试
    state.goalNudgedKey = '';
    state.goalFailBackoffUntil = Date.now() + 15000;
  } finally {
    state.goalAutoSending = false;
  }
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
  invoke('notify_if_hidden', { title: 'Gemini Bridge 待审批', body: summary }).catch(() => {});
  if (state.booted && state.page !== 'approvals') toast('有新的本机操作待确认', 'warn', 2400);
}

const TASK_DONE_ACTIONS = new Set(['goal_finish', 'task_finish', 'task_done', 'complete_task']);

function handleTaskDoneChime() {
  const last = state.dashboard && state.dashboard.lastToolCall;
  if (!last || !last.id) return;
  const id = String(last.id);
  // 首次轮询只记录基线，避免启动时误响
  if (state.lastTaskDoneId === null) {
    state.lastTaskDoneId = id;
    return;
  }
  if (id === state.lastTaskDoneId) return;
  state.lastTaskDoneId = id;
  const action = String(last.action || '').trim().toLowerCase();
  const status = String(last.status || '').trim().toLowerCase();
  if (
    status === 'succeeded' &&
    TASK_DONE_ACTIONS.has(action) &&
    state.approvals.length === 0 &&
    state.cfg.taskDoneSound
  ) {
    playChime('done', state.cfg.soundVolume);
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
  const wasManual = state.manualRefresh;
  const manualKind = wasManual ? (state.manualRefreshKind || 'refresh') : '';
  state.manualRefresh = false;
  try {
    await fetchBackend();
    state.lastPollHHMM = hhmm();
    state.booted = true;
    if (wasManual && manualKind === 'activity') state.activityRefreshing = false;
    renderNav();
    if (wasManual && manualKind === 'activity' && state.page === 'overview' && updateActivityCardOnly()) {
      syncPageSig();
    } else {
      renderPage(false);
    }
    if (wasManual) {
      const ready = Boolean(state.dashboard && state.dashboard.service && state.dashboard.service.state === 'ready' && !state.lastError);
      const detail = state.lastError || '本机服务未就绪';
      if (manualKind === 'reconnect') {
        toast(ready ? '已重新连接到本机服务' : ('重新连接失败：' + detail), ready ? 'ok' : 'danger', ready ? 2200 : 4200);
      } else if (manualKind === 'activity') {
        if (!ready) toast('刷新失败：' + detail, 'danger', 3800);
      } else {
        toast(ready ? '已刷新' : ('刷新失败：' + detail), ready ? 'ok' : 'danger', ready ? 1500 : 3800);
      }
    }
  } finally {
    if (wasManual && manualKind === 'activity' && state.activityRefreshing) {
      state.activityRefreshing = false;
      if (state.page === 'overview') renderPage(false);
    }
    state.polling = false;
    clearTimeout(state.pollTimer);
    const keepBgPoll = Boolean(state.cfg.autoApproveAll || state.cfg.goalModeEnabled || geminiRunCmdPolicy() !== 'ask');
    if (document.hidden && !keepBgPoll) {
      state.pollTimer = 0;
      return;
    }
    const interval = document.hidden
      ? (state.cfg.autoApproveAll ? 1500 : 4500)
      : (state.cfg.autoApproveAll ? 800 : (state.approvals.length ? 1000 : 1800));
    state.pollTimer = setTimeout(pollTick, interval);
  }
}

async function manualRefresh(kind = 'refresh') {
  state.manualRefresh = true;
  state.manualRefreshKind = kind;
  clearTimeout(state.pollTimer);
  if (state.polling) {
    for (let i = 0; i < 80 && state.polling; i++) await new Promise((r) => setTimeout(r, 40));
  }
  clearTimeout(state.pollTimer);
  await pollTick();
}

/* ---------------- 导航与页面渲染 ---------------- */

function renderNav() {
  const ready = Boolean(state.dashboard && state.dashboard.service && state.dashboard.service.state === 'ready' && !state.lastError);
  const checking = !state.dashboard && !state.lastError;
  const statusText = ready ? '已连接' : (checking ? '连接中…' : '未连接');
  const statusCls = 'sub ' + (ready ? 'ok' : (checking ? '' : 'err'));
  const sub = document.getElementById('sideStatus');
  if (sub && (sub.textContent !== statusText || sub.className !== statusCls)) {
    sub.textContent = statusText;
    sub.className = statusCls;
    sub.title = statusText;
    sub.setAttribute('aria-label', statusText);
  }
  const nav = document.getElementById('nav');
  if (!nav) return;
  if (!nav.querySelector('.nav-item')) {
    nav.innerHTML = '<span class="nav-thumb" aria-hidden="true"></span>' + NAV_ITEMS.map((item) =>
      `<button type="button" class="nav-item" data-page="${item.id}" aria-label="${item.label}">${item.icon}<span class="label">${item.label}</span></button>`).join('');
    state.navThumbReady = false;
  }
  // 仅更新选中态/徽标，不重建按钮 DOM，切换带滑块位移动效
  NAV_ITEMS.forEach((item) => {
    const btn = nav.querySelector(`.nav-item[data-page="${item.id}"]`);
    if (!btn) return;
    const active = state.page === item.id;
    btn.classList.toggle('selected', active);
    if (active) btn.setAttribute('aria-current', 'page');
    else btn.removeAttribute('aria-current');
  });
  const approvalsBtn = nav.querySelector('.nav-item[data-page="approvals"]');
  if (approvalsBtn) {
    let badge = approvalsBtn.querySelector('.nav-badge');
    const count = state.approvals.length;
    if (count > 0) {
      if (!badge) {
        badge = document.createElement('span');
        badge.className = 'nav-badge';
        approvalsBtn.appendChild(badge);
      }
      badge.textContent = count > 99 ? '99+' : String(count);
    } else if (badge) {
      badge.remove();
    }
  }
  if (!state.navThumbReady || state.navThumbPage !== state.page) {
    positionNavThumb(nav, !state.navThumbReady);
    state.navThumbReady = true;
    state.navThumbPage = state.page;
  }
}

function go(page) {
  if (!NAV_ITEMS.some((n) => n.id === page)) return;
  if (state.hotkeyRecording) cancelHotkeyRecording();
  const changed = state.page !== page;
  state.page = page;
  if (changed) { state.pageSig = ''; state.navSig = ''; }
  renderNav();
  const scrollEl = document.getElementById('scroll');
  if (changed && scrollEl) scrollEl.scrollTop = 0;
  renderPage(true, changed);
  if (page === 'memory') {
    // 已有数据时后台静默刷新，保留旧列表；loadMemory 内部负责完成后的列表渲染
    loadMemory(state.memory.loaded);
  }
  if (page === 'settings') {
    refreshSystemStatus().then(() => {
      if (state.page === 'settings' && pageSignature() !== state.pageSig) renderPage(false);
    });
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
    state.cfg ? state.cfg.autoApproveAll : '',
    state.system.version,
  ].join('|');
  if (state.page === 'overview') {
    return [base,
      state.approvals.map((a) => a.id).join(','),
      (d.activeCalls || []).map((c) => c.id || c.action).join(','),
      state.activities.slice(0, 5).map((a) => `${a.id || a.seq}:${a.status}`).join(','),
      state.selectedProjectId,
      (d.connections && d.connections[0] && d.connections[0].label) || '',
      (d.lastToolCall && d.lastToolCall.sessionPath) || '',
      d.totalToolCalls != null ? d.totalToolCalls : (d.activitySeq || 0),
      mi.memoryCount, state.cfg.pasteDirectlyIntoGemini, state.cfg.hotkeyEnabled,
      state.system.hotkey, state.system.hotkeyRegistered,
      state.autoApprovedCount, state.goalStalled, state.activityRefreshing,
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
      projs.map((p) => p.id).join(','), state.autoApprovedCount, geminiRunCmdPolicy()].join('|');
  }
  if (state.page === 'settings') {
    const c = state.cfg || {};
    return [base, c.connectorName, c.hotkeyEnabled, c.goalModeEnabled, c.goalBackgroundUia, c.pasteDirectlyIntoGemini, c.soundEnabled,
      c.taskDoneSound, c.autoCheckUpdates, c.theme, c.soundVolume,
      state.system.hotkeyRegistered, state.system.hotkey, state.system.hotkeyFallback,
      state.selectedProjectId, c.currentProject || '', (d.projects || []).map((p) => p.id).join(','),
      state.updateChecking, state.updateInfo ? JSON.stringify(state.updateInfo) : ''].join('|');
  }
  return base;
}

function syncPageSig() {
  state.pageSig = pageSignature();
}

function renderPage(force, animate = false) {
  if (!state.cfg) return;
  if (state.hotkeyRecording && state.page === 'settings' && !force) return;
  if (!force && state.page === 'settings' && document.activeElement && document.activeElement.id === 'connectorName') return;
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
  if (!force) {
    const inPlace =
      (state.page === 'overview' && updateOverviewInPlace()) ||
      (state.page === 'approvals' && updateApprovalsInPlace()) ||
      (state.page === 'memory' && updateMemoryInPlace()) ||
      (state.page === 'permissions' && updatePermissionsInPlace());
    if (inPlace) {
      state.pageSig = pageSignature();
      return;
    }
  }
  pageEl.innerHTML = builder();
  state.pageSig = pageSignature();
  if (scrollEl) scrollEl.scrollTop = top;
  if (animate) {
    pageEl.classList.remove('page-enter');
    requestAnimationFrame(() => { pageEl.classList.add('page-enter'); });
  } else {
    pageEl.classList.remove('page-enter');
  }
  if (state.page === 'memory') renderMemoryList(false);
  initSegs(pageEl);
}

function pageHeader(title, actionsHTML = '') {
  return `<div class="page-head"><h1 class="page-title">${esc(title)}</h1>${actionsHTML ? `<div class="page-actions">${actionsHTML}</div>` : ''}</div>`;
}

/* ---------------- 首页 ---------------- */

function overviewHTML() {
  const d = state.dashboard || {};
  const svc = d.service || {};
  const mi = d.memoryInfo || {};
  const active = d.activeCalls || [];
  const latestSession = String(
    (active[0] && active[0].sessionPath) ||
    (d.lastToolCall && d.lastToolCall.sessionPath) ||
    (d.connections && d.connections[0] && d.connections[0].label) ||
    ''
  ).trim();
  const totalToolCalls = Number(
    d.totalToolCalls != null ? d.totalToolCalls : (d.activitySeq != null ? d.activitySeq : state.activities.length)
  );
  const ready = svc.state === 'ready' && !state.lastError;
  const checking = !state.dashboard && !state.lastError;
  let dotClass = 'danger', title = '未连接到本机服务';
  let footer = state.lastError || '请确认 Gemini Bridge 后端服务正在运行，稍后会自动重试。';
  let footerCls = state.lastError ? ' danger' : '';
  if (checking) {
    dotClass = 'accent pulse';
    title = '正在连接本机服务';
    footer = '正在读取本机 MCP 服务状态…';
    footerCls = '';
  } else if (state.approvals.length) {
    dotClass = 'warn';
    title = `等待确认（${state.approvals.length} 项）`;
    footer = '允许或拒绝后，Gemini 才会继续执行本机操作。';
    footerCls = '';
  } else if (active.length) {
    dotClass = 'accent';
    title = `正在执行：${String(active[0].action || '本机操作').slice(0, 16)}`;
    footer = 'Gemini 正在调用本机工具，结束后会自动更新。';
    footerCls = '';
  } else if (ready) {
    dotClass = '';
    title = '已连接';
    footer = `当前会话：${latestSession || '无'}`;
    footerCls = '';
  }
  const goalContinueBtn = (ready && state.goalStalled && state.activeGoal)
    ? '<button type="button" class="btn secondary" data-action="continue-goal">继续 Goal</button>'
    : '';
  const actions = `${!ready && !checking ? '<button type="button" class="btn secondary" data-action="manual-refresh" data-kind="reconnect">重新连接</button>' : ''}${goalContinueBtn}<button type="button" class="btn primary" data-action="paste-mention">复制 Gemini Bridge</button>`;
  let approvalsPreview = '';
  if (state.approvals.length) {
    approvalsPreview = `<div class="section-title">需要确认<span class="hint">${state.approvals.length > 1 ? `共 ${state.approvals.length} 项` : ''}</span></div>` +
      approvalCardHTML(state.approvals[0]) +
      (state.approvals.length > 1 ? '<button type="button" class="btn tinted sm" data-page="approvals">查看全部待审批</button>' : '');
  }
  const activityHTML = activityCardHTML();
  return `${pageHeader('首页')}
    <div class="card status-card" id="overviewStatusCard">
      <div class="status-top"><span class="status-dot ${dotClass}" id="overviewStatusDot"></span><span class="status-title" id="overviewStatusTitle">${esc(title)}</span></div>
      <div class="status-actions-row" id="overviewStatusActions">${actions}</div>
    </div>
    <div class="group-footer${footerCls}" id="overviewStatusFooter"${footer ? '' : ' hidden'}>${esc(footer)}</div>
    <div class="tiles">
      <div class="tile"><div class="label">待审批</div><div class="value-row"><span class="value" id="tileApprovals">${state.approvals.length}</span><span class="unit">项</span></div></div>
      <div class="tile"><div class="label">累计工具调用</div><div class="value-row"><span class="value" id="tileCalls">${totalToolCalls}</span><span class="unit">次</span></div></div>
      <div class="tile"><div class="label">记忆</div><div class="value-row"><span class="value" id="tileMemories">${Number(mi.memoryCount || 0)}</span><span class="unit">条</span></div></div>
    </div>
    <div id="overviewApprovalsSlot">${approvalsPreview}</div>
    <div class="section-title">最近活动</div>
    ${activityHTML}
    <div class="group-footer activity-note">在 Gemini 中调用本机工具后，记录会显示在这里。</div>`;
}

function updateOverviewInPlace() {
  const dotEl = document.getElementById('overviewStatusDot');
  const titleEl = document.getElementById('overviewStatusTitle');
  const footerEl = document.getElementById('overviewStatusFooter');
  const actionsEl = document.getElementById('overviewStatusActions');
  const tileApprovals = document.getElementById('tileApprovals');
  const tileCalls = document.getElementById('tileCalls');
  const tileMemories = document.getElementById('tileMemories');
  const approvalsSlot = document.getElementById('overviewApprovalsSlot');
  if (!dotEl || !titleEl || !footerEl || !actionsEl || !tileApprovals || !tileCalls || !tileMemories || !approvalsSlot) {
    return false;
  }
  const d = state.dashboard || {};
  const svc = d.service || {};
  const mi = d.memoryInfo || {};
  const active = d.activeCalls || [];
  const latestSession = String(
    (active[0] && active[0].sessionPath) ||
    (d.lastToolCall && d.lastToolCall.sessionPath) ||
    (d.connections && d.connections[0] && d.connections[0].label) ||
    ''
  ).trim();
  const totalToolCalls = Number(
    d.totalToolCalls != null ? d.totalToolCalls : (d.activitySeq != null ? d.activitySeq : state.activities.length)
  );
  const ready = svc.state === 'ready' && !state.lastError;
  const checking = !state.dashboard && !state.lastError;
  let dotClass = 'danger', title = '未连接到本机服务';
  let footer = state.lastError || '请确认 Gemini Bridge 后端服务正在运行，稍后会自动重试。';
  let footerCls = state.lastError ? ' danger' : '';
  if (checking) {
    dotClass = 'accent pulse';
    title = '正在连接本机服务';
    footer = '正在读取本机 MCP 服务状态…';
    footerCls = '';
  } else if (state.approvals.length) {
    dotClass = 'warn';
    title = `等待确认（${state.approvals.length} 项）`;
    footer = '允许或拒绝后，Gemini 才会继续执行本机操作。';
    footerCls = '';
  } else if (active.length) {
    dotClass = 'accent';
    title = `正在执行：${String(active[0].action || '本机操作').slice(0, 16)}`;
    footer = 'Gemini 正在调用本机工具，结束后会自动更新。';
    footerCls = '';
  } else if (ready) {
    dotClass = '';
    title = '已连接';
    footer = `当前会话：${latestSession || '无'}`;
    footerCls = '';
  }
  dotEl.className = `status-dot ${dotClass}`;
  if (titleEl.textContent !== title) titleEl.textContent = title;
  footerEl.className = `group-footer${footerCls}`;
  footerEl.hidden = !footer;
  if (footerEl.textContent !== footer) footerEl.textContent = footer;
  const apText = String(state.approvals.length);
  if (tileApprovals.textContent !== apText) tileApprovals.textContent = apText;
  const callText = String(totalToolCalls);
  if (tileCalls.textContent !== callText) tileCalls.textContent = callText;
  const memText = String(Number(mi.memoryCount || 0));
  if (tileMemories.textContent !== memText) tileMemories.textContent = memText;
  const nextApprovals = state.approvals.length
    ? `<div class="section-title">需要确认<span class="hint">${state.approvals.length > 1 ? `共 ${state.approvals.length} 项` : ''}</span></div>` +
      approvalCardHTML(state.approvals[0]) +
      (state.approvals.length > 1 ? '<button type="button" class="btn tinted sm" data-page="approvals">查看全部待审批</button>' : '')
    : '';
  if (approvalsSlot.dataset.sig !== (state.approvals.map((a) => a.id).join(',') || '')) {
    approvalsSlot.dataset.sig = state.approvals.map((a) => a.id).join(',');
    approvalsSlot.innerHTML = nextApprovals;
  }
  const actionSig = `${ready ? 1 : 0}:${checking ? 1 : 0}:${state.goalStalled && state.activeGoal ? 1 : 0}`;
  if (actionsEl.dataset.sig !== actionSig) {
    actionsEl.dataset.sig = actionSig;
    const goalContinueBtn = (ready && state.goalStalled && state.activeGoal)
      ? '<button type="button" class="btn secondary" data-action="continue-goal">继续 Goal</button>'
      : '';
    actionsEl.innerHTML = `${!ready && !checking ? '<button type="button" class="btn secondary" data-action="manual-refresh" data-kind="reconnect">重新连接</button>' : ''}${goalContinueBtn}<button type="button" class="btn primary" data-action="paste-mention">复制 Gemini Bridge</button>`;
  }
  updateActivityCardOnly();
  return true;
}

function activityCardHTML() {
  if (state.activityRefreshing) {
    return '<div class="card state-card" id="activityCard"><div class="state-loading"><span class="spinner" aria-hidden="true"></span><span>正在刷新活动…</span></div></div>';
  }
  if (!state.activities.length) {
    return '<div class="card state-card" id="activityCard"><div class="state-loading"><span>暂无最近活动</span></div></div>';
  }
  const rows = state.activities.slice(0, 5).map((item) => activityRowHTML(item)).join('');
  return `<div class="card flush activity-card" id="activityCard">${rows}</div>`;
}

function updateActivityCardOnly() {
  const card = document.getElementById('activityCard');
  if (!card) return false;
  if (!state.activityRefreshing && state.activities.length && card.classList.contains('activity-card')) {
    const items = state.activities.slice(0, 5);
    const existingRows = card.querySelectorAll('.activity-row');
    if (existingRows.length === items.length) {
      const map = {
        succeeded: ['成功', 'ok'], failed: ['失败', 'danger'], denied: ['已拒绝', 'danger'], running: ['执行中', 'accent'],
      };
      items.forEach((item, i) => {
        const row = existingRows[i];
        const actEl = row.querySelector('.activity-action');
        const mainEl = row.querySelector('.activity-main');
        const stEl = row.querySelector('.status-text');
        const actionTxt = String(item.action || 'tool');
        if (actEl && actEl.textContent !== actionTxt) actEl.textContent = actionTxt;
        const summary = snippet(flatten(item.summary || ''), 110);
        let sumEl = row.querySelector('.activity-summary');
        if (summary) {
          if (!sumEl && mainEl) {
            sumEl = document.createElement('div');
            sumEl.className = 'activity-summary';
            mainEl.appendChild(sumEl);
          }
          if (sumEl && sumEl.textContent !== summary) sumEl.textContent = summary;
        } else if (sumEl) {
          sumEl.remove();
        }
        const st = String(item.status || '');
        const [stText, stCls] = map[st] || [st || '完成', 'muted'];
        if (stEl) {
          const nextCls = `status-text ${stCls}`;
          if (stEl.className !== nextCls) stEl.className = nextCls;
          if (stEl.textContent !== stText) stEl.textContent = stText;
        }
      });
      return true;
    }
    // 行数变化时也只替换卡片内部，保留 .card 外壳与 squircle 遮罩
    card.innerHTML = items.map((item) => activityRowHTML(item)).join('');
    return true;
  }
  card.outerHTML = activityCardHTML();
  return true;
}

function activityRowHTML(item) {
  const map = {
    succeeded: ['成功', 'ok'], failed: ['失败', 'danger'], denied: ['已拒绝', 'danger'], running: ['执行中', 'accent'],
  };
  const st = String(item.status || '');
  const [stText, stCls] = map[st] || [st || '完成', 'muted'];
  const summary = flatten(item.summary || '');
  return `<div class="activity-row">
    <div class="activity-main">
      <div class="mono activity-action">${esc(item.action || 'tool')}</div>
      ${summary ? `<div class="activity-summary">${esc(snippet(summary, 110))}</div>` : ''}
    </div>
    <span class="status-text ${stCls}">${esc(stText)}</span>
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

function approvalsBodyHTML() {
  if (!state.approvals.length) {
    return `<div class="card empty-card">
      <div class="empty-title">没有待审批的操作</div>
      <div class="empty-actions"><button type="button" class="btn secondary sm" data-page="permissions">打开权限设置</button></div>
    </div>
    <div class="group-footer approvals-note">需要确认的本机工具调用会出现在这里。</div>`;
  }
  return state.approvals.map((a) => approvalCardHTML(a)).join('');
}

function approvalsHTML() {
  return `${pageHeader('审批')}<div id="approvalsBody">${approvalsBodyHTML()}</div>`;
}

function updateApprovalsInPlace() {
  const body = document.getElementById('approvalsBody');
  if (!body) return false;
  body.innerHTML = approvalsBodyHTML();
  return true;
}

function updateMemoryInPlace() {
  const listEl = document.getElementById('memList');
  if (!listEl) return false;
  const mi = memoryInfo();
  const enabled = mi.enabled === true;
  const sw = document.querySelector('#page [data-action="mem-toggle-auto"]');
  if (sw) {
    sw.classList.toggle('on', enabled);
    sw.setAttribute('aria-checked', String(enabled));
  }
  renderMemoryList(false);
  return true;
}

/* ---------------- 记忆页 ---------------- */

function memoryInfo() {
  return (state.dashboard && state.dashboard.memoryInfo) || (state.memory.data && state.memory.data.memoryInfo) || {};
}

async function loadMemory(force = false) {
  if (state.memory.loading && !force) return;
  if (state.memory.loaded && !force && !state.memory.error) return;
  const seq = ++state.memory.reqSeq;
  state.memory.loading = true;
  state.memory.error = '';
  if (state.page === 'memory') renderMemoryList();
  try {
    const data = await bridge('memory.list', { limit: 300 });
    if (seq !== state.memory.reqSeq) return;
    state.memory.data = data || { memories: [], projects: [], checkpoints: [], memoryInfo: {} };
    state.memory.loaded = true;
    state.memory.error = '';
  } catch (e) {
    if (seq !== state.memory.reqSeq) return;
    state.memory.error = friendlyError(e, 'memory.list');
  } finally {
    if (seq === state.memory.reqSeq) {
      state.memory.loading = false;
      if (state.page === 'memory') renderMemoryList();
    }
  }
}

function memoryHTML() {
  const mi = memoryInfo();
  const enabled = mi.enabled === true;
  const header = pageHeader('记忆',
    '<button type="button" class="btn primary sm" data-action="mem-new">新建记忆</button><button type="button" class="btn secondary sm" data-action="mem-open-dir">记忆文件夹</button>');
  const tabs = [['memories', '记忆'], ['checkpoints', '快照'], ['projects', '项目包']].map(([v, l]) =>
    `<button type="button" role="tab" aria-selected="${state.memory.tab === v}" class="${state.memory.tab === v ? 'selected' : ''}" data-mem-tab="${v}">${l}</button>`).join('');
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
        <div class="mem-active-title">自动防失忆</div>
        <div class="mem-active-controls">
          <button type="button" class="btn secondary sm" data-action="mem-change-dir">更改位置</button>
          <button type="button" class="btn secondary sm" data-action="mem-compact">压缩存档</button>
          <button type="button" class="switch ${enabled ? 'on' : ''}" role="switch" aria-checked="${enabled}" aria-label="自动防失忆" data-action="mem-toggle-auto"><span class="knob"></span></button>
        </div>
      </div>
    </div>
    <div class="group-footer">自动防失忆开启后自动维护会话记忆。点压缩存档可保存当前进度快照。</div>`;
}

function renderMemoryList(animate = false) {
  const listEl = document.getElementById('memList');
  if (!listEl) return;
  const paint = (html) => {
    listEl.innerHTML = html;
    if (animate) {
      listEl.classList.remove('list-enter');
      void listEl.offsetWidth;
      listEl.classList.add('list-enter');
    } else {
      listEl.classList.remove('list-enter');
    }
  };
  if (state.memory.loading && !state.memory.loaded) {
    paint(`<div class="card state-card"><div class="state-loading"><span class="spinner" aria-hidden="true"></span><span>正在读取记忆…</span></div></div>`);
    return;
  }
  if (state.memory.error && !state.memory.loaded) {
    paint(`<div class="card state-card">
      <div class="state-title">无法读取记忆</div>
      <div class="state-desc">${esc(state.memory.error)}</div>
      <button type="button" class="btn primary sm" data-action="mem-retry">重试</button>
    </div>`);
    return;
  }
  const data = state.memory.data || { memories: [], checkpoints: [], projects: [] };
  const q = state.memory.search.trim().toLowerCase();
  const tab = state.memory.tab;
  const matches = (parts) => !q || parts.join(' ').toLowerCase().includes(q);
  const errBanner = state.memory.error
    ? `<div class="inline-error" role="alert"><span>${esc(state.memory.error)}</span><button type="button" class="btn ghost sm" data-action="mem-retry">重试</button></div>`
    : '';
  const clearBtn = q ? '<button type="button" class="btn secondary sm" data-action="mem-clear-search">清除搜索</button>' : '';
  let out = errBanner;
  if (tab === 'checkpoints') {
    const items = (data.checkpoints || []).filter((c) => matches([c.id, c.title, c.workspace, c.preview]));
    if (!items.length) {
      out += `<div class="card empty-card"><div class="empty-title">${q ? '没有匹配的快照' : '暂无快照'}</div><div class="empty-desc">${q ? '换一个关键词试试。' : '可在下方点击「压缩存档」生成快照。'}</div>${clearBtn}</div>`;
      paint(out);
      return;
    }
    out += items.slice(0, 40).map((c) => `<div class="card">
      <div class="mem-card-head">
        <div class="mem-meta"><span class="mem-kind accent">${c.auto ? '自动快照' : '手动快照'}</span><span>${esc(String(c.createdAt || '').slice(0, 16))}</span></div>
        <div class="mem-actions">
          <button type="button" class="btn secondary sm" data-action="ck-inject" data-id="${esc(c.id)}">注入当前对话</button>
          <button type="button" class="btn tinted sm" data-action="ck-inject-new" data-id="${esc(c.id)}">在新对话注入</button>
          <button type="button" class="btn destructive sm" data-action="ck-delete" data-id="${esc(c.id)}">删除</button>
        </div>
      </div>
      <div class="mem-title">${esc(c.title || c.id)}</div>
      ${c.preview ? `<div class="mem-snippet">${esc(snippet(c.preview, 110))}</div>` : ''}
    </div>`).join('');
    paint(out);
    return;
  }
  if (tab === 'projects') {
    let items = data.projects || [];
    if (q) items = items.filter((p) => String(p.name || '').toLowerCase().includes(q));
    if (!items.length) {
      out += `<div class="card empty-card"><div class="empty-title">${q ? '没有匹配的项目记忆库' : '还没有项目记忆库'}</div><div class="empty-desc">${q ? '换一个关键词试试。' : '在 Gemini 中保存记忆后会自动按项目分组。'}</div>${clearBtn}</div>`;
      paint(out);
      return;
    }
    out += items.slice(0, 30).map((p) => `<div class="card">
      <div class="mem-active-row">
        <div><div class="mem-title" style="margin:0">${esc(p.name)}</div><div class="mem-snippet" style="margin-top:3px">共 ${Number(p.count || 0)} 条记忆</div></div>
        <div class="mem-active-controls">
          <button type="button" class="btn secondary sm" data-action="proj-inject" data-project="${esc(p.name)}">注入当前对话</button>
          <button type="button" class="btn tinted sm" data-action="proj-inject-new" data-project="${esc(p.name)}">在新对话注入</button>
        </div>
      </div>
    </div>`).join('');
    paint(out);
    return;
  }
  const items = (data.memories || []).filter((m) => {
    const tags = Array.isArray(m.tags) ? m.tags : (m.tags ? String(m.tags).split(/[,，]/) : []);
    return matches([m.title, m.content, m.project, tags.join(' '), (m.refs || []).join(' ')]);
  });
  if (!items.length) {
    out += `<div class="card empty-card"><div class="empty-title">${q ? '没有匹配的记忆' : '还没有记忆'}</div><div class="empty-desc">${q ? '换一个关键词试试，或按 Esc 清空搜索。' : '点击右上角「新建记忆」创建第一条本地记忆。'}</div>${clearBtn}</div>`;
    paint(out);
    return;
  }
  out += items.slice(0, 40).map((m) => {
    const [label, tone] = KIND_META[m.kind] || KIND_META.fact;
    const tags = Array.isArray(m.tags) ? m.tags : (m.tags ? String(m.tags).split(/[,，]/).map((x) => x.trim()).filter(Boolean) : []);
    return `<div class="card">
      <div class="mem-card-head">
        <div class="mem-meta"><span class="mem-kind ${tone}">${label}</span><span>${esc(String(m.project || 'global').slice(0, 18))}</span></div>
        <div class="mem-actions">
          <button type="button" class="btn secondary sm" data-action="mem-inject" data-id="${esc(m.id)}">注入</button>
          <button type="button" class="btn tinted sm" data-action="mem-inject-new" data-id="${esc(m.id)}">新对话</button>
          <button type="button" class="btn ghost sm" data-action="mem-edit" data-id="${esc(m.id)}">编辑</button>
          <button type="button" class="btn destructive sm" data-action="mem-delete" data-id="${esc(m.id)}">删除</button>
        </div>
      </div>
      <div class="mem-title">${esc(m.title || '')}</div>
      <div class="mem-snippet">${esc(snippet(m.content || '', 100))}</div>
      ${tags.length ? `<div class="mem-tags">标签：${esc(tags.join('、'))}</div>` : ''}
    </div>`;
  }).join('');
  paint(out);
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

async function pasteAction(text, label, newChat = false, autoSend = false) {
  try {
    const msg = await invoke('paste_to_gemini', {
      text,
      newChat: Boolean(newChat),
      paste: Boolean(state.cfg.pasteDirectlyIntoGemini),
      autoSend: Boolean(autoSend),
    });
    toast(`${label}：${msg}`, 'ok', 3200);
  } catch (e) {
    toast(`${label} 失败：${friendlyError(e)}`, 'danger', 3600);
  }
}

async function injectCheckpoint(ckId, newChat) {
  const data = state.memory.data || {};
  const ck = (data.checkpoints || []).find((c) => c.id === ckId);
  if (!ck) { toast('未找到该快照', 'danger'); return; }
  const prefix = mentionPrefix(state.cfg.connectorName);
  const wsNote = ck.workspace ? `（工作区：${ck.workspace}）` : '';
  try {
    if (Number(ck.chars || 0) > 3200) {
      const prompt = `${prefix}请调用 machine_load_checkpoint(checkpoint_id="${ck.id}") 读取交接快照「${ck.title || ck.id}」${wsNote}，然后简明总结当前进度与下一步计划，等待我指示继续。\n快照摘要：${String(ck.preview || '').slice(0, 300)}\n`;
      await pasteAction(prompt, `快照 ${String(ck.title || ck.id).slice(0, 12)}`, newChat);
      return;
    }
    const res = await bridge('memory.checkpoint_read', { id: ck.id, maxChars: 3200 });
    const body = String((res && res.body) || ck.preview || '');
    const prompt = `${prefix}以下是我从本机快照「${ck.title || ck.id}」（ID: ${ck.id}）${wsNote}注入的交接上下文，请直接恢复状态、简明复述下一步计划并等待我继续指令：\n\n${body}\n`;
    await pasteAction(prompt, `快照 ${String(ck.title || ck.id).slice(0, 12)}`, newChat);
  } catch (e) {
    toast('读取快照失败：' + friendlyError(e), 'danger', 3600);
  }
}

async function injectMemory(memId, newChat) {
  const data = state.memory.data || {};
  const rec = (data.memories || []).find((m) => m.id === memId);
  if (!rec) { toast('未找到该记忆', 'danger'); return; }
  await pasteAction(buildMemoriesPrompt([rec]), `注入 ${String(rec.title || '').slice(0, 12)}`, newChat);
}

async function injectProject(project, newChat) {
  const data = state.memory.data || {};
  const all = (data.memories || []).filter((m) => (m.project || 'global') === project);
  const pins = all.filter((m) => m.kind === 'pin');
  const extras = all.filter((m) => m.kind !== 'pin').slice(0, 3);
  const chosen = (pins.length ? pins.slice(0, 8).concat(extras) : all.slice(0, 8)).slice(0, 10);
  await pasteAction(buildMemoriesPrompt(chosen), `项目包 ${String(project).slice(0, 12)}`, newChat);
}

/* ---------------- 权限页 ---------------- */

function permissionsHTML() {
  const header = pageHeader('权限');
  const d = state.dashboard || {};
  const ready = Boolean(d.service && d.service.state === 'ready' && !state.lastError);
  const autoOn = ready && Boolean(state.cfg.autoApproveAll);
  const policies = d.policies || [];
  let html = header;
  html += `<div class="card auto-card">
    <div class="auto-title">完全自动审批</div>
    <button type="button" id="autoApproveSwitch" class="switch ${autoOn ? 'on' : ''}" role="switch" aria-checked="${autoOn}" aria-label="完全自动审批" data-action="toggle-auto-approve"${ready ? '' : ' disabled'}><span class="knob"></span></button>
  </div>
  <div class="auto-meta-row">
    <div class="auto-count" id="autoApprovedCount">本次运行已自动放行 ${Number(state.autoApprovedCount || 0)} 次</div>
    <button type="button" class="btn secondary sm" data-action="reset-policies">恢复默认询问策略</button>
  </div>`;
  const entry = policies.find((p) => p.projectId === state.selectedProjectId) || policies[0];
  if (!entry) {
    return html + `<div class="card empty-card"><div class="empty-title">未找到项目权限策略</div><div class="empty-desc">请确认本机 Gemini Bridge 服务正在运行，并已登记工作区项目。</div><button type="button" class="btn secondary sm" data-action="manual-refresh">重新检测</button></div>`;
  }
  const pid = String(entry.projectId || '');
  const rev = Number(entry.revision || 1);
  const policy = entry.policy || {};
  const plugins = policy.plugins || {};
  html += `<div class="section-title">项目权限</div>`;
  html += `<div class="card policy-card" id="policyCard" data-project="${esc(pid)}" data-revision="${rev}">`;
  POLICY_LABELS.forEach(([key, label]) => {
    const cur = key.startsWith('plugin:') ? (plugins[key.split(':')[1]] || 'ask') : (policy[key] || 'ask');
    const seg = DECISION_CHOICES.map(([val, txt]) => `<button type="button" aria-pressed="${cur === val}" class="${cur === val ? 'selected' : ''}" data-action="set-policy" data-project="${esc(pid)}" data-revision="${rev}" data-key="${esc(key)}" data-val="${val}">${txt}</button>`).join('');
    html += `<div class="policy-row"><span class="policy-label">${esc(label)}</span><div class="seg" role="group" aria-label="${esc(label)}">${seg}</div></div>`;
  });
  const grcVal = geminiRunCmdPolicy();
  const grcSeg = DECISION_CHOICES.map(([val, txt]) => `<button type="button" aria-pressed="${grcVal === val}" class="${grcVal === val ? 'selected' : ''}" data-action="set-gemini-run-cmd" data-val="${val}">${txt}</button>`).join('');
  html += `<div class="policy-row"><span class="policy-label">Gemini 运行命令</span><div class="seg" id="geminiRunCmdSeg" role="group" aria-label="Gemini 运行命令">${grcSeg}</div></div>`;
  html += '</div>';
  return html;
}

function updatePermissionsInPlace() {
  const countEl = document.getElementById('autoApprovedCount');
  const swEl = document.getElementById('autoApproveSwitch');
  const cardEl = document.getElementById('policyCard');
  if (!countEl || !swEl || !cardEl) return false;
  const d = state.dashboard || {};
  const policies = d.policies || [];
  const entry = policies.find((p) => p.projectId === state.selectedProjectId) || policies[0];
  if (!entry) return false;
  const ready = Boolean(d.service && d.service.state === 'ready' && !state.lastError);
  const autoOn = ready && Boolean(state.cfg.autoApproveAll);
  swEl.classList.toggle('on', autoOn);
  swEl.setAttribute('aria-checked', String(autoOn));
  swEl.disabled = !ready;
  const nextCount = `本次运行已自动放行 ${Number(state.autoApprovedCount || 0)} 次`;
  if (countEl.textContent !== nextCount) countEl.textContent = nextCount;
  const grcSeg = document.getElementById('geminiRunCmdSeg');
  if (grcSeg) {
    const grcVal = geminiRunCmdPolicy();
    grcSeg.querySelectorAll('button[data-action="set-gemini-run-cmd"]').forEach((btn) => {
      const selected = btn.dataset.val === grcVal;
      btn.classList.toggle('selected', selected);
      btn.setAttribute('aria-pressed', String(selected));
    });
    positionSegThumb(grcSeg, false);
  }
  const pid = String(entry.projectId || '');
  const rev = Number(entry.revision || 1);
  if (cardEl.dataset.project !== pid) return false;
  cardEl.dataset.revision = String(rev);
  const policy = entry.policy || {};
  const plugins = policy.plugins || {};
  cardEl.querySelectorAll('button[data-action="set-policy"]').forEach((btn) => {
    btn.dataset.revision = String(rev);
    const key = btn.dataset.key || '';
    const cur = key.startsWith('plugin:') ? (plugins[key.split(':')[1]] || 'ask') : (policy[key] || 'ask');
    const selected = cur === btn.dataset.val;
    btn.classList.toggle('selected', selected);
    btn.setAttribute('aria-pressed', String(selected));
  });
  cardEl.querySelectorAll('.seg').forEach((seg) => positionSegThumb(seg, false));
  return true;
}

/* ---------------- 设置页 ---------------- */

function settingsHTML() {
  const c = state.cfg;
  const header = pageHeader('设置');
  const themeOpts = [['auto', '系统'], ['light', '浅色'], ['dark', '深色']].map(([v, l]) =>
    `<button type="button" role="radio" aria-checked="${c.theme === v}" aria-pressed="${c.theme === v}" class="${c.theme === v ? 'selected' : ''}" data-action="set-theme" data-theme="${v}">${l}</button>`).join('');
  const toggleRow = (title, key, value) => `<div class="row"><div class="row-left"><div class="row-title">${title}</div></div>
    <div class="row-control"><button type="button" class="switch ${value ? 'on' : ''}" role="switch" aria-checked="${Boolean(value)}" aria-label="${title}" data-setting-toggle="${key}"><span class="knob"></span></button></div></div>`;
  const upd = state.updateInfo;
  let updTxt = `当前版本 v${state.system.version}`, updCls = 'muted', hasUpd = false;
  if (state.updateChecking) { updTxt = '正在检查更新…'; updCls = 'muted'; }
  else if (upd && upd.hasUpdate) { updTxt = `发现新版本 v${upd.latestVersion}（当前 v${state.system.version}）`; updCls = 'warn'; hasUpd = true; }
  else if (upd && upd.error) { updTxt = `检查更新失败：${friendlyError(upd.error)}`; updCls = 'danger'; }
  else if (upd && upd.checked) { updTxt = `已是最新版本 v${state.system.version}`; updCls = 'ok'; }
  const vol = Math.max(0, Math.min(100, Number(c.soundVolume) || 0));
  const projectName = state.selectedProjectId || '未登记项目';
  return `${header}
    <div class="section-title">通用</div>
    <div class="card tight" id="generalCard">
      <div class="row" id="appearanceRow"><div class="row-left"><div class="row-title">外观</div></div>
        <div class="row-control"><div class="seg" id="themeSeg" role="group" aria-label="外观">${themeOpts}</div></div></div>
      ${toggleRow('待审批时播放提示音', 'soundEnabled', c.soundEnabled)}
      ${toggleRow('任务完成时播放提示音', 'taskDoneSound', c.taskDoneSound)}
      <div class="row volume-row"><div class="row-left"><div class="row-title">提示音量</div></div>
        <div class="row-control volume-control">
          <button type="button" class="btn ghost sm" data-action="test-approval-sound">试听审批</button>
          <button type="button" class="btn ghost sm" data-action="test-done-sound">试听完成</button>
          <input class="slider" id="volumeSlider" type="range" min="0" max="100" step="1" aria-label="提示音量" value="${vol}" style="--val:${vol}%">
          <span class="inline-label" id="volumeLabel">${vol}%</span>
        </div>
      </div>
      ${toggleRow('自动打开 Gemini', 'pasteDirectlyIntoGemini', c.pasteDirectlyIntoGemini)}
      ${toggleRow('Goal 模式', 'goalModeEnabled', c.goalModeEnabled)}
      ${toggleRow('无障碍模式', 'goalBackgroundUia', c.goalBackgroundUia)}
    </div>
    <div class="group-footer">无障碍模式开启后通过系统无障碍实现后台续跑。</div>
    <div class="section-title">连接</div>
    <div class="card tight" id="connectorCard">
      <div class="row" id="hotkeyRow">
        <div class="row-left"><div class="row-title">全局热键</div></div>
        <div class="row-control">
          <button type="button" class="hotkey-recorder" id="hotkeyRecorder" data-action="record-hotkey" aria-label="录制全局热键" ${c.hotkeyEnabled ? '' : 'disabled'}><span id="hotkeyDisplay">${esc(displayHotkey(state.system.hotkey || 'Alt+Shift+G'))}</span></button>
          <button type="button" class="switch ${c.hotkeyEnabled ? 'on' : ''}" role="switch" aria-checked="${Boolean(c.hotkeyEnabled)}" aria-label="全局热键" data-setting-toggle="hotkeyEnabled"><span class="knob"></span></button>
        </div>
      </div>
      <div class="row" id="connectorRow">
        <div class="row-left"><div class="row-title">连接器名称</div></div>
        <div class="row-control connector-control">
          <input class="input connector-input" id="connectorName" maxlength="64" required aria-label="连接器名称" title="${esc(c.connectorName)}" value="${esc(c.connectorName)}">
          <span class="save-hint" id="connectorSaved" aria-live="polite"></span>
        </div>
      </div>
    </div>
    <div class="group-footer">连接器名称需与 Gemini 内的连接器一致。</div>
    <div class="section-title">软件</div>
    <div class="card update-card">
      ${toggleRow('自动检查更新', 'autoCheckUpdates', c.autoCheckUpdates)}
      <div class="update-row">
        <div><div class="card-title">版本与更新</div><div class="update-line ${updCls}">${esc(updTxt)}</div></div>
        <div class="row-control">
          ${hasUpd ? '<button type="button" class="btn primary sm" data-action="open-release">打开下载页</button>' : '<button type="button" class="btn ghost sm" data-action="open-release">发布页</button>'}
          <button type="button" class="btn secondary sm" data-action="check-update" ${state.updateChecking ? 'disabled' : ''}>${state.updateChecking ? '检查中…' : '检查更新'}</button>
        </div>
      </div>
    </div>
    <div class="group-footer">检查更新通过 GitHub Releases 获取版本。发现新版本时会打开下载页，由你手动下载安装。</div>
    <div class="card">
      <div class="settings-actions">
        <div><div class="card-title">关于</div><div class="card-desc">Gemini Bridge Desktop v${state.system.version}。关闭窗口后会最小化到托盘继续运行。</div></div>
        <button type="button" class="btn destructive sm" data-action="quit-app">退出应用</button>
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
    await enqueuePolicySave(pid, async () => {
      const rev = Number(entry.revision || 1);
      const nextPolicy = JSON.parse(JSON.stringify(entry.policy || {}));
      const plugins = Object.assign({}, nextPolicy.plugins || {});
      for (const [key] of POLICY_LABELS) {
        const val = (keepReadAllow && key === 'read') ? 'allow' : decision;
        if (key.startsWith('plugin:')) plugins[key.split(':')[1]] = val;
        else nextPolicy[key] = val;
      }
      nextPolicy.plugins = plugins;
      const res = await bridge('policy.save', { projectId: pid, policy: nextPolicy, revision: rev });
      entry.policy = (res && res.policy) || nextPolicy;
      if (res && Number.isFinite(Number(res.revision))) entry.revision = Number(res.revision);
    });
  }
}

const _policyQueues = new Map();

function enqueuePolicySave(pid, fn) {
  const prev = _policyQueues.get(pid) || Promise.resolve();
  const next = prev.then(fn, fn);
  _policyQueues.set(pid, next.catch(() => {}));
  return next;
}

async function setPolicyField(el) {
  const pid = el.dataset.project;
  const key = el.dataset.key;
  const val = el.dataset.val;
  const policies = (state.dashboard && state.dashboard.policies) || [];
  const entry = policies.find((p) => String(p.projectId) === pid);
  if (!entry) return;
  const currentVal = key.startsWith('plugin:')
    ? (((entry.policy || {}).plugins || {})[key.split(':')[1]] || 'ask')
    : ((entry.policy || {})[key] || 'ask');
  if (currentVal === val) return;
  if (state.cfg.autoApproveAll) {
    state.cfg = Object.assign({}, state.cfg, { autoApproveAll: false });
    const autoSwitch = document.querySelector('[data-action="toggle-auto-approve"]');
    if (autoSwitch) {
      autoSwitch.classList.remove('on');
      autoSwitch.setAttribute('aria-checked', 'false');
    }
    syncPageSig();
    saveConfig({ autoApproveAll: false }).then(() => syncPageSig()).catch(() => {});
  }
  const prevPolicy = JSON.parse(JSON.stringify(entry.policy || {}));
  const nextPolicy = JSON.parse(JSON.stringify(entry.policy || {}));
  if (key.startsWith('plugin:')) {
    nextPolicy.plugins = Object.assign({}, nextPolicy.plugins || {}, { [key.split(':')[1]]: val });
  } else {
    nextPolicy[key] = val;
  }
  // Optimistic UI: move the segmented thumb immediately, apply uniformly to all registered projects
  const snapshots = policies.map((p) => {
    const prev = JSON.parse(JSON.stringify(p.policy || {}));
    const next = JSON.parse(JSON.stringify(p.policy || {}));
    if (key.startsWith('plugin:')) {
      next.plugins = Object.assign({}, next.plugins || {}, { [key.split(':')[1]]: val });
    } else {
      next[key] = val;
    }
    p.policy = next;
    return { p, prev, next: JSON.parse(JSON.stringify(next)) };
  });
  syncPageSig();
  const seg = el.closest('.seg');
  if (seg) {
    seg.querySelectorAll('button').forEach((b) => {
      const on = b === el;
      b.classList.toggle('selected', on);
      b.setAttribute('aria-pressed', String(on));
    });
    positionSegThumb(seg);
  }
  snapshots.forEach(({ p, prev, next }) => {
    const targetPid = String(p.projectId || '');
    if (!targetPid) return;
    enqueuePolicySave(targetPid, async () => {
      const rev = Number(p.revision || el.dataset.revision || 1);
      try {
        const res = await bridge('policy.save', { projectId: targetPid, policy: next, revision: rev });
        if (res && Number.isFinite(Number(res.revision))) {
          p.revision = Number(res.revision);
          document.querySelectorAll('[data-action="set-policy"]').forEach((b) => {
            if (b.dataset.project === targetPid) b.dataset.revision = String(p.revision);
          });
        }
        if (JSON.stringify(p.policy) === JSON.stringify(next) && res && res.policy) {
          p.policy = res.policy;
        }
        syncPageSig();
      } catch (e) {
        p.policy = prev;
        toast('保存权限失败：' + friendlyError(e), 'danger', 3600);
        await refreshAndRender(true);
      }
    });
  });
}

function applyPolicyUIOptimistic(decision, keepReadAllow) {
  const policies = (state.dashboard && state.dashboard.policies) || [];
  policies.forEach((entry) => {
    const nextPolicy = JSON.parse(JSON.stringify(entry.policy || {}));
    const plugins = Object.assign({}, nextPolicy.plugins || {});
    for (const [key] of POLICY_LABELS) {
      const val = (keepReadAllow && key === 'read') ? 'allow' : decision;
      if (key.startsWith('plugin:')) plugins[key.split(':')[1]] = val;
      else nextPolicy[key] = val;
    }
    nextPolicy.plugins = plugins;
    entry.policy = nextPolicy;
  });
  document.querySelectorAll('.seg').forEach((seg) => {
    const probe = seg.querySelector('button[data-action="set-policy"]');
    if (!probe) return;
    const key = probe.dataset.key;
    const targetVal = (keepReadAllow && key === 'read') ? 'allow' : decision;
    const targetBtn = seg.querySelector(`button[data-action="set-policy"][data-val="${targetVal}"]`);
    if (!targetBtn) return;
    seg.querySelectorAll('button').forEach((b) => {
      const active = b === targetBtn;
      b.classList.toggle('selected', active);
      b.setAttribute('aria-pressed', String(active));
    });
    positionSegThumb(seg);
  });
}

function syncGeminiRunCmdSegUI(val) {
  const seg = document.getElementById('geminiRunCmdSeg');
  if (!seg) return;
  seg.querySelectorAll('button[data-action="set-gemini-run-cmd"]').forEach((btn) => {
    const selected = btn.dataset.val === val;
    btn.classList.toggle('selected', selected);
    btn.setAttribute('aria-pressed', String(selected));
  });
  positionSegThumb(seg, false);
}

async function setAutoApprove(enabled, el) {
  const on = Boolean(enabled);
  const patch = on
    ? { autoApproveAll: true, geminiRunCommandPolicy: 'allow', autoAllowGeminiRunCommand: true }
    : { autoApproveAll: false };
  state.cfg = Object.assign({}, state.cfg, patch);
  if (el) {
    el.classList.toggle('on', on);
    el.setAttribute('aria-checked', String(on));
  }
  if (on) {
    applyPolicyUIOptimistic('allow', false);
    syncGeminiRunCmdSegUI('allow');
  }
  syncPageSig();
  await saveConfig(patch);
  if (on) {
    try {
      await bulkPolicy('allow', false);
      syncPageSig();
    } catch (e) {
      await refreshAndRender(true);
    }
  }
}

async function resetPolicies() {
  const patch = { autoApproveAll: false, geminiRunCommandPolicy: 'ask', autoAllowGeminiRunCommand: false };
  state.cfg = Object.assign({}, state.cfg, patch);
  const autoSwitch = document.querySelector('[data-action="toggle-auto-approve"]');
  if (autoSwitch) {
    autoSwitch.classList.remove('on');
    autoSwitch.setAttribute('aria-checked', 'false');
  }
  applyPolicyUIOptimistic('ask', true);
  syncGeminiRunCmdSegUI('ask');
  syncPageSig();
  await saveConfig(patch);
  try {
    await bulkPolicy('ask', true);
    syncPageSig();
  } catch (e) {
    await refreshAndRender(true);
  }
}

async function toggleSetting(key, el) {
  const next = !Boolean(state.cfg[key]);
  el.classList.toggle('on', next);
  el.setAttribute('aria-checked', String(next));
  state.cfg = Object.assign({}, state.cfg, { [key]: next });
  syncPageSig();
  await saveConfig({ [key]: next });
  if (key === 'goalModeEnabled') {
    bridge('settings.set', { goalModeEnabled: next }).catch(() => {});
  }
  if (key === 'hotkeyEnabled') {
    if (!next) state.hotkeyRecording = false;
    try {
      const res = await invoke('set_hotkey_enabled', { enabled: next });
      state.system.hotkeyRegistered = Boolean(res && res.hotkeyRegistered);
      if (res && res.hotkey) state.system.hotkey = res.hotkey;
      state.system.hotkeyFallback = Boolean(res && res.hotkeyFallback);
    } catch (_) {
      state.system.hotkeyRegistered = false;
    }
    updateHotkeyRecorderUi();
    if (next && state.system.hotkeyRegistered === false) {
      toast('全局热键注册失败：可能已被其他程序占用', 'warn', 2600);
    }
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
    case 'manual-refresh': {
      const kind = el && el.dataset.kind === 'reconnect'
        ? 'reconnect'
        : (el && el.dataset.kind === 'activity' ? 'activity' : 'refresh');
      if (kind === 'activity') {
        if (state.activityRefreshing) break;
        state.activityRefreshing = true;
        if (!updateActivityCardOnly()) renderPage(true);
        else syncPageSig();
        await manualRefresh('activity');
        break;
      }
      const isBtn = el && el.tagName === 'BUTTON';
      const oldText = isBtn ? el.textContent : '';
      if (isBtn) { el.disabled = true; el.textContent = kind === 'reconnect' ? '连接中…' : '刷新中…'; }
      await manualRefresh(kind);
      if (isBtn && el.isConnected) { el.disabled = false; el.textContent = oldText; }
      break;
    }
    case 'paste-mention':
      await pasteAction(mentionPrefix(state.cfg.connectorName), '@' + state.cfg.connectorName.replace(/^@+/, ''));
      break;
    case 'continue-goal': {
      const prompt = buildGoalContinuePrompt(state.activeGoal);
      if (prompt) {
        state.goalStalled = false;
        await pasteAction(prompt, '继续 Goal', false, true);
        renderPage(true);
      }
      break;
    }
    case 'approve':
      await submitApproval(el.dataset.id, el.dataset.decision);
      break;
    case 'toggle-auto-approve': {
      const ready = Boolean(state.dashboard && state.dashboard.service && state.dashboard.service.state === 'ready' && !state.lastError);
      if (!ready) break;
      await setAutoApprove(!state.cfg.autoApproveAll, el);
      break;
    }
    case 'reset-policies':
      await resetPolicies();
      break;
    case 'set-policy':
      await setPolicyField(el);
      break;
    case 'set-gemini-run-cmd': {
      const val = String((el && el.dataset.val) || 'ask');
      if (val !== 'allow' && val !== 'ask' && val !== 'deny') break;
      if (geminiRunCmdPolicy() === val) break;
      const seg = el.closest('.seg');
      if (seg) {
        seg.querySelectorAll('button').forEach((b) => {
          const on = b.dataset.val === val;
          b.classList.toggle('selected', on);
          b.setAttribute('aria-pressed', String(on));
        });
        positionSegThumb(seg);
      }
      const patch = {
        geminiRunCommandPolicy: val,
        autoAllowGeminiRunCommand: val === 'allow',
      };
      if (state.cfg.autoApproveAll) {
        patch.autoApproveAll = false;
        const autoSwitch = document.querySelector('[data-action="toggle-auto-approve"]');
        if (autoSwitch) {
          autoSwitch.classList.remove('on');
          autoSwitch.setAttribute('aria-checked', 'false');
        }
      }
      state.cfg = Object.assign({}, state.cfg, patch);
      syncPageSig();
      await saveConfig(patch);
      break;
    }
    case 'select-project': {
      const id = el.dataset.project || '';
      state.selectedProjectId = id;
      state.cfg = Object.assign({}, state.cfg, { currentProject: id });
      syncPageSig();
      await saveConfig({ currentProject: id });
      state.pageSig = '';
      renderPage(true);
      break;
    }
    case 'set-theme': {
      const theme = el.dataset.theme;
      state.cfg = Object.assign({}, state.cfg, { theme });
      applyTheme();
      const seg = document.getElementById('themeSeg');
      if (seg) {
        seg.querySelectorAll('button').forEach((b) => {
          const on = b.dataset.theme === theme;
          b.classList.toggle('selected', on);
          b.setAttribute('aria-checked', String(on));
          b.setAttribute('aria-pressed', String(on));
        });
        positionSegThumb(seg);
      }
      syncPageSig();
      await saveConfig({ theme });
      syncPageSig();
      break;
    }
    case 'record-hotkey':
      if (state.hotkeyRecording) cancelHotkeyRecording();
      else startHotkeyRecording();
      break;
    case 'pick-project': {
      const anchor = document.getElementById('projectPicker');
      if (!anchor) break;
      const projects = (state.dashboard && state.dashboard.projects) || [];
      const opts = projects.map((p) => ({ value: String(p.id), label: String(p.id) }));
      opts.push({ value: '__add_project__', label: '添加项目…' });
      openPickerMenu(anchor, opts, state.selectedProjectId, (val) => {
        if (val === '__add_project__') addProjectFlow();
        else chooseProject(val);
      }, { showCheck: false });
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
      const ok = await confirmDialog({ title: '删除这个快照？', message: '删除后无法恢复该快照及其索引记录。', confirmLabel: '删除', destructive: true });
      if (!ok) break;
      try {
        await bridge('memory.checkpoint_delete', { id: el.dataset.id });
        toast('快照已删除', 'ok');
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
      const prev = Boolean(memoryInfo().enabled === true);
      const next = !prev;
      const applyLocal = (val) => {
        el.classList.toggle('on', val);
        el.setAttribute('aria-checked', String(val));
        if (state.dashboard) state.dashboard.memoryInfo = Object.assign({}, state.dashboard.memoryInfo || {}, { enabled: val });
        if (state.memory.data) state.memory.data.memoryInfo = Object.assign({}, state.memory.data.memoryInfo || {}, { enabled: val });
        syncPageSig();
      };
      applyLocal(next);
      try {
        await bridge('settings.set', { autoMemoryAnchor: next });
        await refreshAndRender(false);
      } catch (e) {
        applyLocal(prev);
        toast('切换失败：' + friendlyError(e), 'danger', 3200);
      }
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
  document.addEventListener('contextmenu', (e) => e.preventDefault());
  document.addEventListener('dragstart', (e) => {
    const editable = e.target && e.target.closest && e.target.closest('input, textarea, [contenteditable="true"]');
    if (!editable) e.preventDefault();
  });
  document.addEventListener('keydown', (e) => {
    if (state.hotkeyRecording) return;
    const mod = e.ctrlKey || e.metaKey;
    const key = (e.key || '').toLowerCase();
    // 仅屏蔽浏览器默认打印/保存/查看源码与 DevTools，保留缩放与业务快捷键
    if (e.key === 'F3' || e.key === 'F7' || e.key === 'F12') {
      e.preventDefault();
      return;
    }
    if (e.altKey && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) {
      e.preventDefault();
      return;
    }
    if (mod && e.shiftKey && (key === 'i' || key === 'j' || key === 'r')) {
      e.preventDefault();
      return;
    }
    if (mod && (key === 's' || key === 'p' || key === 'u' || key === 'g')) {
      e.preventDefault();
      return;
    }
  });
  const titlebar = document.getElementById('titlebar');
  if (titlebar) {
    const isControl = (target) => Boolean(target && target.closest && target.closest('button, a, input, select, textarea'));
    let press = null;
    titlebar.addEventListener('mousedown', (e) => {
      if (e.button !== 0 || isControl(e.target)) return;
      press = { x: e.clientX, y: e.clientY };
    });
    // 按住后只要有位移即调用非阻塞原生拖动，避免拖动结束后无法立即再次拖动
    window.addEventListener('mousemove', (e) => {
      if (!press) return;
      if (!(e.buttons & 1)) { press = null; return; }
      if (e.clientX === press.x && e.clientY === press.y) return;
      press = null;
      try {
        if (TAURI.core && TAURI.core.invoke) {
          invoke('start_window_drag').catch(() => {});
        } else {
          const win = getAppWindow();
          if (win && typeof win.startDragging === 'function') win.startDragging();
        }
      } catch (_) { /* ignore */ }
    });
    const clearPress = () => { press = null; };
    window.addEventListener('mouseup', clearPress, true);
    window.addEventListener('pointerup', clearPress, true);
    window.addEventListener('pointercancel', clearPress, true);
    window.addEventListener('blur', clearPress);
    titlebar.addEventListener('dblclick', async (e) => {
      if (isControl(e.target)) return;
      const win = getAppWindow();
      if (!win) return;
      try {
        await win.toggleMaximize();
        await syncWindowMaximized();
      } catch (_) { /* ignore */ }
    });
    titlebar.addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-win-action]');
      if (!btn) return;
      const win = getAppWindow();
      if (!win) return;
      try {
        if (btn.dataset.winAction === 'minimize') await win.minimize();
        else if (btn.dataset.winAction === 'maximize') { await win.toggleMaximize(); await syncWindowMaximized(); }
        else if (btn.dataset.winAction === 'close') await win.close();
      } catch (_) { /* ignore */ }
    });
  }
  syncWindowMaximized();
  document.getElementById('nav').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-page]');
    if (btn) go(btn.dataset.page);
  });
  const pageEl = document.getElementById('page');
  pageEl.addEventListener('click', (e) => {
    const tab = e.target.closest('[data-mem-tab]');
    if (tab) {
      const v = tab.dataset.memTab;
      if (state.memory.tab === v) return;
      state.memory.tab = v;
      const seg = tab.closest('.seg');
      if (seg) {
        seg.querySelectorAll('button').forEach((b) => {
          const on = b.dataset.memTab === v;
          b.classList.toggle('selected', on);
          b.setAttribute('aria-selected', String(on));
        });
        positionSegThumb(seg);
      }
      syncPageSig();
      renderMemoryList(true);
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
      renderMemoryList(false);
    } else if (t.id === 'connectorName') {
      clearTimeout(state.connectorTimer);
      t.title = t.value;
      const hint = document.getElementById('connectorSaved');
      if (hint) hint.classList.remove('show');
      state.connectorTimer = setTimeout(() => { saveConnectorName(t.value); }, 550);
    } else if (t.id === 'volumeSlider') {
      const v = Math.max(0, Math.min(100, parseInt(t.value, 10) || 0));
      t.style.setProperty('--val', v + '%');
      const lbl = document.getElementById('volumeLabel');
      if (lbl) lbl.textContent = v + '%';
    }
  });
  pageEl.addEventListener('focusout', (e) => {
    const t = e.target;
    if (t && t.id === 'connectorName') {
      clearTimeout(state.connectorTimer);
      saveConnectorName(t.value);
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
      e.preventDefault();
      moveSegFocus(segBtn, e.key);
      return;
    }
    if (e.target && e.target.id === 'connectorName') {
      if (e.key === 'Enter') {
        e.preventDefault();
        clearTimeout(state.connectorTimer);
        saveConnectorName(e.target.value);
      } else if (e.key === 'Escape') {
        clearTimeout(state.connectorTimer);
        e.target.value = state.cfg.connectorName;
        e.target.title = state.cfg.connectorName;
        e.target.blur();
      }
    } else if (e.target && e.target.id === 'memSearch' && e.key === 'Escape') {
      e.target.value = '';
      state.memory.search = '';
      renderMemoryList(false);
    }
  });
  document.addEventListener('mousedown', (e) => {
    if (!state.hotkeyRecording) return;
    const rec = document.getElementById('hotkeyRecorder');
    if (rec && rec.contains(e.target)) return;
    cancelHotkeyRecording();
  }, true);
  const syncWindowFocus = () => { document.body.classList.toggle('window-inactive', !document.hasFocus()); };
  window.addEventListener('focus', syncWindowFocus);
  window.addEventListener('blur', () => {
    syncWindowFocus();
    if (state.hotkeyRecording) cancelHotkeyRecording();
  });
  syncWindowFocus();

  const toastEl = document.getElementById('toast');
  if (toastEl) toastEl.addEventListener('click', hideToast);
  const backdrop = document.getElementById('backdrop');
  backdrop.addEventListener('mousedown', (e) => {
    if (e.target === backdrop && state.modalMode) hideModal(false);
  });
  document.addEventListener('keydown', (e) => {
    if (state.hotkeyRecording) {
      e.preventDefault();
      e.stopPropagation();
      if (e.key === 'Escape') { cancelHotkeyRecording(); return; }
      if (['Control', 'Shift', 'Alt', 'Meta', 'OS'].includes(e.key)) return;
      const parsed = keyEventToHotkey(e);
      if (!parsed.combo) { updateHotkeyRecorderUi(parsed.error, 'error'); return; }
      applyRecordedHotkey(parsed.combo);
      return;
    }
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
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey) {
      const k = (e.key || '').toLowerCase();
      if (e.key >= '1' && e.key <= '5') {
        e.preventDefault();
        const item = NAV_ITEMS[Number(e.key) - 1];
        if (item) go(item.id);
      } else if (e.key === ',') {
        e.preventDefault();
        go('settings');
      } else if (k === 'f') {
        e.preventDefault();
        if (state.page !== 'memory') go('memory');
        setTimeout(() => { const el = document.getElementById('memSearch'); if (el) { el.focus(); el.select(); } }, 0);
      } else if (k === 'r') {
        e.preventDefault();
        manualRefresh();
      }
    } else if (e.key === 'F5') {
      e.preventDefault();
      manualRefresh();
    }
  });
  let maxSyncTimer = 0;
  window.addEventListener('resize', () => {
    if (state.resizeRaf) cancelAnimationFrame(state.resizeRaf);
    state.resizeRaf = requestAnimationFrame(() => {
      state.resizeRaf = 0;
      initSegs(document);
      positionNavThumb(document.getElementById('nav'), true);
    });
    clearTimeout(maxSyncTimer);
    maxSyncTimer = setTimeout(() => { syncWindowMaximized(); }, 120);
  });
  const navEl = document.getElementById('nav');
  if (navEl && typeof ResizeObserver !== 'undefined') {
    new ResizeObserver(() => { positionNavThumb(navEl, true); }).observe(navEl);
  }
  const focusScrollIfIdle = () => {
    requestAnimationFrame(() => {
      const active = document.activeElement;
      if (active && active.closest && active.closest('input, textarea, select, [contenteditable="true"], button')) return;
      if (!active || active === document.body || active === document.documentElement) {
        const scrollEl = document.getElementById('scroll');
        if (scrollEl) {
          if (!scrollEl.hasAttribute('tabindex')) scrollEl.setAttribute('tabindex', '-1');
          try { scrollEl.focus({ preventScroll: true }); } catch (_) { /* ignore */ }
        }
      }
    });
  };
  window.addEventListener('mousedown', (e) => {
    const t = e.target;
    if (t && t.closest && t.closest('input, textarea, select, [contenteditable="true"]')) return;
    if (!document.hasFocus()) {
      invoke('ensure_window_foreground').catch(() => {});
    }
  }, true);
  window.addEventListener('focus', focusScrollIfIdle);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      if (!state.cfg || (!state.cfg.autoApproveAll && !state.cfg.goalModeEnabled && geminiRunCmdPolicy() === 'ask')) {
        clearTimeout(state.pollTimer);
        state.pollTimer = 0;
      }
      return;
    }
    focusScrollIfIdle();
    if (!state.polling && !state.pollTimer) {
      state.pollTimer = setTimeout(() => { pollTick(); }, 180);
    } else if (!state.polling && state.page === 'overview') {
      clearTimeout(state.pollTimer);
      state.pollTimer = setTimeout(() => { pollTick(); }, 180);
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
      autoCheckUpdates: true, soundVolume: 80, hotkeyEnabled: false, hotkey: 'Alt+Shift+G',
      pasteDirectlyIntoGemini: true, goalModeEnabled: false, goalBackgroundUia: false, autoAllowGeminiRunCommand: false, geminiRunCommandPolicy: 'ask', autoApproveAll: false, contextLimitTokens: 256000,
      bridgeStateDir: '', currentProject: '', windowGeometry: '',
    };
  }
  applyTheme();
  await refreshSystemStatus();
  renderNav();
  renderPage(true);
  bridge('settings.set', { goalModeEnabled: Boolean(state.cfg.goalModeEnabled) }).catch(() => {});
  await pollTick();
  if (state.cfg.autoCheckUpdates) setTimeout(() => { checkUpdate(false); }, 4000);
  setInterval(() => { if (state.cfg.autoCheckUpdates) checkUpdate(false); }, 6 * 3600 * 1000);
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}
