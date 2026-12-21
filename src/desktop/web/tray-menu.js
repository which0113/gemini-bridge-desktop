/* Gemini Bridge Desktop — 自定义托盘菜单窗口逻辑 */
'use strict';

const TAURI = window.__TAURI__ || {};
const invoke = (cmd, args) => {
  if (!TAURI.core || !TAURI.core.invoke) return Promise.reject(new Error('Tauri 桥接不可用'));
  return TAURI.core.invoke(cmd, args || {});
};

function applyTheme(theme) {
  document.documentElement.setAttribute('data-theme', theme || 'auto');
}
async function refreshTheme() {
  try {
    const cfg = await invoke('get_config');
    if (cfg && cfg.theme) applyTheme(cfg.theme);
  } catch (_) { /* ignore */ }
}

refreshTheme();
window.addEventListener('focus', refreshTheme);

function menuItems() {
  return [...document.querySelectorAll('.tray-item')];
}
function moveFocus(step) {
  const items = menuItems();
  if (!items.length) return;
  const idx = items.indexOf(document.activeElement);
  const next = items[(idx + step + items.length) % items.length];
  if (next) next.focus();
}

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    e.preventDefault();
    invoke('tray_menu_action', { action: 'close' }).catch(() => {});
  } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    e.preventDefault();
    moveFocus(e.key === 'ArrowDown' ? 1 : -1);
  } else if (e.key === 'Tab') {
    e.preventDefault();
    moveFocus(e.shiftKey ? -1 : 1);
  }
});

document.addEventListener('click', (e) => {
  const btn = e.target.closest ? e.target.closest('[data-tray]') : null;
  if (!btn) return;
  const action = btn.dataset.tray;
  invoke('tray_menu_action', { action }).catch(() => {});
});

document.addEventListener('contextmenu', (e) => e.preventDefault());
