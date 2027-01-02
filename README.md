# Gemini Bridge Desktop

A **Tauri 2 + WebView2** Windows desktop companion for the local Gemini Bridge MCP backend and Cloudflare Tunnel — featuring an Apple HIG / iOS-inspired interface, system tray residency, global hotkey paste, local memory management, and granular project permissions.

[![Release](https://img.shields.io/github/v/release/which0113/gemini-bridge-desktop?label=release)](https://github.com/which0113/gemini-bridge-desktop/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/which0113/gemini-bridge-desktop/ci.yml?label=CI)](https://github.com/which0113/gemini-bridge-desktop/actions/workflows/ci.yml)
[![Build](https://img.shields.io/github/actions/workflow/status/which0113/gemini-bridge-desktop/release.yml?label=release%20workflow)](https://github.com/which0113/gemini-bridge-desktop/actions/workflows/release.yml)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0078D4)](https://github.com/which0113/gemini-bridge-desktop/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](src/desktop/LICENSE)

---

## Table of Contents

- [Features](#features)
- [Architecture](#architecture)
- [Repository Structure](#repository-structure)
- [Quick Start](#quick-start)
- [Configuration](#configuration)
- [Development & Release](#development--release)
- [Documentation](#documentation)
- [Security](#security)
- [License](#license)

## Features

- **Lightweight Tauri 2 + WebView2 Shell**: Rust core with zero-framework frontend (~1.35 MiB NSIS installer).
- **Five-Page Workspace**: Home (`首页`), Approvals (`审批`), Memory (`记忆`), Permissions (`权限`), and Settings (`设置`) with GPU-composited sliding indicator.
- **44px Custom Titlebar**: Logo, theme-synced background, 1px bottom divider, DWM outer border, and non-blocking native dragging after a 4px displacement threshold.
- **System Tray Residency**: Close-to-tray with custom frameless iOS-style context menu (`216×214px`, 188px menu width), anchored snug to the tray icon's corner, supporting keyboard navigation and theme sync.
- **Goal Mode & Service-Owned Watcher**: Optional Goal Mode with a `GeminiBridgeMCPService`-supervised Session-1 watcher (`gb_watcher.py` + `gemini_uia.py`) backed by a persistent PowerShell UIA worker for Neon model verification, rest-reminder dismissal, and Gemini Run Command handling even when the desktop UI is closed.
- **Global Hotkey**: Configurable shortcut (disabled by default; default `Alt + Shift + G`, auto-fallback `Alt + Shift + F9`, override via `GB_HOTKEY`) to paste `@<connector> ` into Gemini.
- **Memory & Permissions**: Local memory search/CRUD/checkpoints (auto-memory disabled by default), unified allow/ask/deny policies, serial queues eliminating concurrent save conflicts, and smooth optimistic animations.
- **Non-Blocking IPC & Hardened Security**: Async `spawn_blocking` IPC commands, split least-privilege Tauri capabilities (`default.json` + `tray.json`), strict CSP (`connect-src https://api.github.com; object-src 'none'`), validated external URLs/state directories, and hardened backend/plugin/extension boundaries.
- **Update Check & Single Instance**: Checks GitHub Releases (never silently installs), restores window geometry, and wakes existing instances via named Win32 events.

## Architecture

```mermaid
flowchart LR
  G["Gemini Desktop"] -->|"MCP @Gemini Bridge"| CF["Cloudflare Tunnel (GeminiBridgeCFService)"]
  CF -->|"localhost:47645"| MCP["Python MCP Backend (GeminiBridgeMCPService)"]
  MCP --> DB[("control.sqlite3 / memory")]
  UI["Gemini Bridge Desktop (Tauri 2 + WebView2)"] -->|"Native Host stdio JSON"| DB
```

| Windows Service | Responsibility |
| --- | --- |
| `GeminiBridgeCFService` | Cloudflare Tunnel (`C:\ProgramData\cloudflared\token`) |
| `GeminiBridgeMCPService` | Local Python MCP backend listening on port `47645` (WinSW) |

## Repository Structure

```text
gemini-bridge-desktop/
├── .github/
│   ├── workflows/ci.yml            PR/push CI (Python, JS, version parity, Rust check)
│   ├── workflows/release.yml       Automated Windows build, SHA256SUMS & GitHub Release
│   └── PULL_REQUEST_TEMPLATE.md    Standard PR verification checklist
├── config/
│   └── GeminiBridgeMCPService.xml.template  Portable WinSW template (%BASE%)
├── docs/
│   ├── handover.md                 Maintainer handover & troubleshooting guide
│   └── ui-spec.md                  UI & interaction specification
├── scripts/
│   ├── build-installer.bat         Local MSVC/NSIS build script (auto-detects VS/SDK)
│   ├── gb.py / gb.cmd              Standalone one-way CLI dispatcher to Gemini Desktop
│   ├── install-services.bat        Install Windows services (Admin)
│   ├── setup-cloudflare.py         Configure Cloudflare DNS & tunnel ingress
│   ├── start-app.bat               Start / minimize / stop / status / restart
│   └── verify.bat                  Verify services, port 47645, and endpoints
├── src/
│   ├── desktop/                    Tauri 2 + WebView2 desktop app (v0.7.0)
│   └── backend/                    Gemini Bridge backend, plugins & Chromium extension
├── tests/                          Unit & security regression test suite
├── tools/                          Optional local binaries (gitignored)
├── .gitattributes                  Consistent LF/CRLF normalization across OSes
├── CHANGELOG.md                    Keep a Changelog release history
├── CONTRIBUTING.md                 Contribution, commit & release guidelines
├── SECURITY.md                     Security architecture & reporting policy
└── README.md                       Project overview (this file)
```

> Large binaries in `tools/` (`cloudflared.exe`, `winsw-x64.exe`) and machine-specific `config/GeminiBridgeMCPService.xml` are excluded from Git.

## Quick Start

### 1. Backend & Tunnel

1. Deploy `src/backend/` to `%LOCALAPPDATA%\GeminiBridge` via `scripts/setup-friend.ps1` (or follow [使用说明（先看我）.md](src/backend/使用说明（先看我）.md)).
2. Configure Cloudflare DNS and tunnel ingress:
   ```bat
   set CF_API_TOKEN=<token>
   python scripts\setup-cloudflare.py --account ACCOUNT_ID --zone ZONE_ID --tunnel TUNNEL_ID --host gemini.example.com --port 47645
   ```
3. Install Windows services as Administrator:
   ```bat
   scripts\install-services.bat
   ```
4. Pair the custom connector (`https://<your-domain>/mcp`) in Gemini Desktop using `配对与修复.bat`.
5. Verify backend health:
   ```bat
   scripts\verify.bat https://<your-domain>
   ```

### 2. Desktop App

Download the latest NSIS installer (`Gemini Bridge_x.y.z_x64-setup.exe`) or standalone `gemini-bridge-desktop.exe` from [GitHub Releases](https://github.com/which0113/gemini-bridge-desktop/releases), or launch from source:

```bat
scripts\start-app.bat                 :: Show window (or bring existing to front)
scripts\start-app.bat start-minimized :: Start minimized to tray
scripts\start-app.bat status          :: Inspect running state
scripts\start-app.bat stop            :: Stop process
scripts\start-app.bat restart         :: Restart
```

## Configuration

Desktop configuration is stored at `%LOCALAPPDATA%\GeminiBridgeDesktop\config.json`:

| Key | Default | Description |
| --- | --- | --- |
| `connectorName` | `"Gemini Bridge"` | Connector prefix used when pasting (`@<name> `) |
| `theme` | `"auto"` | `"auto"` / `"light"` / `"dark"` |
| `soundEnabled` | `true` | Play chime on pending approval |
| `taskDoneSound` | `true` | Play chime on task completion |
| `soundVolume` | `80` | Notification sound volume (`0`–`100`) |
| `autoCheckUpdates` | `true` | Check GitHub Releases automatically |
| `hotkeyEnabled` | `false` | Enable global hotkey registration |
| `hotkey` | `"Alt+Shift+G"` | Global hotkey combination |
| `pasteDirectlyIntoGemini` | `true` | Auto-paste into Gemini; when `false`, copy only |
| `goalModeEnabled` | `false` | Enable Goal Mode persistent execution & auto-continue |
| `goalBackgroundUia` | `false` | Enable accessibility (UIA) background auto-continue & Neon verification |
| `geminiRunCommandPolicy` | `"ask"` | Gemini Desktop Run Command handling (`"allow"` / `"ask"` / `"deny"`) |
| `autoApproveAll` | `false` | Automatically approve incoming requests |
| `contextLimitTokens` | `256000` | Context limit hint (`128000` / `256000` / `1000000`) |
| `bridgeStateDir` | `""` | Custom backend state dir (defaults to `%LOCALAPPDATA%\GeminiBridge`) |
| `currentProject` | `""` | Active project ID (defaults to backend default) |
| `windowGeometry` | `""` | Persisted physical geometry (`WxH+X+Y`) |

## Development & Release

See [CONTRIBUTING.md](CONTRIBUTING.md) for prerequisites, commit conventions, and PR checklists.

```bat
cd src\desktop
npm ci
npm run dev            :: Hot-reload development
npm run build          :: Production build + NSIS installer
npm run build:debug    :: Debug executable only
```

To publish a release, bump the version files, commit to `main`, and push a `v*` tag — `.github/workflows/release.yml` automatically builds and publishes the NSIS installer and standalone executable to GitHub Releases.

## Documentation

| Document | Purpose |
| --- | --- |
| [CHANGELOG.md](CHANGELOG.md) | Release history (Keep a Changelog) |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Setup, conventions, PR checklist, and release workflow |
| [SECURITY.md](SECURITY.md) | Security architecture and vulnerability reporting |
| [docs/ui-spec.md](docs/ui-spec.md) | UI, layout, concentric radii, and accessibility specification |
| [docs/handover.md](docs/handover.md) | Maintainer handover, runtime notes, and troubleshooting |
| [src/desktop/README.md](src/desktop/README.md) | Desktop-specific architecture and self-test checklist |
| [src/backend/使用说明（先看我）.md](src/backend/使用说明（先看我）.md) | Backend bundle installation and pairing guide |

## Security

Please report security issues privately following [SECURITY.md](SECURITY.md). Never commit tokens, credentials, runtime logs, or machine-specific service XML files.

## License

Released under the [MIT License](src/desktop/LICENSE).
