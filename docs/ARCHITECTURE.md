# Architecture

This document describes how gtnh lays out a server, builds it from the GTNH pack, runs it under systemd, exposes it through the web panel and updates itself. It is for administrators who want to know what happens on disk, and for contributors.

## Overview

```
 Proxmox VE host
 └── unprivileged LXC (Debian 13)
     │
     ├── gtnh.service ─────────── java (user gtnh) ◄── /run/gtnh/console (FIFO) ◄── gtnh cmd / console
     │                                 │
     │                                 └── stdout → journal ──► gtnh logs, panel console
     │
     ├── gtnh-web.service ─────── python3 gtnh-web (user gtnh-web, group gtnh, sandboxed)
     │        │                        │
     │        │ read/write via group   └── sudo -n gtnh-priv <args>   (whitelist)
     │        ▼                                  │
     │   server/  overlay/                       └── systemd-run (transient unit, root)
     │                                                     └── gtnh <args>
     │
     ├── gtnh-backup.timer  → gtnh-backup.service  → gtnh backup create --tag auto --prune
     └── gtnh-restart.timer → gtnh-restart.service → gtnh restart
```

`gtnh` (bash) does all the work. The panel never changes server state as root by itself: it either edits files it is allowed to edit through the `gtnh` group, or asks `gtnh-priv` to run one whitelisted `gtnh` command.

## Directory layout

```
/opt/gtnh/                     GTNH_HOME
├── bin/                       gtnh, gtnh-priv (root:root 0755), gtnh-web, gtnh-web.html
├── releases/<version>/        pristine, unpacked GTNH server packs (+ .gtnh-release metadata)
├── downloads/                 pack zips while downloading (*.part)
├── overlay/                   YOUR changes, applied on every build
│   ├── mods/                  extra server mods (.jar)
│   ├── mods-disabled.txt      glob patterns of pack mods to remove
│   ├── config/                whole-file overrides for server/config/
│   ├── config-set.txt         single keys: file|key|value
│   ├── root/                  files copied to the server root
│   ├── jvm-custom.args        JVM arguments for JVM_MODE=custom
│   └── client/                client-only additions for the player pack (never reach the server)
│       └── mods/ config/ resourcepacks/ shaderpacks/
├── server/                    the running instance: world, player data, built configs and mods
├── state/                     tool state (see below)
├── backups/                   gtnh-<date>-<time>-<version>-<tag>.tar.zst
├── java/<major>/              Eclipse Temurin per Java major version
├── server.pre-restore-<date>/ previous server/ after a restore (removed by gtnh cleanup)
└── overlay.pre-restore-<date>/ previous overlay/ after a restore --overlay

/etc/gtnh/
├── gtnh.conf                  settings (shell syntax; gtnh set KEY value)
└── web/users.json             panel accounts, PBKDF2-SHA256 hashes (0700, owner gtnh-web)

/root/gtnh-setup.txt            first-setup panel address and one-time code (removed when the wizard finishes)
/etc/gtnh/setup-pending        present until the first-setup wizard finishes; the server will not start while it exists
/etc/sudoers.d/gtnh-web        gtnh-web ALL=(root) NOPASSWD: /opt/gtnh/bin/gtnh-priv *
/usr/local/bin/gtnh            symlink to /opt/gtnh/bin/gtnh
```

Files in `state/`:

| File | Purpose |
|---|---|
| `version`, `previous_version` | built GTNH version, and the one before the last update (for `gtnh rollback`) |
| `managed.list` | top-level entries of `server/` that came from the pack in the last build |
| `config-baseline.sha256` | checksums of `server/config/` taken after the first start of a build; `gtnh config changes` compares against it |
| `confirm-once` | if present, the next start adds `-Dfml.queryResult=confirm` and deletes the file |
| `pack-jvm.args` | JVM arguments taken from the pack's start script, passed as an `@argfile` |
| `update-plan-<from>-to-<to>.txt` | full mod diff from the last update plan |
| `upload/` | jars uploaded through the panel, waiting for `gtnh-priv` (root:gtnh 2770) |
| `prism/` | client pack cache, build output and settings (owned by gtnh-web) |

Users: `gtnh` runs the server and owns `server/`, `overlay/`, `state/` and `backups/`. `gtnh-web` runs the panel and is in group `gtnh`. `server/` and `overlay/` are group-writable with setgid directories, so both can edit them.

## Build model: pristine release + overlay

A GTNH pack is never modified in place. It is unpacked once into `releases/<version>/`, and the running instance in `server/` is assembled from it. `build_instance` (run by `gtnh update`, `gtnh rebuild`, restore and rollback) does this:

1. Keep a copy of `config/JourneyMapServer` (`PERSIST_CONFIG`).
2. Delete every entry listed in `state/managed.list`, which is exactly what the previous build copied in. Without a list (first build), a fixed set is removed (`config`, `libraries`, `mods`, `resources`, `scripts`, the start scripts and jars).
3. Copy each top-level entry of the release into `server/` and record it in a new `managed.list`. Entries in `KEEP_ENTRIES` (`server.properties`, `eula.txt`, `whitelist.json`, `ops.json`, ban lists, `usercache.json`, `serverutilities`) are only copied if they do not exist yet, and are never managed.
4. Apply the overlay, in this order:
   1. delete pack mods matching `mods-disabled.txt` (case-insensitive globs);
   2. copy `overlay/mods/`;
   3. copy `overlay/config/` over `server/config/`;
   4. copy `overlay/root/` over `server/`;
   5. restore `PERSIST_CONFIG`;
   6. apply each `config-set.txt` line to its file (Forge `X:key=` and plain `key=value` syntax);
   7. run executable hooks in `/etc/gtnh/hooks/post-build.d/` (root-owned, not group/other-writable; the overlay is writable by group `gtnh`, so hooks are never taken from there) with `SERVER_DIR`, `GTNH_VERSION` and `GTNH_HOME` set.
5. Write `managed.list` and `state/version`, delete the config baseline, fix ownership and permissions.

Anything not in `managed.list`, such as the world, player data and files mods create at run time, survives a build. Because `config/` is rebuilt from the pack, edits made directly in `server/config/` are lost unless they are in the overlay. Before an update or rebuild, gtnh compares `server/config/` with the baseline and offers to save changed files to `overlay/config/`. In unattended mode, or if you decline, it copies them to `backups/config-changes-<date>/` instead.

`overlay/client/` is skipped by the build. It belongs to the client pack generator.

## systemd units

All units are written by `gtnh` (`write_units`), on setup and on every `self-update`.

| Unit | What it does |
|---|---|
| `gtnh.service` | The server, as user `gtnh`. `ExecStartPre=gtnh _pre-start` checks the EULA and Java and creates the console FIFO `/run/gtnh/console`. `ExecStart=gtnh _launch` builds the JVM arguments and `exec`s Java with the FIFO as stdin. `ExecStartPost=gtnh _post-start` waits for `Done (`, makes owner-only config files group-writable and records the config baseline. `ExecStop=gtnh _stop` sends `stop` through the FIFO and waits up to `STOP_TIMEOUT` (240 s). `Restart=on-failure` after 30 s, at most 4 starts in 10 minutes. |
| `gtnh-web.service` | The panel, as `gtnh-web` (group `gtnh`), with `ProtectSystem=full`, `ProtectHome`, `PrivateTmp`, `PrivateDevices` and restricted address families. |
| `gtnh-backup.timer` / `.service` | `gtnh backup create --tag auto --prune`, at low CPU and I/O priority. Off by default; `gtnh schedule backup '<OnCalendar>'`. |
| `gtnh-restart.timer` / `.service` | `gtnh restart`, with the player countdown. Off by default; `gtnh schedule restart '<OnCalendar>'`. |
| `gtnh-priv-<time>-<pid>.service` | Transient units started by `gtnh-priv` for panel actions. |

`gtnh schedule` writes the time to a drop-in (`/etc/systemd/system/gtnh-<what>.timer.d/schedule.conf`).

Console commands (`gtnh cmd`, `gtnh console`, player warnings, `save-all` before backups) are written into the FIFO. Responses are read back from the journal.

## Web panel without root

The panel (`src/gtnh-web`) uses only the Python standard library and serves `gtnh-web.html`. It runs as the unprivileged `gtnh-web` user.

- **Direct access through group `gtnh`:** reading status, the journal (via group `systemd-journal`), and editing files in `server/` and `overlay/` (file browser, configs, mods to disable, client pack additions).
- **Root actions through `gtnh-priv`:** start, stop, restart, update, rebuild, backups and restores, Java update, settings, schedules, adding uploaded mods, `self-update`. The panel runs `sudo -n /opt/gtnh/bin/gtnh-priv [--lang pl|en] <gtnh arguments>`.

`gtnh-priv`:

1. checks the arguments against a fixed whitelist of argument shapes: allowed commands, regular expressions for versions, backup file names, mod patterns and schedules, and a limited list of `gtnh set` keys. Anything else is refused with exit code 64;
2. logs every call, accepted or refused, with `logger -t gtnh-priv`;
3. starts itself again with `systemd-run --wait --pipe --collect` as a transient unit. That unit validates the arguments a second time and then `exec`s `gtnh`.

The transient unit runs outside the panel's sandbox and cgroup, so a `self-update` can restart `gtnh-web` without killing its own job. Uploaded jars are only accepted from `state/upload/`, and are copied through a verified file descriptor so the path cannot be swapped for a symlink after the check. The panel cannot pass `--force` to `gtnh update`.

Accounts have one of three roles (`viewer`, `operator`, `admin`), checked on every request. Failed logins are rate-limited per account and per client IP. Every change is written to the journal as an `audit` line. With `WEB_TRUST_PROXY=yes`, the client IP is taken from `X-Forwarded-For` only when the connection comes from an address in `WEB_PROXY_FROM`.

## GTNH update flow

`gtnh update [version|URL|file.zip] [-y] [--dry-run] [--no-start] [--force] [--no-steps]`:

```
resolve target ─► downgrade guard ─► plan intermediate steps ─► download + verify pack
      │                                                                  │
      ▼                                                                  ▼
  latest from GTNH                                              update report (plan)
  downloads page                                                   │  --dry-run: stop here
                                                                   ▼
            confirm ─► install Java ─► save hand-edited configs ─► warn players, stop
                                                                   │
                                                                   ▼
            backup (tag "update") ─► record previous_version ─► for each step:
                                                                build, confirm-once,
                                                                start, wait, stop
                                                                   │
                                                                   ▼
            build final version ─► confirm-once ─► prune old releases ─► start
```

1. **Target.** Without an argument, the newest `…_Server_Java_17-N.zip` on the GTNH downloads page. A version number is looked up on the GTNH download server. Java 8 packs are refused.
2. **Downgrade guard.** If the target is older than the installed version and a world exists, the update stops unless `--force` is given.
3. **Steps.** If the update skips major versions (e.g. 2.7 → 2.9) and a world exists, gtnh finds the last release of each skipped version (2.8.x) and plans to go through them. `--no-steps` turns this off.
4. **Download.** The zip is checked with `unzip -t` and unpacked to `releases/<version>/`. The server keeps running.
5. **Report.** Pack mods added, removed and updated; overlay mods the new pack now ships; `mods-disabled.txt` patterns that match nothing; `overlay/config` files the pack changed or removed; `config-set.txt` keys that no longer exist; Java change; new mods from the pack changelog; disk space. The full mod diff goes to `state/update-plan-<from>-to-<to>.txt`. `--dry-run` stops here.
6. **Confirm** (skipped with `-y`), then install the needed Java.
7. **Config guard.** Changed configs are saved to the overlay, or copied aside (see *Build model*).
8. **Stop** with the player countdown (`RESTART_WARN`).
9. **Backup** with tag `update`. Only the newest `BACKUP_KEEP_UPDATE` (3) are kept.
10. **previous_version** is recorded before any step runs, so `gtnh rollback` works even if a step fails.
11. **Intermediate steps**: build, create `confirm-once`, start the server, wait for `Done (`, wait 20 s, stop.
12. **Final build**, then `confirm-once` so the first start accepts block ID changes.
13. **Prune** releases beyond `KEEP_RELEASES` (2), never the current or previous one.
14. **Start** if the server was running before, or on a fresh install, unless `--no-start` is given.

`gtnh rollback` restores the newest `update` backup made on `previous_version`.

## Backups

`gtnh backup` sends `save-off` and `save-all` if the server is running, waits for `Saved the world`, writes the archive with `tar` + `zstd` under `nice`/`ionice`, then sends `save-on`.

- **Excluded:** everything in `managed.list` except `config/` (mods, libraries… are rebuilt from the pack), plus `BACKUP_EXCLUDE` (`logs crash-reports backups`).
- **Included:** the world, player data, `server/config/`, and a copy of `overlay/` stored as `.gtnh-overlay/`, plus a `.gtnh-backup` metadata file (GTNH version, date, tag, gtnh version).
- **Tags:** `manual` (default), `auto` (timer, pruned to `BACKUP_KEEP`, default 14), `update` (pruned to `BACKUP_KEEP_UPDATE`, default 3).
- **Hook:** `BACKUP_HOOK` runs after each backup with the archive path as `$1`.

A restore reads the version from `.gtnh-backup`, fetches that pack if needed, moves `server/` aside, rebuilds the instance on that version, extracts the archive over it and creates `confirm-once`. `--overlay` also replaces `overlay/` with the copy in the backup.

## Signed self-update

`gtnh self-update` updates `gtnh`, `gtnh-priv`, `gtnh-web` and `gtnh-web.html`.

**Release side** (`.github/workflows/release.yml`, on a `vX.Y.Z` tag): check that the tag matches `GTNH_CLI_VERSION` and that `SIGN_PUBKEY` is set, run the tests, collect the release files and a `VERSION` file, write `SHA256SUMS`, sign it with minisign using the `MINISIGN_SECRET_KEY` secret, verify the signature with the public key from `src/gtnh`, and publish the GitHub release. Tags with a suffix (`-rc.1`) become pre-releases.

**Client side**, channel `stable` (default):

1. Refuse if `SIGN_PUBKEY` is still the placeholder.
2. Download `SHA256SUMS` and `SHA256SUMS.minisig` from `releases/latest/download/`, or from `releases/download/vX` with `--version X`.
3. Verify the signature with `minisign -V -P $SIGN_PUBKEY`. On failure nothing is installed.
4. Require every release file to be listed in `SHA256SUMS`, download them, and check them with `sha256sum -c`.
5. Check `bash -n` on the shell scripts and read the new version.
6. Refuse to install an older version as "latest" unless `--version X --force` is given. This protects against replaying an old, validly signed release.
7. Install the files to `/opt/gtnh/bin/`, then re-run the panel user setup, rewrite the systemd units and restart `gtnh-web`.

Channel `main` (`--channel main` or `UPDATE_CHANNEL=main`) downloads `src/` from the head of the main branch at `REPO_RAW` without any signature, with only a syntax check. It is meant for development.

## Client pack (Prism Launcher + packwiz)

The panel's **Client pack** page builds a Prism Launcher instance for players:

- **Inputs:** the official GTNH client zip for the server's version (downloaded into `state/prism/cache/`), plus the files in `overlay/client/{mods,config,resourcepacks,shaderpacks}`. A client mod with the same name key as a pack mod (file name without version, lowercased, the same rule as the update report) replaces it. Server mods in `overlay/mods` never go into the client pack.
- **Output:** a packwiz index (`pack.toml`, `index.toml` and file entries) in `state/prism/out/`, plus a small instance zip that contains `packwiz-installer-bootstrap.jar` and a pre-launch command pointing at the panel.
- **Sync:** on every launch, Prism runs packwiz, which compares the index with the local instance and downloads only what changed.
- **Serving:** logged-in users can always download. Token links are served under `/prism/<token>/…`; optional public download is served under `/client/…`. Pack downloads are rate-limited per client IP.

`overlay/client/` is included in every backup together with the rest of `overlay/`.
