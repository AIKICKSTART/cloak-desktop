# Cloak Desktop

Tauri 2 desktop app for **AI Kick Start / Cloak** — local PII replacement for PDF, DOCX, and XLSX.

- **Landing + downloads:** [`AIKICKSTART/cloak`](https://github.com/AIKICKSTART/cloak)
- **Installers:** GitHub Releases (MSI on Windows, DMG on macOS, AppImage on Linux)

## Build locally

```powershell
pnpm install --frozen-lockfile
pnpm desktop:build
```

Artifacts: `desktop/src-tauri/target/release/bundle/`

## Release

```powershell
git tag desktop-v0.1.0
git push origin desktop-v0.1.0
```

`desktop-release.yml` builds all platforms, publishes to GitHub Releases, and wires download URLs into the Vercel landing project.

## Structure

| Path | Purpose |
|------|---------|
| `desktop/src-tauri/` | Tauri 2 Rust shell |
| `desktop-ui/` | Vite renderer |
| `sidecar/` | FastAPI sidecar (PyInstaller-frozen into bundle) |
| `ops/` | Signing, updater manifest, Vercel URL wiring |