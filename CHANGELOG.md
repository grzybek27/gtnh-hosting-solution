# Changelog

All notable changes to this project are listed here. Versions follow [semantic versioning](https://semver.org/); `GTNH_CLI_VERSION` in `src/gtnh` is the project version.

## [Unreleased]

### Changed
- The installer no longer downloads the server or asks about the EULA, and `GTNH_ACCEPT_EULA`, `GTNH_START`, `GTNH_VERSION`, `GTNH_SERVER_PORT` and `GTNH_BACKUP_TIMER` are gone: all of that is in the first-setup wizard. Existing installations are not affected.

### Added
- First-setup wizard: a new installation sets up only the manager and the web panel and prints a one-time setup code. The wizard in the panel (it cannot be skipped) creates the admin account and installs the chosen GTNH version. It also sets up the world: seed, world type, or an imported world of any size. The server does not start until the wizard finishes. New commands: `gtnh setup status|code|finish`, `gtnh versions [--beta]` and `gtnh world import FILE [--replace]`. The archive is unpacked as the server user, never as root.
- GTNH beta channel: `gtnh update beta`, or `PACK_CHANNEL=beta` to follow betas and release candidates of the next version; explicit pre-release versions are found under `ServerPacks/betas/`.
- Automatic GTNH update on a schedule (`gtnh schedule update`), opt-in: same version line only, rolls back to the pre-update backup if the new version does not start.
- Panel: release channel setting (Updates page); client packs for betas and RCs.
- `gtnh update --reinstall [VERSION]`: install a version again or retry past a blocked automatic update (never a downgrade).
- Panel **Updates** page: GTNH version and channel, update now, force (reinstall), roll back, update history, automatic update, client pack auto-build, gtnh and Java updates.
- Panel: reverse proxy trust under Configuration → Panel, and a "Trust this proxy" button in the warning shown when an untrusted proxy is detected.
- Client pack rebuilds itself in the background after a GTNH version change (switchable); links use the public HTTPS address seen through a trusted reverse proxy.
- Update history in `state/update-history` (updates, failed automatic attempts, rollbacks; manual or automatic).
- `gtnh profile [SECONDS] [--local] | health | cancel`: lag profile and health report with spark (GTNH 2.9.3+).

### Security
- Files root writes into the group-writable trees are written only through the descriptor that created them: swapping the temp file for a symlink can no longer redirect a root write.
- Root never follows symlinks or runs code from the group-writable trees (`overlay/`, `server/`, `state/`); files there are written atomically through private temp files.
- Post-build hooks moved to `/etc/gtnh/hooks/post-build.d` (root-owned); `overlay/hooks/post-build.d` is ignored with a warning.
- Backup restore validates the version metadata and never restores file ownership from the archive; `--overlay` checks the backup before stopping the server.
- `gtnh-priv --run` only runs inside its systemd unit; tighter patterns for schedules and mod patterns.
- Panel: login rate limits per IP, pinned and checksummed packwiz bootstrap, Subresource Integrity for the editor, validated request sizes and request timeouts, generic error pages.
- Support bundles also redact `pwd` keys and Discord webhook URLs.

### Fixed
- `gtnh rollback` could lose its backup after repeated `update --reinstall`; safety copies of changed configs no longer pile up (newest 10 kept).
- Client pack stayed on the old GTNH version after an update until rebuilt by hand, and the public download returned 404 after a panel update (#3).
- `gtnh java use N` no longer saves a Java version that failed to install; `gtnh prop get` of a missing key exits with an error.
- Panel: shows a crashed server that systemd is restarting; a job cut off by a panel restart is reported as interrupted instead of vanishing; API errors follow the panel language; the public client-pack download no longer carries the private token; one Cache-Control header.
- Installer: the summary no longer says the server is starting when the EULA was declined; `pct exec` hints use the full path; a warning when there is no terminal to ask about the EULA; `bash -c "$(curl …)"` never picks up local files from the current directory.
- Backups are created 0640 (readable by the panel, not writable by group `gtnh`); `gtnh doctor` says how to fix a small heap.
- `tuned` JVM mode: `AlwaysPreTouch` only with 16 GB of RAM or more; explicit ZGC keeps 1 GB more headroom; Transparent Huge Pages for ZGC only when shared-memory THP is enabled.

## [1.0.0-rc.1] - 2026-12-21

First public release candidate.

### Installer
- Proxmox installer in community-scripts/ProxmoxVE style (`ct/gtnh.sh` + `install/gtnh-install.sh`), with a standalone fallback (`misc/gtnh-standalone.sh`) when the community-scripts engine is unavailable.
- Unattended options: `GTNH_VERSION`, `GTNH_SERVER_PORT`, `GTNH_ACCEPT_EULA`, `GTNH_START`, `GTNH_BACKUP_TIMER`.

### Server management (`gtnh`)
- Pristine release + overlay model: your mods, disabled mods, configs and single config keys survive every update.
- Java (Eclipse Temurin) picked and installed per pack; tuned heap and GC defaults; or the pack's own JVM arguments.
- Live backups, restore, rollback; scheduled backups and restarts with player warnings.
- `gtnh support-bundle [--anonymize]`: diagnostics archive with secrets redacted.
- English messages by default, Polish with `GTNH_LANG=pl` (or `auto` from the system locale).
- Backups include a copy of `overlay/`; `gtnh backup restore FILE --overlay` brings it back after losing the container.
- Input validation for `gtnh set`, `prop set`, `java use` and backup tags; `rebuild` keeps a copy of manually edited configs; `cleanup` never deletes a replaced world without an explicit yes.

### Safer GTNH updates
- `gtnh update --dry-run` and a pre-update report:
  - pack mod changes;
  - overlay mods that the new pack now ships;
  - dead disable patterns;
  - overridden config files that the pack changed;
  - removed config keys;
  - changelog;
  - disk space.
- Automatic step-by-step updates across skipped major versions (e.g. 2.7 → 2.8.4 → 2.9), migrating the world on each step.
- Downgrades over an existing world are refused without `--force`.
- `misc/gtnh-update-test.sh`: try an update on a throw-away clone of the container first.

### Web panel
- Accounts with roles (viewer / operator / admin), PBKDF2 hashes, rate limiting, audit log, PL/EN UI.
- Runs without root; privileged actions go through the `gtnh-priv` whitelist.
- Reverse-proxy support (`WEB_TRUST_PROXY`, `WEB_PROXY_FROM`, secure cookies).
- Client pack for players: a Prism Launcher instance (official GTNH client + client-only additions) kept in sync with packwiz, with optional public download.

### Project
- MIT license, CI (ShellCheck, bats, Python tests), weekly canary for external dependencies.
- Signed releases (minisign) and verified `gtnh self-update`.
- `RELEASING.md` and `misc/prepare-publish.sh` (sets the repository path and signing key in one step).
- English README with a Polish translation.
