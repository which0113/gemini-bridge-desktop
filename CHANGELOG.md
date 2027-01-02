# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.7.0] - 2027-01-02

### Security
- **Eliminated PowerShell injection vectors**: Passed dynamic Windows Search SQL (`search_engine.py`) and OCR paths (`image_engine.py`) via environment variables (`$env:GB_*`), restricted extensions and Codex model/resume IDs with strict allowlists, and rejected Unicode smart quotes/newlines in `_ps_quote` (`codex_engine.py`).
- **Hardened self-updater**: Repointed backend and extension updater from third-party `SDAS123F/Gemini-Bridge` to `which0113/gemini-bridge-desktop`, removed unhashed `/archive/`/`/zipball/` prefixes, mandated verified SHA-256 digests from release metadata, and validated `https:` release URLs.
- **Hardened command, filesystem & browser guardrails**: Normalized full Windows `PATHEXT` extensions and switched Git checks to a read-only allowlist in `command_policy.py`; blocked UNC paths and control chars in `search_engine.py`; expanded protected credential/browser/Startup/Bridge-source subtrees in `machine` & `machine_ops` plugins; prevented symlink following during copies; capped Office XML decompression at 32 MiB (`doc_engine.py`); blocked loopback/link-local/RFC1918/metadata SSRF and enforced per-connection `_owner_cid` isolation in `agent_browser.py`; tightened permission scopes for `goal_*`, `window_screenshot`, and status/stop tools; removed inherited API keys from `windows_jobs.py` and allowlisted `git_tools.py` env.
- **Hardened Chromium extension & Cookie sync**: Revoked optional `cookies` + `<all_urls>` permissions immediately after one-shot sync or clear and always require explicit confirmation (`cookie_sync.js` / `background.js`); expanded excluded Google domains and fixed Windows NTFS ACL ordering (`native_host.py`); moved trusted reveal/attach file paths to an isolated-world `WeakMap`, replaced `document` overlay-replace events with an isolated-world registry, moved pending memory injection out of `sessionStorage` to `storage.session`, and removed `isBridgeTransferCommandCard` auto-approval bypass (`bridge_overlay.js`).
- **Hardened Tauri desktop & CI/CD**: Bounded Win32 clipboard reading by `GlobalSize()` with retry (`lib.rs`); enforced `GetForegroundWindow() == hwnd` verification before `SendInput` even on non-`auto_send` pastes; split least-privilege capabilities into `default.json` and `tray.json`; added `object-src 'none'` to CSP and removed duplicate HTML `<meta>` CSP tags; restricted `open_external` to `https://` and absolute local directories; added `.github/workflows/ci.yml` and split `.github/workflows/release.yml` into least-privilege build/publish jobs with version-parity gates and `SHA256SUMS.txt`.

### Changed
- **Unified Win32/UIA automation & persistent UIA worker (`gemini_uia.py`)**: Extracted shared Win32/UIA logic used by `gb_watcher.py` and `scripts/gb.py`, backed by a persistent hidden PowerShell UIA worker (eliminating ~1,440 PowerShell spawns/hour) with 32 KB-free stdin JSON payloads, per-node exception handling, `始终允许` / `Always allow` preference, and excluded feedback buttons; removed ~350 lines of dead Rust UIA/helper commands from `lib.rs`.
- **Synchronized extension trees & repository hygiene**: Synced `src/backend/extension-chromium/` with `src/backend/source/extension/` (adding `goal_auto_continue.js` and aligning manifest versions); added `.gitattributes`, unit test suite (`tests/test_audit_fixes.py`), dynamic MSVC/SDK discovery in `scripts/build-installer.bat`, and parameterized origin in `scripts/verify.bat`; scrubbed personal machine paths from docs and synced `package-lock.json`.

### Fixed
- **Fixed x64 Win32 `_INPUT` struct size (`40B`) & 64-bit ctypes bindings**: Added `_MOUSEINPUT` union member in `gemini_uia.py` so `SendInput` foreground fallback no longer fails with `ERROR_INVALID_PARAMETER (87)`, and explicitly bound all 64-bit Win32 APIs (`GlobalLock`, `GlobalSize`, `OpenProcess`, etc.).
- **Fixed `gb_watcher.py` active call detection & `session_watcher.py` lifecycle**: Fixed wrong SQLite table name (`active_calls` → `active_tool_calls`), added explicit SDDL DACL (`AU` `SYNCHRONIZE`) on cross-session stop event plus `--parent-pid` liveness check, serialized lifecycle lock, handle cleanup, and `CREATE_SUSPENDED` Job assignment.
- **Fixed backend runtime bugs**: Fixed `sqlite3.IntegrityError` in multi-command `machine_exec_batch`/`machine_pipeline` (`INSERT OR IGNORE` + composite job stoppers); fixed `Projects.sync_gemini_folders` missing `"instructions"` and ephemeral folder persistence conflict; fixed `codex_run` `Projects.select()` tuple unpacking; removed hardcoded memory env vars in `install_host.py`; fixed `_McpTraceMiddleware` 1–4 MiB POST hang; switched read-only SQLite paths to `readonly_tx()` and ensured clean shutdown/cancellation; wired `ctx.state` through `memory_engine` and `checkpoint_engine`.
- **Fixed desktop Rust & WebView2 frontend bugs**: Distinguished transport vs. protocol errors in `call_bridge()` (no longer kills/restarts 3× on logical errors); fixed atomic `persist_config` race, `window_geometry` clobbering, and multi-monitor negative coordinate formatting/restoration; fixed `saveConnectorName` queue & watcher sync (`preferences.json`); replaced swallowed `toast()` calls with dismissible page-level `.inline-error` banners and config rollback; removed `.main` `corner-shape: squircle` regression and `.scroll` paint containment; kept tray background polling alive for notifications/sounds; added `syncWatcherPrefs` retry; fixed `autoApprovedCount` double-counting, policy save optimistic races, IME `Enter` handling, 4px titlebar drag threshold, picker scroll dismiss, modal focus trap, and ARIA roles.
- **Fixed extension Goal auto-continue & SW state**: Gated `goal_auto_continue.js` rest-dialog dismissal on `goalModeEnabled`, added route arming (no historical chat false triggers), Neon model verification, Send-button polling, and coordination with `gb_watcher.py`; persisted notification targets in `chrome.storage.session` (`background.js`); preserved per-project `tasks` on cross-project policy sync (`panel.js`).

## [0.6.8] - 2026-12-28

### Fixed
- **Fix Neon model selection in Gemini Desktop UIA tree**: Added `ControlType::RadioButton` to the mode-picker menu item search across `gb_watcher.py`, `scripts/gb.py`, and desktop `lib.rs` (Gemini Desktop renders `Helium` / `Neon` / `Carbon` options as `RadioButton` elements).
- **Reliable Send button click after switching models**: Increased post-selection settle wait from `220ms` to `350ms` and replaced the single Send-button lookup with a `10 × 150ms` polling loop (`1.5s` max) across `gb_watcher.py`, `scripts/gb.py`, and desktop `lib.rs`.

## [0.6.7] - 2026-12-28

### Fixed
- **Reliable foreground window restore (`prev_hwnd`)**: Added explicit 64-bit Win32 `argtypes`/`restype`, `AttachThreadInput` + `BringWindowToTop` + `SetForegroundWindow`, and a `120ms` delayed re-check in `try_uia_send` and `foreground_send` across `gb_watcher.py`, `scripts/gb.py`, and desktop `lib.rs`.

## [0.6.6] - 2026-12-28

### Fixed
- **Memory page segmented-control alignment**: Matched `.mem-seg` width to `.page-head .page-actions` inside `initSegs()` (`app.js`) with equal-width buttons (`styles.css`) so both left and right edges align across DPI and font scales.
- **Restore previous foreground window after UIA send**: Saved and restored `prev_hwnd` in `try_uia_send` across `gb_watcher.py`, `scripts/gb.py`, and desktop `lib.rs` whenever Gemini unexpectedly grabs focus during UIA actions (while keeping idle-gated `foreground_send` fallback enabled).

## [0.6.5] - 2026-12-28

### Added
- **Auto-verify Neon model before UIA send**: Added model picker check (`input-area-switch` / `打开模式选择器`) across `gb_watcher.py`, `scripts/gb.py`, and desktop `lib.rs` (`try_uia_send_to_gemini`) so every UIA-sent message automatically switches Gemini back to **Neon** (`更深入的分析`) if it drifted to Helium.

## [0.6.4] - 2026-12-26

### Added
- **Service-owned Session-1 watcher (`gb_watcher.py` + `session_watcher.py`)**: `GeminiBridgeMCPService` now spawns and supervises a headless `gb_watcher.py` worker inside the active interactive desktop session via Win32 WTS APIs (`WTSGetActiveConsoleSessionId` → `WTSQueryUserToken` → `CreateProcessAsUserW`) bound to a Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), so its lifecycle strictly tracks the service and keeps running even when the desktop UI is closed. Handles Goal stall auto-continue, safe rest-reminder ("休息一下") dismissal, and `Gemini 运行命令` auto-allow/deny.
- **Standalone desktop dispatcher (`scripts/gb.py` + `scripts/gb.cmd`)**: One-way `gb.py send` CLI targeting Gemini Desktop with UIA-first background send and 64-bit-safe clipboard foreground fallback.

### Changed
- **UI decoupled from background automation**: `native_host.py` `settings.set` now accepts `goalBackgroundUia`, `geminiRunCommandPolicy`, and `connectorName` into shared `preferences.json`; desktop `app.js` syncs those preferences via `syncWatcherPrefs()` and no longer spawns `powershell.exe` or auto-sends Goal prompts from the UI process.

## [0.6.3] - 2026-12-23

### Fixed
- Fixed Goal Mode auto-continue stalls across both send paths:
  - **Method C (`try_uia_send_to_gemini` in `src/desktop/src-tauri/src/lib.rs`)**: Prioritized matching the Gemini prompt editor (`ql-editor` / `rich-textarea` or `为 Gemini 输入提示` / `接着提问` / `Ask Gemini` / `Enter a prompt`) and excluded non-chat boxes (`在页面中查找`, `Find in page`, search/address inputs) so UIA no longer writes into Chromium's Ctrl+F bar; preferred visible send buttons and extended post-`SetValue` settle wait to `180ms`.
  - **Method A (`paste_impl` in `src/desktop/src-tauri/src/lib.rs`)**: Added `AttachThreadInput` + `BringWindowToTop` before `SetForegroundWindow` and verified `GetForegroundWindow() == hwnd` prior to `SendInput` during `auto_send`, restoring the clipboard and returning an error instead of falsely reporting success (and burning the 5-retry budget) when foreground activation is blocked.

## [0.6.2] - 2026-12-23

### Fixed
- Fixed sidebar `.nav-thumb` initial width drift on first launch or cross-breakpoint resize by updating `positionNavThumb(..., true)` on `window.resize` and attaching a `ResizeObserver` to `#nav`.

## [0.6.1] - 2026-12-23

### Changed
- Wrapped `corner-shape: squircle` in `@supports (corner-shape: squircle)` across desktop `styles.css` (including `.textarea-wrap`) while keeping concentric iOS border radii (`10/12/14/20/28px`).
- Polished desktop UI spacing and controls (`src/desktop/web/`, `docs/ui-spec.md`, `src/desktop/README.md`): disabled default WebView2 right-click context menu globally; capped `.picker-menu` dropdown items with single-line ellipsis and `title` tooltips; aligned `#sideStatus`, list-card padding (`.policy-card`, `.card.tight`, `.card.flush`, `.update-card`), `.update-row`, and `.hotkey-recorder` (`min-width: 152px`); wrapped Memory modal `<textarea>` fields in `.textarea-wrap` so scrollbars never clip rounded borders or focus rings; renamed setting label to `自动打开 Gemini`.

### Fixed
- Fixed double-highlight in custom dropdown menus (`openPickerMenu` / `.picker-option`) by unifying `.active` state across `pointerenter` and keyboard navigation.

## [0.6.0] - 2026-12-23

### Added
- **Desktop Goal Mode auto-continue (Methods A + C)**: Detects when an active Goal stalls (> 2 min idle with no running tool call), prepends `@<connectorName> `, and auto-sends to the Gemini desktop client. Default Method A waits for ≥ 5s user idle (`GetLastInputInfo`), backs up/restores clipboard text, and restores the previous foreground window. Optional **无障碍模式** (`goalBackgroundUia`, default `false`, right below `Goal 模式` in Settings) attempts background UI Automation (`ValuePattern` + `InvokePattern`) and rest-dialog auto-dismiss first, gracefully falling back to Method A.
- **Extension rest-reminder auto-dismiss**: `goal_auto_continue.js` now detects safe rest/break reminder dialogs in Gemini web (strictly excluding permission/security/risk dialogs) and clicks the confirmation button automatically, and also prepends `@<connectorName> ` to continuation prompts.
- **Total tool-call counter**: Added `totalToolCalls` (excluding internal UI actions) to `control_store.py` `dashboard()` and updated the Home tile to "累计工具调用".
- **Gemini 运行命令 policy**: Added `Gemini 运行命令` row (`允许` / `询问` / `禁止`, default `询问`) in Permissions matching other policy rows and linked to **完全自动审批** and **恢复默认询问策略**; `允许` auto-clicks enabled `允许`/`Allow`, `禁止` auto-clicks `拒绝`/`Deny` on Gemini Desktop's own `运行命令` confirmation prompt via Windows UI Automation.
- Added `prefers-reduced-transparency: reduce` fallbacks for `.topbar` and `.save-bar` in the Chromium extension.

### Changed
- Wrapped `corner-shape: squircle` in `@supports (corner-shape: squircle)` across desktop `styles.css` (including `.textarea-wrap`) and extension stylesheets while keeping concentric iOS border radii (`10/12/14/20/28px`).
- Converted all 4 main tabs (`overview`, `approvals`, `memory`, `permissions`) to targeted in-place updates; `#activityCard` now updates row text in place without rebuilding the card shell, and `activity.list` is deferred until the window becomes visible (`180ms` after return).
- Removed artificial Goal `maxTurns` auto-pause cap from `goal_engine.py` and strengthened `PERSISTENT EXECUTION RULE` in `service.py`.
- Removed `.sidebar` cross-breakpoint width/padding transitions and `.scroll` `transform: translateZ(0)`; switched `resize` thumb updates to batched `initSegs(document)`.
- Applied Apple HIG audit & spacing polish to desktop UI (`src/desktop/web/`): removed sidebar collapse button, disabled desktop Toasts and default WebView2 right-click context menu globally; capped `.picker-menu` dropdown at 5 visible items (`max-height: 185px`) with single-line ellipsis and `title` tooltips; unified `.sidebar` / `.scroll` top padding (`18px`) and `.page-head` vertical centering (`37px` centerline across first tab, page title, and header actions across all breakpoints); aligned bottom-left `#sideStatus` dot center (`28.5px`) with nav icon center and text left edge (`37px`) with nav icon right edge; unified horizontal (`20px`) and list-card vertical (`2px`) padding across `.policy-card`, `.card.tight`, `.card.flush`, and `.update-card` with vertically centered `.update-row`; adjusted `.hotkey-recorder` `min-width: 152px` to align with `212px` `.connector-input`; unified button-group gaps (`10px`), toolbar (`12px`), block margins (`16px`), and dialog form spacing; wrapped Memory modal `<textarea>` fields in `.textarea-wrap` so scrollbars never clip rounded borders or focus rings (eliminating empty `#mRefs` scrollbar); reordered Memory page header (`新建记忆` left, `记忆文件夹` right) with equal-height `34px` toolbar controls; renamed setting label to `自动打开 Gemini`.
- Applied Apple HIG audit fixes to the Chromium extension (`src/backend/extension-chromium/`): fixed all WCAG `< 4.5:1` contrast failures in `style.css`, `cookie_sync.html`, and `bridge_overlay.js`; unified `bridge_overlay.js` palette with Side Panel iOS tokens; converted base/helper font sizes to `rem` and removed `10px`/`10.5px` micro-text; raised `.gb-prefix-del` hit target to `24×24px` and `.desktop-chip-btn`/`.desktop-seg-btn` to `min-height: 28px`; added `@media (prefers-contrast: more)` across all extension stylesheets and `prefers-reduced-motion` + `aria-live="polite"` in `cookie_sync.html`; localized `tunnel`/`serve` to `公网隧道`/`仅本机`; wrapped `corner-shape: squircle` in `@supports`.
- Enabled SQLite `WAL` mode (`PRAGMA journal_mode=WAL`, `synchronous=NORMAL`, `busy_timeout=5000`) in `control_store.py` to eliminate read/write lock contention during active tool runs.

### Fixed
- Fixed double-highlight in custom dropdown menus (`openPickerMenu` / `.picker-option`): removed independent `:hover` background and unified single `.active` state across `pointerenter` and keyboard navigation.
- Fixed Goal auto-continue stall lockup (`checkGoalStall` in `app.js`): unlocks `goalNudgedKey` immediately on error with 15s backoff, and retries stalled goals after a 3-minute cooldown (up to 5 retries).
- Hardened Gemini rest-reminder ("休息一下") auto-dismiss in both `goal_auto_continue.js` (added `isElementVisible()` for background/hidden tabs) and `lib.rs` (dialog-scoped UIA scan with `$unsafeRe` safety exclusion).
- Fixed multi-window / Win+Tab click focus via `focus_webview_child` targeting `Chrome_RenderWidgetHostHWND` and `ensure_window_foreground` on unfocused clicks.
- Fixed "本次运行已自动放行 X 次" missing backend policy-allowed calls by tracking `dashboard.totalToolCalls` deltas.

## [0.5.9] - 2026-12-22

### Added
- **Goal Mode browser auto-continue**: Added `goal_auto_continue.js` content script in the Chromium extension (`manifest.json`) to detect Gemini tool-call-limit pauses, call `goal.check_pause`, and automatically submit the continuation prompt (with deduplication and cooldown).

### Changed
- Aligned Recent Activity status labels (`成功`, `失败`, `已拒绝`, `执行中`) to uniform width/height and centered vertically across the full row; truncated tool names and summaries to a single line with ellipsis.
- Updated Home "已连接" subtitle to display `当前项目：<name>` (or `当前项目：无` when none).
- Removed the manual "刷新" button from the Home Recent Activity section.
- Optimized fullscreen/maximized switching by removing `corner-shape: squircle` from `.main`, promoting `.scroll` to its own compositor layer, debouncing `syncWindowMaximized()` on resize, slowing background polling while hidden, and disabling `CalculateNativeWinOcclusion` / background throttling on both `main` and `tray-menu` WebView2 windows.

### Fixed
- Fixed `goal_engine.py` FastMCP tool registration failure (`NameError: name 'Field' is not defined`) caused by lazy `Field` import with `from __future__ import annotations`.
- Fixed desktop-to-backend `goalModeEnabled` drift by syncing `goalModeEnabled` to `settings.set` on app startup (`init()`).
- Fixed "任务完成时播放提示音" firing on every tool call instead of explicit task completion actions (`goal_finish`, `task_finish`, `task_done`, `complete_task`).
- Fixed "完全自动审批" switch showing as ON while disconnected; it is now forced off and disabled when `!ready`.
- Fixed `HRESULT(0x8007139F)` launch crash by matching `additionalBrowserArgs` across `main` and `tray-menu` windows.
- Fixed full-page flicker on Home refresh by updating `#activityCard` in place and removing `lastPollHHMM` from the overview render signature.

## [0.5.8] - 2026-12-22

### Added
- **Goal Mode**: Added `goal_engine.py` with persistent goal state, MCP tools (`goal_start`, `goal_status`, `goal_update`, `goal_finish`), tool-call-limit pause detection, automatic `server_instructions` injection when enabled, Native Host/extension API routes, and a single `Goal 模式` switch under Settings → 通用 (default `false`).
- Read-only auto-sync of mounted folders from `%LOCALAPPDATA%\Gemini\connected_folders.json` into project registry and dashboard.

### Changed
- Unified project permissions across all projects in both the desktop app and Chromium extension; removed project switchers in Settings/Permissions and the registered project footer on Home.
- Refactored the Chromium extension UI (`style.css`, `cookie_sync.html`) to Apple HIG / iOS style with concentric squircle radii and tab/button motion.
- Replaced all desktop and extension icons/logos (SVG, PNG, ICO) with a fuller, pure-transparent Gemini-style sparkle mark.
- Disabled WebView2 default context menu (outside editable inputs), browser shortcuts (`Ctrl+S/P/U/R/F/G`, `Ctrl+Shift+I/J/R`, `Alt+Left/Right`, `F3/F7/F12`), accidental zoom (`Ctrl+Wheel`, `Ctrl+±/0`), and non-editable `dragstart`.

### Fixed
- Fixed homepage statistics and recent activity staying empty due to `activity.list` omitting the required `cursor` parameter.

## [0.5.7] - 2026-12-22

### Changed
- Changed default `hotkeyEnabled` to `false` (global hotkey disabled by default, alongside `autoApproveAll: false`).
- Removed trailing period from the hotkey modifier prompt (`请同时按住 Ctrl / Alt / Shift`).

### Fixed
- Prevented blue focus ring from stacking on top of red validation error rings for invalid inputs (e.g. Memory editor) and hotkey recorder error states.

## [0.5.6] - 2026-12-22

### Added
- Automated GitHub Actions release workflow (`.github/workflows/release.yml`) triggered by `v*` tags and manual `workflow_dispatch`, building and publishing both the NSIS installer and standalone `gemini-bridge-desktop.exe`.
- Build artifact upload (`actions/upload-artifact@v4`) for both tag and manual workflow runs.
- Repository-level standard documentation: `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`, and PR template.

### Changed
- Removed hover `title` tooltips from sidebar navigation tabs (retaining `aria-label` for accessibility).
- Standardized `README.md`, `src/desktop/README.md`, and `docs/handover.md` to align with `v0.5.6`.

## [0.5.5] - 2026-12-22

### Added
- Per-project serial queue (`_policyQueues`) for `policy.save` in `setPolicyField` and `bulkPolicy`.
- Serial queue (`_configQueue`) for `saveConfig` to prevent stale responses from overwriting newer toggles.
- Subtle DWM outer window border (`DWMWA_BORDER_COLOR`) and 1px titlebar bottom divider.

### Changed
- Converted `bridge_request` and `paste_to_gemini` Tauri commands to `async fn` backed by `spawn_blocking` to eliminate UI main-thread blocking.
- Switched native window drag to non-blocking `PostMessageW(WM_NCLBUTTONDOWN, HTCAPTION)` and triggered drag on any non-zero pointer displacement.
- Narrowed tray menu window width to `172px` and positioned its bottom-left corner snug against the tray icon's top-right corner.
- Aligned all nested border radii to iOS concentric curvature (`inner = outer - padding`) with `corner-shape: squircle`.
- Swapped the positions of "发布页" and "检查更新" buttons in Settings and enabled smooth sliding animations for both "完全自动审批" and "恢复默认询问策略".
- Removed all top toast bubbles and removed the "更新于 HH:MM" timestamp; unified empty and loading states of the "最近活动" card.
- Aligned sidebar tab top edge with right-side page title top edge; refined helper copy.

### Fixed
- Fixed GitHub Releases update check failing due to CSP `connect-src 'none'` by allowing `https://api.github.com`.
- Fixed `revision` conflict errors and stutter when rapidly toggling project permissions.

## [0.5.4] - 2026-12-22

### Security
- Reordered Starlette middleware so `_SecretUrlAuthMiddleware` executes before `_McpTraceMiddleware`; added a 1 MiB POST body buffering cap, control-character sanitization, and 5 MiB rolling log rotation for `mcp-trace.log`.
- Enabled strict Tauri CSP in `tauri.conf.json`.
- Validated `open_external` URLs/paths and `bridge_state_dir` in `src-tauri/src/lib.rs` (rejecting UNC paths, control chars, and `cmd.exe` metacharacters).
- Added streaming decompressed-byte limits and SHA-256 digest verification to `self_updater.py`.
- Added a 16 MiB per-batch limit to cookie sync and tightened Windows NTFS ACLs via `icacls`.
- Expanded `command_policy.py` high-risk list to block interpreters (`python`, `node`, etc.) and dangerous `git` flags/subcommands from `allow_similar`.
- Expanded `ops_engine.py` protected subtrees (`Program Files`, `Program Files (x86)`, `ProgramData`, `~/.ssh`, `~/.gnupg`, `~/.aws`, `~/.kube`).
- Removed `os.path.expandvars` from `search_engine.py` input path normalization and escaped `scope_hint` / `ticket` in `owner_auth.py`.
- Narrowed `AllowSetForegroundWindow` to the running main window PID and removed `noTLSVerify` from `scripts/setup-cloudflare.py`.
- Removed machine-specific `config/GeminiBridgeMCPService.xml` from Git tracking and added it to `.gitignore`.

## [0.5.3] - 2026-12-22

### Changed
- Added cursor screen coordinates `lParam` to native titlebar dragging on the window thread for realtime tracking.
- Anchored the custom tray menu directly to the tray icon rectangle and refined menu width.
- Optimized tab switching with batched segmented-thumb measurements and lightweight opacity transitions.

## [0.5.2] - 2026-12-22

### Added
- Custom iOS-style frameless tray menu window (`tray-menu.html`) with theme sync, keyboard navigation, and `Esc` dismiss.
- Named wake event single-instance activation (`Local\GeminiBridgeDesktopWakeEvent`).

### Changed
- Replaced tao `startDragging` with native Win32 drag messages for consistent dragging across transparency settings.
- Upgraded UI corner radii to 10 / 14 / 20 / 28px continuous-curvature tokens.

## [0.5.1] - 2026-12-22

### Changed
- Polished custom titlebar logo/drag behavior, inline activity refresh, project dropdown alignment, and memory editor ergonomics.

## [0.3.0] - 2026-12-22

### Added
- Initial Tauri 2 + WebView2 desktop companion replacing earlier prototype interfaces.

[Unreleased]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.7.0...HEAD
[0.7.0]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.6.8...v0.7.0
[0.6.8]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.6.7...v0.6.8
[0.6.7]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.6.6...v0.6.7
[0.6.6]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.6.5...v0.6.6
[0.6.5]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.6.4...v0.6.5
[0.6.4]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.6.3...v0.6.4
[0.6.3]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.6.2...v0.6.3
[0.6.2]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.6.1...v0.6.2
[0.6.1]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.5.9...v0.6.0
[0.5.9]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.5.8...v0.5.9
[0.5.8]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.5.7...v0.5.8
[0.5.7]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.5.6...v0.5.7
[0.5.6]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.5.5...v0.5.6
[0.5.5]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.5.4...v0.5.5
[0.5.4]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.5.3...v0.5.4
[0.5.3]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.5.2...v0.5.3
[0.5.2]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.3.0...v0.5.1
[0.3.0]: https://github.com/which0113/gemini-bridge-desktop/releases/tag/v0.3.0
