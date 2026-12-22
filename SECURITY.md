# Security Policy

## Supported Versions

| Version | Supported |
| --- | --- |
| `0.5.4+` | Yes |
| `< 0.5.4` | No (please upgrade) |

## Security Architecture

Gemini Bridge Desktop and its companion MCP backend enforce defense-in-depth across local and remote boundaries:

- **Authenticated MCP Endpoint**: Supports OAuth (with PKCE) and 256-bit constant-time `secret-url` authentication. Unauthenticated requests are rejected before trace logging or body buffering.
- **Native Host Control Plane**: Communication between the desktop app, Chromium extension, and local backend uses length-prefixed stdio JSON with strict field whitelisting.
- **Desktop Sandbox & IPC**:
  - WebView2 Content Security Policy (CSP) restricts scripts to `'self'` and outbound connections solely to `https://api.github.com` for update checks.
  - `open_external` restricts URLs and local targets to validated HTTP(S) URLs or existing non-network directories.
  - `bridge_state_dir` rejects relative paths, UNC paths, control characters, and shell metacharacters.
- **Command & Filesystem Guardrails**:
  - High-risk commands, script interpreters (`python`, `node`, etc.), and indirect-exec `git` flags are excluded from `allow_similar` approvals.
  - Whole-machine plugin operations protect OS kernel/program directories and user credential directories (`~/.ssh`, `~/.gnupg`, `~/.aws`, `~/.kube`).
- **Safe Self-Updater**: Enforces pinned download prefixes, streaming decompressed-byte limits, and SHA-256 digest verification when provided by release metadata.
- **Secret Hygiene**: Tokens, runtime logs, local service XML with machine-specific paths, and large binaries are excluded via `.gitignore`.

## Reporting a Vulnerability

Please **do not** open a public issue for security vulnerabilities.

Instead, report vulnerabilities privately via [GitHub Security Advisories](https://github.com/which0113/gemini-bridge-desktop/security/advisories/new) with:

- A clear description of the issue and affected component/version
- Steps to reproduce or minimal non-destructive verification
- Potential impact and any suggested remediation

We will acknowledge receipt and work toward a timely fix and coordinated disclosure.
