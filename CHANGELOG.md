# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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

[0.5.6]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.5.5...v0.5.6
[0.5.5]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.5.4...v0.5.5
[0.5.4]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.5.3...v0.5.4
[0.5.3]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.5.2...v0.5.3
[0.5.2]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/which0113/gemini-bridge-desktop/compare/v0.3.0...v0.5.1
[0.3.0]: https://github.com/which0113/gemini-bridge-desktop/releases/tag/v0.3.0
