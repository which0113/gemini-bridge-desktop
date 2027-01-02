// 跨浏览器 MV3 后台代理（Firefox background.scripts 与 Chrome/Edge service_worker 通用）
// 安全边界：严格校验消息来自本扩展在 https://gemini.google.com 顶层帧内的内容脚本，仅白名单转发 v1 控制面操作。

import {
  addWorkspace,
  checkGoalPause,
  clearGoal,
  getActiveGoal,
  startGoal,
  updateGoal,
  applyRepoUpdate,
  cancelNote,
  chatTicket,
  checkRepoUpdate,
  clearDesktopAlert,
  consumeDesktopAlertFocus,
  readAttachmentChunk,
  refreshTunnel,
  removeWorkspace,
  revealPath,
  decideApproval,
  deleteCheckpointVaultItem,
  deleteMemoryVaultItem,
  enqueueNote,
  getDashboard,
  listActivity,
  listApprovals,
  listMemoryVault,
  openMemoryDir,
  pickMemoryDir,
  playNativeAlertSound,
  readCheckpointVaultItem,
  saveMemoryVaultItem,
  saveProjectPolicy,
  setBridgePreferences,
  setSessionMode,
  stopCall,
  syncBrowserCookiesPhase,
  triggerDesktopAlert,
} from "./api.js";

const ext = globalThis.browser ?? globalThis.chrome;
const CHANNEL = "gemini-bridge-v1";
const ALLOWED_ORIGIN = "https://gemini.google.com";

const COOKIE_SYNC_META_KEY = "gemini_bridge_cookie_sync_meta_v1";
const NOTIF_STATE_SESSION_KEY = "gemini_bridge_notif_state_v1";

function revokeAllCookiesPermission() {
  const perms = ext?.permissions;
  if (!perms || typeof perms.remove !== "function") return Promise.resolve(false);
  const query = { permissions: ["cookies"], origins: ["<all_urls>"] };
  if (globalThis.browser?.permissions?.remove) {
    return perms.remove(query).catch(() => false);
  }
  return new Promise((resolve) => {
    try {
      perms.remove(query, (removed) => resolve(Boolean(removed) && !globalThis.chrome?.runtime?.lastError));
    } catch {
      resolve(false);
    }
  });
}

function saveCookieSyncMeta(meta) {
  const area = ext?.storage?.local;
  if (!area) return Promise.resolve();
  const payload = { [COOKIE_SYNC_META_KEY]: meta };
  if (globalThis.browser?.storage?.local?.set) {
    return area.set(payload).catch(() => {});
  }
  return new Promise((resolve) => {
    try {
      area.set(payload, () => resolve());
    } catch {
      resolve();
    }
  });
}

function openCookieSyncWindow() {
  const url = ext?.runtime?.getURL ? ext.runtime.getURL("cookie_sync.html") : "cookie_sync.html";
  if (ext?.windows?.create) {
    if (globalThis.browser?.windows?.create) {
      return ext.windows.create({ url, type: "popup", width: 440, height: 320 }).then(() => true).catch(() => false);
    }
    return new Promise((resolve) => {
      try {
        ext.windows.create({ url, type: "popup", width: 440, height: 320 }, () => {
          resolve(!globalThis.chrome?.runtime?.lastError);
        });
      } catch {
        resolve(false);
      }
    });
  }
  if (ext?.tabs?.create) {
    try {
      ext.tabs.create({ url });
      return Promise.resolve(true);
    } catch {}
  }
  return Promise.resolve(false);
}

// Chrome / Edge：点击工具栏扩展图标时直接打开侧栏面板
try {
  ext?.sidePanel?.setPanelBehavior?.({ openPanelOnActionClick: true })?.catch?.(() => {});
} catch {}

// 系统桌面审批弹窗映射：点击通知或原生置顶小窗的「切回 Gemini」后直接切回对应标签页并聚焦窗口
// 同步持久化到 storage.session，避免 MV3 Service Worker 休眠后丢失映射
const APPROVAL_NOTIF_PREFIX = "gb-approval:";
const approvalNotifTargets = new Map(); // notifId -> { tabId, windowId, createdAt }
const approvalNotifDedup = new Map(); // dedupKey -> timestamp
let notifStateHydrated = false;
let desktopFocusWatcher = null; // { timer, token, tabId, windowId, expiresAt, polling }

function sessionStorageArea() {
  return ext?.storage?.session || null;
}

async function hydrateNotifState() {
  if (notifStateHydrated) return;
  notifStateHydrated = true;
  const area = sessionStorageArea();
  if (!area) return;
  try {
    const raw = await new Promise((resolve) => {
      try {
        if (globalThis.browser?.storage?.session?.get) {
          area.get(NOTIF_STATE_SESSION_KEY).then(resolve, () => resolve({}));
        } else {
          area.get([NOTIF_STATE_SESSION_KEY], (r) => resolve(r || {}));
        }
      } catch {
        resolve({});
      }
    });
    const saved = raw?.[NOTIF_STATE_SESSION_KEY];
    if (saved && typeof saved === "object") {
      if (saved.targets && typeof saved.targets === "object") {
        for (const [k, v] of Object.entries(saved.targets)) {
          if (!approvalNotifTargets.has(k) && v && typeof v === "object") {
            approvalNotifTargets.set(k, v);
          }
        }
      }
      if (saved.dedup && typeof saved.dedup === "object") {
        for (const [k, ts] of Object.entries(saved.dedup)) {
          if (!approvalNotifDedup.has(k) && typeof ts === "number") {
            approvalNotifDedup.set(k, ts);
          }
        }
      }
    }
  } catch {}
}

function persistNotifState() {
  const area = sessionStorageArea();
  if (!area) return;
  const payload = {
    [NOTIF_STATE_SESSION_KEY]: {
      targets: Object.fromEntries(approvalNotifTargets.entries()),
      dedup: Object.fromEntries(approvalNotifDedup.entries()),
    },
  };
  try {
    if (globalThis.browser?.storage?.session?.set) {
      area.set(payload).catch(() => {});
    } else {
      area.set(payload, () => {});
    }
  } catch {}
}

function stopDesktopFocusWatcher() {
  if (!desktopFocusWatcher) return;
  clearInterval(desktopFocusWatcher.timer);
  desktopFocusWatcher = null;
}

function focusTabAndWindow(tabId, windowId) {
  if (typeof windowId === "number" && ext?.windows?.update) {
    try {
      Promise.resolve(ext.windows.update(windowId, { focused: true })).catch?.(() => {});
    } catch {}
  }
  if (typeof tabId === "number" && ext?.tabs?.update) {
    try {
      Promise.resolve(ext.tabs.update(tabId, { active: true })).catch?.(() => {});
    } catch {}
  }
}

function startDesktopFocusWatcher(token, tabId, windowId, durationSec = 12) {
  stopDesktopFocusWatcher();
  if (!token || (typeof tabId !== "number" && typeof windowId !== "number")) return;
  const expiresAt = Date.now() + Math.max(6, Math.min(35, Number(durationSec) + 4)) * 1000;
  const watcher = { timer: null, token, tabId, windowId, expiresAt, polling: false };
  watcher.timer = setInterval(async () => {
    if (desktopFocusWatcher !== watcher) {
      clearInterval(watcher.timer);
      return;
    }
    if (Date.now() > watcher.expiresAt) {
      stopDesktopFocusWatcher();
      return;
    }
    if (watcher.polling) return;
    watcher.polling = true;
    try {
      const res = await consumeDesktopAlertFocus(watcher.token);
      if (res?.focus) {
        stopDesktopFocusWatcher();
        focusTabAndWindow(watcher.tabId, watcher.windowId);
      }
    } catch {
      stopDesktopFocusWatcher();
    } finally {
      watcher.polling = false;
    }
  }, 450);
  desktopFocusWatcher = watcher;
}

function pruneNotificationMaps(now = Date.now()) {
  for (const [k, ts] of approvalNotifDedup.entries()) {
    if (now - ts > 15000) approvalNotifDedup.delete(k);
  }
  while (approvalNotifTargets.size > 32) {
    const oldest = approvalNotifTargets.keys().next().value;
    if (!oldest) break;
    approvalNotifTargets.delete(oldest);
  }
}

function createSystemNotification(notifId, options) {
  const api = ext?.notifications;
  if (!api || typeof api.create !== "function") return Promise.resolve(false);
  const tryCreate = (opts) => {
    if (globalThis.browser?.notifications?.create) {
      return Promise.resolve(api.create(notifId, opts)).then(() => true);
    }
    return new Promise((resolve, reject) => {
      try {
        api.create(notifId, opts, () => {
          const lastErr = globalThis.chrome?.runtime?.lastError;
          if (lastErr) reject(new Error(lastErr.message || "notifications.create failed"));
          else resolve(true);
        });
      } catch (err) {
        reject(err);
      }
    });
  };
  return tryCreate(options).catch(() =>
    // Firefox 等浏览器不支持 silent / priority 字段，自动降级为基础字段重试
    tryCreate({
      type: "basic",
      iconUrl: options.iconUrl,
      title: options.title,
      message: options.message,
    }).catch(() => false)
  );
}

function clearSystemNotification(notifId) {
  const api = ext?.notifications;
  if (!api || typeof api.clear !== "function" || !notifId) return Promise.resolve(false);
  if (globalThis.browser?.notifications?.clear) {
    return Promise.resolve(api.clear(notifId)).then(() => true).catch(() => false);
  }
  return new Promise((resolve) => {
    try {
      api.clear(notifId, () => resolve(!globalThis.chrome?.runtime?.lastError));
    } catch {
      resolve(false);
    }
  });
}

try {
  ext?.notifications?.onClicked?.addListener?.(async (notifId) => {
    await hydrateNotifState();
    const target = approvalNotifTargets.get(notifId);
    approvalNotifTargets.delete(notifId);
    persistNotifState();
    clearSystemNotification(notifId);
    if (!target) return;
    focusTabAndWindow(target.tabId, target.windowId);
  });
  ext?.notifications?.onClosed?.addListener?.(async (notifId) => {
    await hydrateNotifState();
    if (approvalNotifTargets.delete(notifId)) persistNotifState();
  });
} catch {}

function isAllowedSender(sender) {
  if (!sender || sender.id !== ext?.runtime?.id) return false;
  if (sender.frameId !== 0) return false;
  if (typeof sender.url !== "string") return false;
  try {
    return new URL(sender.url).origin === ALLOWED_ORIGIN;
  } catch {
    return false;
  }
}

// 多标签页并发轮询合并：1.2s 内复用同一份 dashboard 快照并合并在途请求，任何写操作立即失效缓存
const DASHBOARD_CACHE_TTL_MS = 1200;
let dashCacheData = null;
let dashCacheAt = 0;
let dashInFlight = null;

function invalidateDashboardCache() {
  dashCacheData = null;
  dashCacheAt = 0;
  dashInFlight = null;
}

async function getDashboardCoalesced() {
  const now = Date.now();
  if (dashCacheData && now >= dashCacheAt && now - dashCacheAt < DASHBOARD_CACHE_TTL_MS) {
    return dashCacheData;
  }
  if (dashInFlight) return dashInFlight;
  const pending = getDashboard()
    .then((data) => {
      if (dashInFlight !== pending) return data;
      dashCacheData = data;
      dashCacheAt = Date.now();
      return data;
    })
    .finally(() => {
      if (dashInFlight === pending) dashInFlight = null;
    });
  dashInFlight = pending;
  return pending;
}

async function handleOperation(message, sender) {
  const op = message?.op;
  switch (op) {
    case "dashboard.get":
      return getDashboardCoalesced();
    case "path.reveal":
      return revealPath(message.path, message.projectId);
    case "path.read_attachment":
      return readAttachmentChunk(message.path, message.projectId, message.offset ?? 0, message.length ?? 393216);
    case "repo.check_update":
      return checkRepoUpdate(Boolean(message.force));
    case "repo.apply_update":
      invalidateDashboardCache();
      return applyRepoUpdate(message.downloadUrl, message.targetVersion ?? "");
    case "tunnel.refresh":
      invalidateDashboardCache();
      return refreshTunnel();
    case "settings.set": {
      invalidateDashboardCache();
      const prefs = {};
      if (typeof message.disableSessionTickets === "boolean") prefs.disableSessionTickets = message.disableSessionTickets;
      if (typeof message.autoMemoryAnchor === "boolean") prefs.autoMemoryAnchor = message.autoMemoryAnchor;
      if (typeof message.customMemoryDir === "string") prefs.customMemoryDir = message.customMemoryDir;
      try {
        return await setBridgePreferences(prefs);
      } finally {
        invalidateDashboardCache();
      }
    }
    case "memory.open_dir":
      return openMemoryDir(message.kind === "checkpoints" ? "checkpoints" : "memory");
    case "memory.pick_dir":
      return pickMemoryDir(typeof message.initialPath === "string" ? message.initialPath : "");
    case "memory.list":
      return listMemoryVault({
        query: typeof message.query === "string" ? message.query : "",
        project: typeof message.project === "string" ? message.project : "",
        kind: typeof message.kind === "string" ? message.kind : "",
        limit: Number.isInteger(message.limit) ? message.limit : 200,
      });
    case "memory.save":
      invalidateDashboardCache();
      return saveMemoryVaultItem({
        id: typeof message.id === "string" ? message.id : "",
        title: typeof message.title === "string" ? message.title : "",
        content: typeof message.content === "string" ? message.content : "",
        kind: typeof message.kind === "string" ? message.kind : "pin",
        project: typeof message.project === "string" ? message.project : "global",
        tags: Array.isArray(message.tags) || typeof message.tags === "string" ? message.tags : "",
        refs: Array.isArray(message.refs) ? message.refs : [],
      });
    case "memory.delete":
      invalidateDashboardCache();
      return deleteMemoryVaultItem(message.id);
    case "memory.checkpoint_read":
      return readCheckpointVaultItem(message.id, Number.isInteger(message.maxChars) ? message.maxChars : 8000);
    case "memory.checkpoint_delete":
      invalidateDashboardCache();
      return deleteCheckpointVaultItem(message.id);
    case "repo.reload_extension":
      setTimeout(() => {
        try {
          ext?.runtime?.reload?.();
        } catch {}
      }, 280);
      return { reloading: true };
    case "projects.add":
      invalidateDashboardCache();
      return addWorkspace(message.path, message.name, message.makeDefault);
    case "projects.remove":
      invalidateDashboardCache();
      return removeWorkspace(message.projectId);
    case "policy.save":
      invalidateDashboardCache();
      return saveProjectPolicy(message.projectId, message.policy, message.revision);
    case "approvals.list":
      return listApprovals();
    case "approvals.decide":
      invalidateDashboardCache();
      return decideApproval(message.id, message.decision);
    case "activity.list":
      return listActivity(message.cursor ?? null, message.context);
    case "calls.stop":
      invalidateDashboardCache();
      return stopCall(message.id);
    case "notes.enqueue":
      invalidateDashboardCache();
      return enqueueNote(message.text, message.mode ?? "note", message.cid ?? "*", {
        sessionPath: message.sessionPath,
        scope: message.scope,
        from: message.from,
      });
    case "notes.cancel":
      invalidateDashboardCache();
      return cancelNote(message.id);
    case "session.ticket":
      if (!message.lookupOnly) invalidateDashboardCache();
      return chatTicket(message.cid, message.path, message.draftToken, message.lookupOnly);
    case "session.mode":
      invalidateDashboardCache();
      return setSessionMode(message.cid, message.path, message.mode);
    case "notify.approval": {
      await hydrateNotifState();
      const now = Date.now();
      pruneNotificationMaps(now);
      const force = Boolean(message.force);
      const dedupKey = typeof message.dedupKey === "string" ? message.dedupKey.slice(0, 120) : "";
      if (!force && dedupKey) {
        const prevAt = approvalNotifDedup.get(dedupKey) ?? 0;
        if (now >= prevAt && now - prevAt < 15000) {
          return { shown: false, deduped: true };
        }
      }
      const title = String(message.title || "Gemini Bridge 等待授权").trim().slice(0, 80);
      const body = String(message.message || "有待确认的操作，点击此弹窗切回 Gemini 页面").trim().slice(0, 200);
      const level = message.level === "high" ? "high" : "normal";
      const playSound = message.silent === undefined ? Boolean(message.sound) : !Boolean(message.silent);
      const volume = Math.max(0, Math.min(100, Math.round(Number(message.volume ?? 80))));
      const tabId = typeof sender?.tab?.id === "number" ? sender.tab.id : null;
      const windowId = typeof sender?.tab?.windowId === "number" ? sender.tab.windowId : null;

      // 1. 优先拉起 Windows 原生置顶桌面小弹窗（浏览器外可见、不抢焦点、不受系统勿扰/Chrome 通知开关屏蔽）
      try {
        const nativeRes = await triggerDesktopAlert({
          title,
          message: body,
          level,
          sound: playSound,
          volume,
          duration: 12,
        });
        if (nativeRes?.shown) {
          if (dedupKey) approvalNotifDedup.set(dedupKey, now);
          persistNotifState();
          if (nativeRes.token) startDesktopFocusWatcher(nativeRes.token, tabId, windowId, 12);
          return { shown: true, mode: "native_desktop", id: nativeRes.token || null };
        }
      } catch {}

      // 2. 降级回退至浏览器系统通知（非 Windows 或 Native Host 不可用时）
      const safeKey = dedupKey ? dedupKey.replace(/[^a-zA-Z0-9:_-]/g, "_").slice(0, 72) : String(now);
      const notifId = `${APPROVAL_NOTIF_PREFIX}${force ? `test:${now}` : safeKey}`;
      const iconUrl = ext?.runtime?.getURL ? ext.runtime.getURL("icons/icon-128.png") : "icons/icon-128.png";
      const shown = await createSystemNotification(notifId, {
        type: "basic",
        iconUrl,
        title,
        message: body,
        priority: 2,
        silent: !playSound,
      });
      if (shown) {
        if (dedupKey) approvalNotifDedup.set(dedupKey, now);
        approvalNotifTargets.set(notifId, { tabId, windowId, createdAt: now });
        pruneNotificationMaps(now);
        persistNotifState();
      }
      return { shown, mode: "browser_notification", id: shown ? notifId : null };
    }
    case "notify.sound": {
      const level = message.level === "high" ? "high" : "normal";
      const volume = Math.max(0, Math.min(100, Math.round(Number(message.volume ?? 80))));
      try {
        const res = await playNativeAlertSound(level, volume);
        return { played: Boolean(res?.played) };
      } catch {
        return { played: false };
      }
    }
    case "browser.cookies_sync": {
      // 每次同步均打开显式确认窗口并在读取后自动撤销 <all_urls> 权限，禁止后台静默采集
      const opened = await openCookieSyncWindow();
      return { synced: false, openedWindow: opened };
    }
    case "browser.cookies_clear": {
      const res = await syncBrowserCookiesPhase({ phase: "clear" });
      await revokeAllCookiesPermission();
      const meta = { hasSynced: false, count: 0, syncedAt: 0 };
      await saveCookieSyncMeta(meta);
      return { cleared: Boolean(res?.cleared), ...meta };
    }
    case "goal.get":
      return getActiveGoal();
    case "goal.start":
      return startGoal(message.objective, message.criteria ?? "", message.maxTurns ?? 15);
    case "goal.update":
      return updateGoal({
        completedStep: message.completedStep,
        nextHint: message.nextHint,
        status: message.status,
        bumpTurn: Boolean(message.bumpTurn),
      });
    case "goal.clear":
      return clearGoal();
    case "goal.check_pause":
      return checkGoalPause(typeof message.text === "string" ? message.text : "");
    case "browser.cookies_status": {
      return syncBrowserCookiesPhase({ phase: "status" });
    }
    case "notify.clear": {
      await hydrateNotifState();
      stopDesktopFocusWatcher();
      clearDesktopAlert().catch(() => {});
      const specificId = typeof message.id === "string" ? message.id : "";
      if (specificId && specificId.startsWith(APPROVAL_NOTIF_PREFIX)) {
        approvalNotifTargets.delete(specificId);
        persistNotifState();
        await clearSystemNotification(specificId);
        return { cleared: 1 };
      }
      const tabId = typeof sender?.tab?.id === "number" ? sender.tab.id : null;
      let cleared = 0;
      for (const [id, info] of [...approvalNotifTargets.entries()]) {
        if (tabId === null || info.tabId === tabId) {
          approvalNotifTargets.delete(id);
          await clearSystemNotification(id);
          cleared += 1;
        }
      }
      if (cleared > 0) persistNotifState();
      return { cleared };
    }
    case "sidebar.open":
      if (ext?.sidebarAction?.open) {
        await ext.sidebarAction.open();
        return { opened: true };
      }
      if (ext?.sidePanel?.open && sender?.tab?.windowId !== undefined) {
        await ext.sidePanel.open({ windowId: sender.tab.windowId });
        return { opened: true };
      }
      return { opened: false };
    default:
      throw Object.assign(new Error(`未知操作：${String(op)}`), { code: "unsupported" });
  }
}

ext?.runtime?.onMessage?.addListener((message, sender, sendResponse) => {
  if (!message || message.channel !== CHANNEL) return false;
  if (!isAllowedSender(sender)) {
    sendResponse({
      ok: false,
      error: { code: "forbidden_origin", message: "仅允许在 Gemini 网页上下文调用 Gemini Bridge。" },
    });
    return false;
  }

  handleOperation(message, sender)
    .then((data) => sendResponse({ ok: true, data }))
    .catch((err) =>
      sendResponse({
        ok: false,
        error: {
          code: err?.code ?? "unknown",
          message: err?.message ?? String(err),
        },
      })
    );
  return true;
});
