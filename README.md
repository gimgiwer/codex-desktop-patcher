# codex-desktop-patcher

[![Platform](https://img.shields.io/badge/Platform-Linux--only-blue.svg)](#what-it-does-not-touch)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab.svg)](#requirements)
[![License](https://img.shields.io/badge/License-GPL--3.0--or--later-green.svg)](LICENSE)

[English](README.md) | [Русский](README-ru.md)

---

<a name="english"></a>
## English

Single-file Python 3 patcher for Linux Codex Desktop (`chatgpt-desktop` / `chatgpt-desktop-bin`). It unlocks Fast/Speed mode and composer dictation when running Codex Desktop through a local `codex-lb` proxy with `requires_openai_auth = false`.

No runtime wrapper, launcher, or background daemon is needed. The script edits `webview.asar` and `app.asar` on disk in-place with exact byte-length replacements, updates the embedded SHA-256 integrity hashes in the ASAR JSON header, and leaves archive sizes and offsets untouched.

### Contents

- [What it patches](#what-it-patches)
- [What it does not touch](#what-it-does-not-touch)
- [Requirements](#requirements)
- [Install](#install)
- [Usage](#usage)
- [Arch Linux pacman hook](#arch-linux-pacman-hook)
- [Development and tests](#development-and-tests)

### What it patches

When `requires_openai_auth = false` is configured for `codex-lb`, Codex Desktop leaves `authMethod` as `null` and hides features that are otherwise already supported by `codex-lb`. The patcher updates these gates:

- `ui-access`, `request-access`, `queue-default-access`, and `queue-explicit-access` in `webview.asar` (15 hits) and `app.asar` (2 hits) to unlock the Fast/Speed tier selector and queue checks.
- `dictation-access` in `webview.asar` (1 hit) to lift the `authMethod === "chatgpt"` check while keeping the browser `getUserMedia` / `MediaRecorder` capability check intact.
- `dictation-transcribe` in `webview.asar` (3 hits) to route `POST /transcribe` directly to `codex-lb` (`http://127.0.0.1:2455/backend-api/transcribe` by default) and drop `expectedIdentity` so transcription runs through the `codex-lb` account pool and its per-account proxies.

### What it does not touch

- **macOS and Windows (Linux only).** Electron embeds the ASAR header SHA-256 inside the signed app binary on macOS and Windows. On Linux `chatgpt-desktop`, only the per-file SHA-256 hashes inside the ASAR header are checked, which this tool recalculates.
- **Realtime Voice Mode.** `codex-lb` does not implement `/wham/realtime/calls` or `/settings/voices`, and WebRTC audio would bypass per-account proxies over direct UDP/ICE.
- **Cloud and ChatGPT web features.** Features like `chatgpt`, `cloud.execution`, `automations.cloud`, `image-generation`, and `read-aloud` require a live ChatGPT web session or first-party API endpoints not provided by `codex-lb`.

### Requirements

- Linux with `chatgpt-desktop` or `chatgpt-desktop-bin` installed under `/usr/lib/chatgpt/resources/` (`webview.asar` and `app.asar`).
- Python 3.10+ (standard library only, zero external dependencies).
- A running `codex-lb` instance with `prohibitFastMode = false` and `POST /backend-api/transcribe` reachable.

### Install

On Arch Linux, install from the AUR (this installs `/usr/bin/codex-desktop-patcher` and enables the `pacman` hook in `/usr/share/libalpm/hooks/95-codex-desktop-patcher.hook` automatically):

```bash
paru -S codex-desktop-patcher
```

On other distributions (or to install manually):

```bash
sudo install -Dm 0755 codex-desktop-patcher /usr/local/bin/codex-desktop-patcher
```

### Usage

Close Codex Desktop before running `apply` or `restore` so the running Electron process does not hold an mmapped handle on a replaced ASAR file.

```bash
# Inspect current patch and integrity status (read-only)
codex-desktop-patcher check

# Back up originals, patch both ASARs, and prune old backups
sudo codex-desktop-patcher apply

# Point dictation to a custom codex-lb address (works in-place even after patching)
sudo codex-desktop-patcher apply --transcribe-url http://127.0.0.1:2456/backend-api/transcribe

# Keep the last 2 .orig backups per ASAR (0 disables pruning; default is 1)
sudo codex-desktop-patcher apply --keep-backups 2

# Restore the latest unpatched original backup
sudo codex-desktop-patcher restore
```

Default backup directories:

- When run as `root`: `/var/lib/codex-desktop-patcher/backups`
- When run as a regular user: `$XDG_STATE_HOME/codex-desktop-patcher/backups` (falls back to `~/.local/state/codex-desktop-patcher/backups`)

You can override both directories with `--resources-dir` and `--backup-dir`. Upgrading a partially patched ASAR or updating `--transcribe-url` keeps the existing `.latest` original backup untouched.

### Arch Linux pacman hook

To reapply the patch automatically whenever `chatgpt-desktop` updates `webview.asar` or `app.asar`:

```bash
sudo install -Dm 0644 hooks/95-codex-desktop-patcher.hook /etc/pacman.d/hooks/95-codex-desktop-patcher.hook
```

### Development and tests

The test suite constructs synthetic single-block and multi-block ASAR archives and verifies `check`, `apply`, idempotent reruns, in-place `--transcribe-url` updates, `--keep-backups` pruning, `PARTIAL` upgrades, duplicate and empty ASAR entries, full archive integrity checks, transactional rollback, `restore` SHA-256 parity, and safety rejections.

```bash
python3 -m py_compile codex-desktop-patcher
ruff check codex-desktop-patcher tests
pytest -v
```

### License

**License.** Licensed under the GNU General Public License v3.0 or later ([LICENSE](LICENSE)). Alternative or commercial licensing terms are available upon request for portions owned by the project author. Please contact [gimgiwer](https://github.com/gimgiwer).
