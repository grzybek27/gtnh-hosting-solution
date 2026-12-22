# Troubleshooting

Run the commands below inside the container (`pct enter <CTID>`) as root. Paths assume the defaults (`/opt/gtnh`, `/etc/gtnh/gtnh.conf`).

Start with these two:

```bash
gtnh status      # state, Java, heap, disk, last backup
gtnh doctor      # RAM vs. heap, CPU, THP, disk, swap, EULA, autostart, backups
```

## Where the logs are

| What | Command |
|---|---|
| Server console output (systemd journal) | `gtnh logs` (last 200 lines), `gtnh logs -n 1000`, `gtnh logs -f` (follow) |
| FML log file | `gtnh logs --file` (opens `server/logs/fml-server-latest.log` in `less`) |
| Crash reports | `/opt/gtnh/server/crash-reports/` |
| Service state, exit code, restarts | `systemctl status gtnh` |
| Web panel | `journalctl -u gtnh-web` |
| Panel audit log | `journalctl -u gtnh-web \| grep audit` |
| Privileged panel actions (accepted and refused) | `journalctl -t gtnh-priv` |
| Scheduled backups and restarts | `journalctl -u gtnh-backup -u gtnh-restart`, `gtnh schedule show` |
| Update plan of the last update | `/opt/gtnh/state/update-plan-<from>-to-<to>.txt` |

## Making a support bundle

```bash
gtnh support-bundle --anonymize
```

This writes `/root/gtnh-support-<date>-<time>.tar.gz` (mode 0600). It contains versions, `gtnh status`, `gtnh doctor`, `gtnh jvm`, memory and disk usage, systemd state and timers, the last journal lines of the server, the panel and the timers, `gtnh.conf`, `server.properties`, `managed.list`, the overlay file list, `mods-disabled.txt`, `config-set.txt`, `gtnh config changes`, the backup list, the three newest crash reports and the tail of `fml-server-latest.log` and `latest.log`.

Passwords, tokens, RCON passwords, credentials in URLs and `BACKUP_HOOK` are masked. `--anonymize` also replaces IPv4 addresses and UUIDs (player IDs). The world, panel accounts and credential files are never included. Look through the archive before you attach it to an issue.

## Symptoms

### The server does not start

| Symptom | Cause | Fix |
|---|---|---|
| `Minecraft EULA not accepted (gtnh eula accept).` in `gtnh logs` | `server/eula.txt` does not contain `eula=true`. | `gtnh eula accept`, then `gtnh start`. |
| `Java N is missing — run: gtnh java update` | The Java version the pack needs is not installed in `/opt/gtnh/java/`. | `gtnh java update`. Check the choice with `gtnh java`. |
| `Server is not installed (run: gtnh update).` | No pack has been built yet (`state/version` is empty). | `gtnh update` (or `gtnh update 2.9.3`). |
| `Launch jar not found in /opt/gtnh/server` | The instance is incomplete. | `gtnh rebuild`. |
| `JVM_MODE=custom, but … is empty.` | Custom JVM mode without arguments. | Fill `overlay/jvm-custom.args` (one argument per line) or `gtnh set JVM_MODE pack`. |
| `gtnh status` shows `crashed, restarting` | Java exits with an error. systemd restarts it after 30 s, and gives up (`failed`) after 4 failures in 10 minutes. | Read `gtnh logs -n 500` and the newest file in `crash-reports/`. `gtnh start` clears the failed state. |
| Crash right after you added a mod or updated the pack | Often two versions of the same mod, one from the pack and one in `overlay/mods`. `gtnh update` warns about this in its plan. | `gtnh mods list --extra`, then `gtnh mods remove <file.jar>` or `gtnh mods disable '<pattern>'`, then `gtnh rebuild`. |
| `Failed to start the service — check: systemctl status gtnh` | systemd refused or failed the unit immediately. | `systemctl status gtnh`, `journalctl -u gtnh -n 100`. |

### The first start is slow

GTNH usually needs 1–5 minutes to start. `gtnh start` follows the log until the server prints `Done (`; Ctrl-C only stops watching, and the server keeps starting. Expect a longer start:

- on the first start after installing or updating, when the pack's Java version may be downloaded first;
- after an update across major versions, where each intermediate version is started once to migrate the world;
- with a large heap and `AlwaysPreTouch` (used by `JVM_MODE=tuned`), because the JVM touches all heap memory up front;
- on slow disks.

If you see `Server did not report ready within 1200s.`, the server may still finish. Check `gtnh logs -f`. On slow hardware, raise the limit, then regenerate the systemd units so the unit timeout follows it:

```bash
gtnh set START_TIMEOUT 1800
gtnh _units          # rewrites the units (TimeoutStartSec = START_TIMEOUT + 60)
```

### "World state is utterly corrupted" after a downgrade

**Cause:** a world saved by a newer GTNH version was opened by an older one. The block and item ID maps no longer match, and FML refuses the world.

**Prevention:** `gtnh update <older version>` refuses to downgrade when a world exists:

```
Downgrading 2.9.3 → 2.8.4 would corrupt the world (ID maps). Use: gtnh rollback  (or --force if you know what you are doing).
```

`-y` does not override this, and the web panel cannot pass `--force` at all.

**Fix:**

- If you are going back from your latest update, use `gtnh rollback`. It restores the previous version together with the world from the pre-update backup. Progress since the update is lost.
- If you already forced a downgrade, restore a backup made on that version: `gtnh backup list`, then `gtnh backup restore <file>`. The restore rebuilds the server on the version recorded in the backup.
- Only use `gtnh update <version> --force` on a test copy or with a world you can throw away.

### FML asks about missing block or item IDs

**Cause:** the set of mods changed (update, restore, added or removed mod), and the world refers to IDs that no longer exist. FML waits for a confirmation before it loads the world.

**What gtnh does automatically:** after `gtnh update`, every intermediate update step and `gtnh backup restore`, gtnh creates `/opt/gtnh/state/confirm-once`. The next start adds `-Dfml.queryResult=confirm`, which accepts the changes, and then deletes the file. This matches the GTNH wiki's update procedure.

**After your own mod changes,** request the same for one start:

```bash
touch /opt/gtnh/state/confirm-once
gtnh restart
```

To always auto-confirm, set `gtnh set FML_AUTO_CONFIRM yes`. This is not recommended: removing a mod by mistake then silently deletes its blocks and items from the world. Make a backup (`gtnh backup`) before you confirm.

### Out of memory, or the heap is wrong

`HEAP=auto` is computed on every start from the container's RAM (see *Performance* in the README). `gtnh status` and `gtnh jvm` show the heap in use.

| Symptom | Cause | Fix |
|---|---|---|
| `gtnh doctor`: `Heap … leaves too little RAM for the system` | Heap + ~1.5 GB is more than the container has. The kernel may kill Java (`systemctl status gtnh` shows signal KILL). | Give the container more RAM on the Proxmox host, or lower `HEAP` (`gtnh set HEAP 8G`), or go back to `gtnh set HEAP auto`. |
| `gtnh doctor`: `GTNH recommends at least 6 GB of heap` | The container is too small for GTNH. | 12 GB of container RAM is the installer default. Add RAM, keep `HEAP=auto`. |
| `gtnh set HEAP …` fails: `more than this machine can give` | gtnh refuses a heap larger than RAM minus 1 GB. | Pick a smaller value or add RAM first. |
| `java.lang.OutOfMemoryError` in `gtnh logs` or a crash report | The heap is too small for the world and players. | Add RAM to the container (with `HEAP=auto` the heap follows), or set `HEAP` higher. |
| Lag spikes, `gtnh doctor`: `Swap used: … the server may stutter` | The container, or the host, is swapping. | Do not give the container more RAM than the host has free. Lower `HEAP` or add RAM. |

Heap and JVM changes take effect after `gtnh restart`.

### Web panel: cannot log in

| Symptom | Cause | Fix |
|---|---|---|
| Lost the setup code (new install) | The code opens the first-setup wizard once. | `gtnh setup code` prints a new one, until the admin account exists. |
| Lost the admin password | Panel accounts live in `/etc/gtnh/web/users.json`. | `gtnh web user passwd <login>`. Older installs also have `/root/gtnh-web.creds`. |
| Forgot a password | — | `gtnh web user passwd <login>` prints a new random password. Use `--password-stdin` to set your own. |
| `too many attempts — try again in N s` | Lockout after 5 failed logins for one account or 10 from one IP. Each further failure doubles the wait, up to 15 minutes. | Wait, or `systemctl restart gtnh-web` (the counters are kept in memory). A successful login also clears them. |
| Wrong username or password, but the password is right | The account is disabled. | `gtnh web users` to check, `gtnh web user enable <login>`. |
| No accounts at all | `users.json` is empty or missing. | `gtnh web user add <login> --role admin`. |
| Panel not reachable | The service is off, or it listens on another address or port. | `gtnh web` shows state and URL. `gtnh web enable`. Check `WEB_BIND` and `WEB_PORT` in `/etc/gtnh/gtnh.conf`. |
| Logged out after a password or role change | Expected: these changes end the account's sessions. | Log in again. |

### Web panel behind Nginx Proxy Manager (or another reverse proxy)

| Symptom | Cause | Fix |
|---|---|---|
| The audit log shows the proxy's IP for every user. One user's failed logins lock out everybody. | The panel does not trust the proxy, so it ignores `X-Forwarded-For`. | `gtnh set WEB_TRUST_PROXY yes`, `gtnh set WEB_PROXY_FROM "<proxy IP>"`, `systemctl restart gtnh-web`. |
| `WEB_TRUST_PROXY=yes`, but still the proxy's IP | `WEB_PROXY_FROM` is empty or has the wrong address. An empty list trusts nobody. | Set the address the proxy connects *from* (as the panel sees it). Separate several with spaces. |
| The session cookie has no `Secure` flag | The proxy is not trusted, or it does not send `X-Forwarded-Proto: https`. | Trust the proxy as above. NPM sends the header with SSL enabled. |
| Uploads of large mods fail, or long operations (update, backup) cut off | Proxy limits. | In NPM, *Advanced*: `client_max_body_size 512m; proxy_read_timeout 600s; proxy_send_timeout 600s;` |
| Players' launchers cannot download the client pack | Only part of the site is forwarded. | Forward the whole host, including `/client/` and `/prism/`, not only `/api/`. |
| Proxy gets "connection refused" after `WEB_BIND=127.0.0.1` | The panel now listens only on localhost, which works only when the proxy runs in the same container. | Set `WEB_BIND` back to `0.0.0.0` and restrict port 8080 with the Proxmox firewall instead. |

The full setup is in the README, section *HTTPS via a reverse proxy*.

### "Permission denied" on configs in the panel

**Cause:** the panel runs as `gtnh-web` and edits `server/` through the shared group `gtnh`. Some mods create owner-only files. For example, spark writes `config.json` with mode 0600.

**Fix:** this is repaired automatically. After every server start, once the server reports ready, gtnh makes the files in `server/config/` and `server/serverutilities/` group-writable. `gtnh rebuild` resets permissions on all of `server/` and `overlay/`. If you need to edit the file before the next start:

```bash
chmod g+rw /opt/gtnh/server/config/<file>
```

### `gtnh self-update` fails

| Message | Cause | Fix |
|---|---|---|
| `No release public key (SIGN_PUBKEY in /etc/gtnh/gtnh.conf). Unsigned channel: gtnh self-update --channel main` | The installed `gtnh` still has the `CHANGE_ME` placeholder instead of a minisign public key, so it cannot verify releases. | Use `gtnh self-update --channel main` (unsigned, from the main branch), or put the project's public key in `/etc/gtnh/gtnh.conf` as `SIGN_PUBKEY="RW…"`. |
| `No stable release yet? Pre-releases install with: gtnh self-update --version X`, then `Failed to download SHA256SUMS` | The stable channel installs the latest **non-pre-release**. Release candidates (`-rc.1`, `-beta.1`) are pre-releases on GitHub. | Name the version: `gtnh self-update --version 1.0.0-rc.1`. |
| `Release repository unknown — set GTNH_REPO=owner/name` | `REPO_RAW` does not point at a GitHub repository. | Add `GTNH_REPO=owner/name` to `/etc/gtnh/gtnh.conf`. |
| `Release X is older than the installed Y — skipping` | The latest release is older than what you run (for example after a `--channel main` install). | Wait for a newer release, or install that version on purpose: `gtnh self-update --version X --force`. |
| `INVALID release SIGNATURE — nothing was installed.` | The signature does not match the built-in key. | Do not work around it. Report it (see [SECURITY.md](../SECURITY.md)). |
| `minisign is missing (apt install minisign).` | Automatic install of minisign failed. | `apt install minisign`. |

To make the unsigned channel the default (development only), add `UPDATE_CHANNEL=main` to `/etc/gtnh/gtnh.conf`.

### Restore and rollback

| Situation | Command |
|---|---|
| Undo the last GTNH update, including the world | `gtnh rollback` |
| `No previous version to restore.` | Only the latest update can be rolled back. Use `gtnh backup restore`. |
| `No pre-update backup for version X` | The `update` backup was pruned (only `BACKUP_KEEP_UPDATE`, default 3, are kept). Pick another backup from `gtnh backup list`. |
| Restore a specific backup | `gtnh backup restore <file>` or `gtnh backup restore latest` |
| Lost the container; restore your mods and configs too | `gtnh backup restore <file> --overlay` (the current overlay is moved to `overlay.pre-restore-*`) |
| `This backup has no overlay` | The backup was made by a version that did not include `overlay/`. Restore without `--overlay`. |

A restore downloads the pack version recorded in the backup if needed, warns players and stops the server, moves the current `server/` to `/opt/gtnh/server.pre-restore-<date>`, rebuilds the instance, extracts the backup and auto-confirms FML ID changes on the next start. It starts the server again if it was running.

The moved-aside directories are the only copy of the replaced world. `gtnh cleanup` asks before deleting each one. `gtnh -y cleanup` deletes them without asking.

To roll back a whole container instead, use a Proxmox snapshot or backup of the CT.
