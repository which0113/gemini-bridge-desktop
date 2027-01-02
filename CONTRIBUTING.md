# Contributing

Thank you for contributing to **Gemini Bridge Desktop**!

## Prerequisites

- **OS**: Windows 10 / 11 (x64)
- **Node.js**: 22+
- **Rust**: Stable toolchain (`rustup`)
- **C++ Build Tools**: MSVC Build Tools + Windows SDK (for Tauri WebView2 builds)
- **Python**: 3.11 / 3.12 (for backend modules & scripts)

## Local Setup

```powershell
# Desktop app dependencies & dev mode
cd src\desktop
npm ci
npm run dev
```

For full release builds:

```bat
scripts\build-installer.bat
```

## Commit Convention

Follow [Conventional Commits](https://www.conventionalcommits.org/):

- `feat(scope): ...` — new user-facing capability
- `fix(scope): ...` — bug fix
- `security: ...` — security hardening or vulnerability fix
- `perf(scope): ...` — performance improvement
- `docs: ...` — documentation only
- `chore(release): ...` — version bumps, CI, build, or maintenance

## Documentation Rules

Keep documentation synchronized whenever behavior, UI, or configuration changes:

- `README.md` — high-level overview, architecture, quick start, and configuration reference
- `CHANGELOG.md` — user-visible changes under the matching version heading
- `docs/ui-spec.md` — UI layout, visual tokens, interaction rules, and accessibility
- `docs/handover.md` — operational notes, troubleshooting, and maintainer context
- `src/desktop/README.md` — desktop-specific runtime behavior and self-test checklist

## Pull Request Checklist

- [ ] No secrets, tokens, personal absolute paths, or generated binaries (`tools/*.exe`, `*.log`, `config/GeminiBridgeMCPService.xml`) are staged.
- [ ] Rust changes pass `cargo check` with zero warnings (`src/desktop/src-tauri`).
- [ ] Python changes pass `python -m py_compile` and `python -m unittest discover -s tests -v`.
- [ ] JavaScript changes pass `node --check` across `src/desktop/web/` and `src/backend/extension-chromium/`.
- [ ] Tauri capabilities (`src/desktop/src-tauri/capabilities/{default,tray}.json`) follow least privilege.
- [ ] `src/backend/extension-chromium/` and `src/backend/source/extension/src/` remain synchronized.
- [ ] `CHANGELOG.md` and affected docs are updated.

## Release Process

1. Update version numbers in all version-parity files:
   - `src/desktop/package.json` & `src/desktop/package-lock.json`
   - `src/desktop/src-tauri/Cargo.toml` (run `cargo check` to sync `Cargo.lock`)
   - `src/desktop/src-tauri/tauri.conf.json`
   - `src/desktop/web/app.js` (`state.system.version`)
   - `src/backend/extension-chromium/manifest.json` & `src/backend/source/extension/manifest.{chromium,firefox}.json`
   - `src/backend/source/backend/gemini_bridge/__init__.py` (`__version__`, `__plus_version__`)
2. Update `CHANGELOG.md` and relevant docs.
3. Commit and push to `main`.
4. Create and push an annotated tag:
   ```powershell
   git tag -a vX.Y.Z -m "Gemini Bridge Desktop vX.Y.Z"
   git push origin vX.Y.Z
   ```
5. GitHub Actions (`.github/workflows/release.yml`) verifies version parity and tests, builds the Windows NSIS installer and standalone executable, generates `SHA256SUMS.txt`, and publishes the GitHub Release.
