# Security Policy

## Supported Versions

| Version | Supported |
| --- | --- |
| `0.6.8+` | Yes |
| `< 0.6.8` | No (please upgrade) |

## Security Architecture

Gemini Bridge Desktop and its companion MCP backend enforce defense-in-depth across local and remote boundaries:

- **Authenticated MCP Endpoint**: Supports OAuth (with PKCE) and 256-bit constant-time `secret-url` authentication. Unauthenticated requests are rejected before trace logging or body buffering.
- **Native Host Control Plane**: Communication between the desktop app, Chromium extension, and local backend uses length-prefixed stdio JSON with strict field whitelisting.
- **Desktop Sandbox & IPC**:
  - WebView2 Content Security Policy (CSP) restricts scripts to `'self'`, `object-src 'none'`, and outbound connections solely to `https://api.github.com` for update checks.
  - Tauri capabilities are split into least-privilege profiles (`capabilities/default.json` for `main` and `capabilities/tray.json` for `tray-menu`).
  - `open_external` restricts URLs and local targets to validated `https://` URLs or existing non-network absolute directories.
  - `bridge_state_dir` rejects relative paths, UNC paths, control characters, and shell metacharacters.
  - Win32 clipboard reading clamps scans by `GlobalSize()` and foreground paste verifies `GetForegroundWindow() == hwnd` before `SendInput`.
- **Command, Plugin & Browser Guardrails**:
  - High-risk commands (with full Windows `PATHEXT` normalization), script interpreters (`python`, `node`, etc.), and non-allowlisted `git` flags (`-c`, `-C`, `rebase -x`, etc.) are excluded from `allow_similar` approvals.
  - Whole-machine read/write plugins block UNC paths, protect OS/program/Startup/Bridge-source directories and user credentials (`~/.ssh`, `~/.gnupg`, `~/.aws`, `~/.kube`, browser `User Data`, `~/.codex/auth.json`), avoid following symlinks during copies, cap Office XML decompression (32 MiB), and pass dynamic parameters to PowerShell exclusively via environment variables (`$env:GB_*`).
  - Built-in web browser plugin blocks loopback/link-local/RFC1918/metadata SSRF (including DNS resolution checks) and enforces per-connection ownership isolation (`_owner_cid`).
- **Chromium Extension Isolation**:
  - Optional `cookies` + `<all_urls>` permissions always require explicit popup confirmation and are revoked immediately after each one-shot sync or clear.
  - File path actions store trusted paths in an isolated-world `WeakMap`, overlay replacement uses an isolated-world registry instead of DOM events, and pending memory injections use `storage.session` instead of page-shared `sessionStorage`.
- **Safe Self-Updater**: Pinned to `which0113/gemini-bridge-desktop`, disallows unhashed archive/zipball URLs, enforces streaming decompressed-byte limits, and mandates verified SHA-256 digests from release metadata.
- **CI/CD & Secret Hygiene**: Workflows use least-privilege `contents: read` by default (granting `contents: write` only in the isolated release-publish job), enforce version parity and unit tests, generate `SHA256SUMS.txt`, and exclude tokens, logs, local XML, and binaries via `.gitignore`.

## Reporting a Vulnerability

Please **do not** open a public issue for security vulnerabilities.

Instead, report vulnerabilities privately via [GitHub Security Advisories](https://github.com/which0113/gemini-bridge-desktop/security/advisories/new) with:

- A clear description of the issue and affected component/version
- Steps to reproduce or minimal non-destructive verification
- Potential impact and any suggested remediation

We will acknowledge receipt and work toward a timely fix and coordinated disclosure.
