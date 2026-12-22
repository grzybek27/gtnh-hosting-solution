🇬🇧 English | 🇵🇱 [Polski](README.pl.md)

# GTNH on Proxmox — a GregTech: New Horizons server in an LXC container

An installer in the style of [Proxmox VE Helper Scripts](https://community-scripts.github.io/ProxmoxVE/), plus a `gtnh` tool for managing the server: one-command updates, mods and configs that survive updates, backups, and a tuned JVM.

**[▶ Try the live demo of the web panel](https://grzybek27.github.io/gtnh-hosting-solution/demo/)**: it runs in your browser with fake data, nothing to install.

## Installation

On the Proxmox host, as root:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/grzybek27/gtnh-hosting-solution/main/ct/gtnh.sh)"
```

The scripts are built on the [community-scripts](https://github.com/community-scripts/ProxmoxVE) engine (`build.func` from `community-scripts/core`), so they look and behave like any other helper script: the *Default / Advanced / User Defaults* menu, storage, network and container ID selection, saved defaults, and unattended mode.

The script creates an unprivileged Debian 13 container with the `gtnh` manager, the systemd services and the web panel. At the end it prints the panel address and a one-time **setup code**.

Open the panel and enter the code to start the **first-setup wizard**. It cannot be skipped, and the server does not start until it is finished. The wizard steps through:

- your admin account;
- the Minecraft EULA;
- the GTNH version (stable, or betas on request);
- RAM;
- server name, MOTD, player limit, game mode and port;
- the world: seed and world type, or an import of an existing world, of any size;
- whitelist and operators;
- the public address;
- backups, automatic updates and RCON.

Then it downloads the pack, installs Eclipse Temurin (the newest LTS the pack supports; for 2.9.x that is Java 25) and starts the server. Lost the code? `gtnh setup code` inside the container prints a new one.

- **Defaults:** 4 cores, 12 GB RAM, 40 GB disk, DHCP, tags `gaming;minecraft`.
- **No prompts** (e.g. from automation): `mode=default var_ctid=130 var_container_storage=STORAGE var_ram=16384 bash ct/gtnh.sh`. The server is then set up in the panel wizard.
- **Updating:** inside the container, the `update` command (community-scripts standard) runs `gtnh self-update`, `gtnh update` and `gtnh java update`.

After installation: `pct enter <CTID>`, then `gtnh`, which opens the menu.

> GTNH ships with the whitelist enabled: `gtnh cmd whitelist add <nick>`.

The engine fetches `install/gtnh-install.sh` and `src/` from the URL in `COMMUNITY_SCRIPTS_URL`. `ct/gtnh.sh` points it at this repository by default.

## Screenshots

| Overview | Console |
|---|---|
| ![Overview](docs/img/overview.png) | ![Console](docs/img/console.png) |
| **Mods & configs** | **Client pack** |
| ![Mods & configs](docs/img/mods.png) | ![Client pack](docs/img/client-pack.png) |
| **Updates** | **Backups** |
| ![Updates](docs/img/updates.png) | ![Backups](docs/img/backups.png) |

**On a phone**: every page works at 360 px and the panel installs as an app (PWA).

![Panel on a phone: overview, console and menu](docs/img/mobile.png)

More in [docs/img](docs/img): configuration, files, system, users and the login page.

## How it works

```
/opt/gtnh/
├── releases/<version>/  untouched GTNH server pack (read-only)
├── overlay/             ← YOUR changes, applied on every rebuild
│   ├── mods/              extra mods (.jar)
│   ├── mods-disabled.txt  pack mods to disable (glob patterns)
│   ├── config/            files that override config/ (whole file)
│   ├── config-set.txt     individual keys: file|key|value
│   └── root/              files for the server root (e.g. server-icon.png)
├── server/              the running server: world, players, configs
├── java/<N>/            Temurin JRE per major version
├── backups/             .tar.zst backups
└── state/               version, list of managed files, config baseline
```

**Building the instance** (`gtnh update` / `gtnh rebuild`) follows the official GTNH update procedure:

1. Removes everything in `server/` that previously came from the pack (`config`, `mods`, `libraries`, `journeymap`, jars, start scripts…).
2. Copies in the fresh pack. Player files (`server.properties`, `ops.json`, `whitelist.json`, `serverutilities/`…) are only created if they don't exist yet.
3. Applies the overlay in this order: disabled mods → extra mods → `config/` → `root/` → `config-set.txt` → hooks (root-only, from `/etc/gtnh/hooks/post-build.d`).
4. Keeps `config/JourneyMapServer` (required by the GTNH wiki).

The world and player data are never overwritten.

## Day-to-day management

| Command | What it does |
|---|---|
| `gtnh` | interactive menu |
| `gtnh status` / `gtnh doctor` | server status / diagnostics (RAM, CPU, THP, disk, swap) |
| `gtnh start` / `stop` / `restart` | stop and restart warn players with a countdown (`--now` skips the countdown) |
| `gtnh console` | live server console |
| `gtnh cmd <command>` | a single command with its response, e.g. `gtnh cmd list` |
| `gtnh logs -f` | live logs |

## Web panel

The installer enables a panel at `http://<container-ip>:8080`. On a new installation it opens with the first-setup wizard, where you create the admin account with the setup code from the installer (`gtnh setup code` prints a new one). The panel is available in Polish and English (switch in the sidebar). It includes:

- **overview:** server status, TPS and tick time (also per dimension), players, Java CPU and memory, charts for the last hour,
- **console:** live log with a filter, and sending commands (responses come over RCON, which the panel enables with one click),
- **files:** a browser for `server/` and `overlay/` with an editor, upload and download,
- **players:** online list and whitelist,
- **configuration:** `server.properties`, Java and JVM arguments (from the GTNH pack, tuned by gtnh, or manual), RCON, panel settings,
- **mods and configs:** disabling pack mods, manual mods and manual configs that survive updates,
- **backups:** ServerUtilities world backups (restore, download, settings), scheduled restart, and full gtnh backups,
- **system:** updates, rebuild, diagnostics,
- **users and audit log** (admin only).

Each account has one of three roles, checked by the server on every request:

| Role | Can |
|---|---|
| `viewer` | view status, charts, console, and the player, mod and backup lists |
| `operator` | everything a viewer can, plus send commands, start, stop and restart the server, manage the whitelist, kick players, make a backup |
| `admin` | everything: files, configuration, mods, updates, backup restores, accounts |

```bash
gtnh web                                   # address, number of accounts
gtnh web users                             # list accounts
gtnh web user add ania --role operator     # new account, prints a random password
gtnh web user passwd ania                  # new random password (or --password-stdin)
gtnh web user role ania admin
gtnh web user disable | enable | del ania
gtnh web disable | enable
gtnh set WEB_PORT 8081 && systemctl restart gtnh-web
```

Passwords are stored only as PBKDF2 hashes in `/etc/gtnh/web/users.json`. After several failed attempts, login is locked out for increasingly longer periods. Changing a password or role, or disabling an account, immediately logs out its sessions. Every change made in the panel is recorded in the audit log (`journalctl -u gtnh-web | grep audit`).

The panel runs as a separate `gtnh-web` user, not as root. Operations that need root (start, update, restore…) go through `gtnh-priv`, which accepts only a fixed list of commands.

The panel uses plain HTTP. Do not expose it to the internet: use it on your LAN, or through a VPN or an HTTPS reverse proxy.

### HTTPS via a reverse proxy (e.g. Nginx Proxy Manager)

The proxy handles certificates, and the panel stays on HTTP on the internal network.

1. In NPM, add a *Proxy Host*:
   - Forward: `http://<GTNH container IP>:8080`;
   - enable *Block Common Exploits* (WebSockets are not needed);
   - on the SSL tab, set a Let's Encrypt certificate and enable *Force SSL* and *HTTP/2*.
2. On the *Advanced* tab, raise the upload size limit (mods, server files) and the response timeout for long operations:
   ```nginx
   client_max_body_size 512m;
   proxy_read_timeout 600s;
   proxy_send_timeout 600s;
   ```
3. In the GTNH container, make the panel trust only the proxy's address. This way the audit log and the login lockout see the real client IPs, and the session cookie gets the `Secure` flag:
   ```bash
   gtnh set WEB_TRUST_PROXY yes
   gtnh set WEB_PROXY_FROM "192.168.8.104"   # IP of the NPM container; separate multiple addresses with spaces
   systemctl restart gtnh-web
   ```
4. Optionally, block direct access: use the Proxmox firewall on the GTNH container so port 8080 is open only to the proxy's IP. (`gtnh set WEB_BIND 127.0.0.1` works only when the proxy runs inside the same container: each LXC has its own network.)

The same two settings are in the panel under **Configuration → Panel** (they take effect at once, without a restart). When the panel sees requests from a proxy it does not trust, it shows the admin a warning with a **Trust this proxy** button that adds that proxy's address.

Without `WEB_TRUST_PROXY=yes` the panel ignores `X-Forwarded-*` headers, so nobody can spoof a different IP address.

Forward the whole host, not only `/api/`. Players' launchers download the client pack from `/client/` and `/prism/`. If you turn on public pack download, set `WEB_TRUST_PROXY=yes` so the rate limit counts real player IPs instead of the proxy's.

### Client pack for players (Prism Launcher)

The **Client pack** page in the panel builds a Prism Launcher instance for your players. It contains:
- the official GTNH client in the same version as the server;
- your client-only additions: mods, configs, resource packs and shaders.

Additions live in `overlay/client/` and never reach the server. Server mods (`overlay/mods`) never go into the client pack. If a mod is needed on both sides, upload it on both pages. A client mod with the same name as one in the official pack replaces it, e.g. JourneyMap *unlimited* instead of *fairplay*.

How players get it:
1. Download the small instance zip from the panel and import it once in Prism (*Add Instance → Import*).
2. On every launch, Prism syncs the mods with the panel through [packwiz](https://packwiz.infra.link/). Added, removed and replaced mods, and GTNH updates, arrive by themselves. Players' own `options.txt` and server list are kept.
3. A new import is needed only when the panel says the instance base changed. This is rare.

Access:
- logged-in panel users can always download the pack;
- a token link works without login and can be revoked;
- an optional switch adds a **Download** button to the login page, so anyone who can open the panel can download the pack.

Set *Public panel address* to the URL players use (for example `https://mc.example.com`). It goes into every link and into their instance. If you leave it empty, the panel uses the address you opened it with; behind a trusted reverse proxy (`WEB_TRUST_PROXY=yes`) that is the proxy's `https://` address, never the container IP. The server address in the instance is the bare domain without a port when the address is HTTPS or the game uses port 25565, so a DNS SRV record can point players to the right port.

**Rebuilt automatically:** after a GTNH update (manual or automatic), the panel rebuilds the client pack in the background, so players get the matching client on their next launch. You can turn this off on the **Updates** page. Changes to client mods and configs still wait for *Build now*, so the pack is not rebuilt after every upload. A failed automatic build is not retried until the next version or a manual build.

Before you turn on public download, check the licences of the mods you add: some authors do not allow redistribution.

### Panel security

- The panel runs as the unprivileged user `gtnh-web` (group `gtnh`) in a systemd sandbox.
- Operations that need root (start/stop, updates, backups, settings) go through `sudo /opt/gtnh/bin/gtnh-priv`. This script lets through only a fixed list of commands and validates every argument.
- Every call (including rejected ones) is logged: `journalctl -t gtnh-priv`.

## Updates

```bash
gtnh check          # is a newer version of GTNH / Java / gtnh available
gtnh update --dry-run   # update plan: what will change and what needs attention (changes nothing)
gtnh update         # latest stable (or: gtnh update 2.9.3 | URL | file.zip)
gtnh update --reinstall   # install the current version again (e.g. after a blocked automatic update)
gtnh rollback       # go back to the previous version, including the pre-update world
gtnh java update    # update Java (security fixes)
gtnh self-update    # update the tool itself
```

`gtnh update` does the following, in order:

1. Downloads the pack and verifies the archive. The server keeps running for now.
2. Shows the **update plan** and only then asks for confirmation (`--dry-run` stops here):
   - mods added and removed in the pack, and the number of updated ones; the full list goes to `/opt/gtnh/state/update-plan-*.txt`;
   - your mods in `overlay/mods` that the new pack now ships itself (two versions of the same mod end in a crash);
   - patterns in `mods-disabled.txt` that no longer match any mod;
   - files in `overlay/config` that the pack changed or removed (your copy would override the new settings);
   - keys in `config-set.txt` that no longer exist;
   - Java version change, new mods from the pack changelog, and disk space.
3. Detects configs edited by hand since the last start and offers to save them to the overlay.
4. Warns players and stops the server.
5. Makes a backup.
6. Builds the new version.
7. Runs the first start with `-Dfml.queryResult=confirm`, which automatically accepts block ID changes (as the GTNH wiki recommends).

**Skipping major versions** (e.g. 2.7 → 2.9): GTNH does not support skipping versions, because each one migrates the world. `gtnh update` finds the last release of every skipped version on its own (here 2.8.4) and steps through them in order. On each intermediate version the server starts once and then stops. The backup is made once, before the first step, so `gtnh rollback` restores the state from before the whole update, even after a failed step. `--no-steps` turns this off.

**Beta channel:** GTNH publishes betas and release candidates of the next version (e.g. `2.9.0-beta-2`, `2.9.0-RC-1`) before the release. `gtnh update beta` installs the newest one: the newest RC, otherwise the newest beta. If there is none, it installs the latest stable release. `gtnh set PACK_CHANNEL beta` makes `gtnh update` and `gtnh check` follow betas permanently; `stable` (the default) never offers them. You can also name one: `gtnh update 2.9.0-RC-1`. Test releases can have bugs. The usual update backup is made first, and `gtnh rollback` brings back the previous version with its world.

**Automatic update (opt-in):** `gtnh schedule update '*-*-* 04:00'` (`off` to stop; any systemd calendar, e.g. `Mon *-*-* 05:00`). On each scheduled run it checks for a new pack and installs it only when all of these hold:
- the new version is in the same version line (2.9.2 → 2.9.3; on the beta channel also 2.9.0-beta-1 → 2.9.0-RC-1). A new version line (2.9 → 2.10) migrates the world, so it only reports it and leaves it to you;
- the server is running.

Players get the usual restart warnings. The update backup is made first. Then the server must report ready within `START_TIMEOUT`. If it does not, the update is rolled back to that backup and the server is started on the old version. That version is not tried again until you update by hand. A download error is simply retried on the next scheduled run. Results: `journalctl -u gtnh-update`. Scheduled backups and restarts wait for a running update.

**Downgrades are blocked** when a world exists: a world saved by a newer pack usually cannot be loaded by an older one (block/item ID maps), and FML may declare it "utterly corrupted". Use `gtnh rollback`, which restores the world from before the update. `--force` overrides the block; the web panel can never pass it.

**Reinstall and history:** `gtnh update --reinstall [VERSION]` installs a version again even if it is already installed, and also clears the block left by a failed automatic attempt. It never allows a downgrade. Every update, failed automatic attempt and rollback is recorded in `/opt/gtnh/state/update-history`, with the time, the versions, the result and whether it was manual or automatic. The panel shows this history on the **Updates** page.

### Trial update on a clone

Before a major update you can try it on a copy of the container. On the Proxmox host, run:

```bash
bash misc/gtnh-update-test.sh <CTID> [version] [--keep]
```

The script saves the world, takes a snapshot and a full clone of the container, updates only the clone, and waits until the server starts on the new version. It reports the time taken, TPS and the most frequent errors from the log, then deletes the clone. With `--keep` the clone is kept so you can log in to it. Production keeps running the whole time. Requires snapshot-capable storage (ZFS, LVM-thin, Ceph).

## Mods and configuration

```bash
gtnh mods add https://…/SomeMod-1.0.jar   # add a mod (goes to overlay/mods)
gtnh mods disable 'journeymap*'           # disable a pack mod (case-insensitive)
gtnh mods enable  'journeymap*'
gtnh mods search gregtech
gtnh rebuild                              # apply changes (restarts the server if it is running)

gtnh config set config/GregTech/GregTech.cfg <key> <value>   # a single key, survives updates
gtnh config edit GregTech/GregTech.cfg    # edit the whole file in the overlay
gtnh config changes                       # what you changed since this version started
gtnh config capture --all                 # save those changes to the overlay
gtnh config diff GregTech/GregTech.cfg    # diff against the pack
gtnh prop set view-distance 10            # server.properties
```

**`config set` or `config edit`?** `config set` changes only the given key, so a new GTNH version can still change the other values in that file. Use this by default. `config edit` freezes the whole file, which is handy for large changes, but then you should review `gtnh config diff` when updating.

Keys are recognized in Forge format (`I:name=`, `B:"name with spaces"=`) and as `key=value`. Change lists (`S:x <…>`) with `config edit`.

## Backups

```bash
gtnh backup                   # back up now (save-off → save-all → tar.zst → save-on)
gtnh backup list
gtnh backup restore latest    # or a file name; the current state goes to server.pre-restore-*
gtnh schedule backup '*-*-* 05:00'    # daily at 5:00, keeps the last 14 (off by default; the setup wizard can turn it on)
gtnh schedule restart '*-*-* 04:30'   # optional daily restart with a warning
gtnh schedule update '*-*-* 04:00'    # optional automatic GTNH update on a schedule, with rollback (see Updates)
```

Backups skip mods and libraries, because they are rebuilt from the pack and the overlay. This keeps backups small and fast. They run at low CPU/IO priority so they don't take resources from the server.

Every backup also carries a copy of `overlay/` (your mods, configs and client pack additions). A normal restore brings back only the world and server files and keeps your current overlay. After losing the container, use `gtnh backup restore FILE --overlay` to bring the overlay back as well (the current one is moved to `overlay.pre-restore-*`).

`BACKUP_HOOK` in the config lets you ship the backup elsewhere, e.g. `gtnh set BACKUP_HOOK 'rclone copy "$1" remote:gtnh/'`.

The GTNH pack includes ServerUtilities, which has its own backups. `gtnh doctor` will tell you whether to turn them off to avoid writing to disk twice.

## Performance

Defaults:

- **LXC instead of a VM:** no virtualization overhead. Java sees the container's limits.
- **Java:** the newest LTS the pack supports (25), Eclipse Temurin with checksums.
- **Heap (`HEAP=auto`):** container RAM minus headroom for JVM overhead, the OS, backups and the panel (1.5 GB + 1/8 of RAM, or 1/4 of RAM with ZGC), capped at 16 GB. Examples: 8 GB → 5.5 GB, 12 GB → 9 GB (G1), 16 GB → 12 GB (ZGC). `Xms = Xmx`.
- **JVM arguments (`JVM_MODE`):**
  - `pack` (default): exactly the arguments of the GTNH pack's own start script (`java9args.txt`), only the heap comes from `HEAP`. This is what the GTNH developers test.
  - `tuned`: the pack's arguments without its GC flags, plus gtnh's tuning: G1 for Minecraft (Aikar-style flags) below a 12 GB heap, generational ZGC above it (`GC=auto`, or `gtnh set GC zgc|g1|shenandoah`), `AlwaysPreTouch` (only with 16 GB of RAM or more), Compact Object Headers on Java 25+ (roughly 10–20% less heap) and Transparent Huge Pages when the host offers them.
  - `custom`: your own arguments from `overlay/jvm-custom.args`, one per line.
  - Switch with `gtnh set JVM_MODE tuned`. `GC`, `COMPACT_HEADERS` and `HUGEPAGES` only apply in `tuned` mode.
  - **Which one?** Measured on a 12 GB container (GTNH 2.9.3, Java 25, idle): every mode held 20 TPS at about 1.2–1.6 ms per tick. `pack` used 6–7 GB of RAM and had young-GC pauses of about 110 ms; `tuned` (G1) had no young pauses but, with pre-touch, held about 10 GB. Stay on `pack`; switch to `tuned` if you see GC stutter under load and have 2–3 GB of RAM beyond the heap. Use ZGC on 16 GB or more.

`gtnh jvm` shows the full launch command line. Add your own flags with `gtnh set JVM_EXTRA '…'`.

**Tips for the Proxmox host:**

- **Disk:** SSD/NVMe. On ZFS, consider `recordsize=16K` or `32K` for the container's dataset (MC region files).
- **CPU:** clock speed matters more than core count, because the server tick is single-threaded. 4–6 cores is plenty.
- **Memory:** don't give the container more RAM than the host actually has free; swapping on the host kills TPS.
- **World:** pre-generating terrain around spawn significantly reduces lag during exploration.
- **Host shutdown:** the installer sets `startup: down=300` on the container, giving it 5 minutes to save the world when Proxmox restarts before the container is killed.

### Finding lag (spark)

GTNH 2.9.3 and newer ship the spark profiler (sparkNH). The server must be running:

```bash
gtnh profile health        # TPS, tick times, CPU, memory, disk
gtnh profile 120           # profile for 120 s (10–1800, default 60) and print the spark.lucko.me link
gtnh profile 120 --local   # keep the result on the server (server/spark/dumps/*.sparkprofile)
gtnh profile cancel        # stop a running profiler
```

Players can keep playing while it runs. Without `--local`, spark uploads the profile to spark.lucko.me. The link is unlisted, but anyone who has it can open it. A local `.sparkprofile` file can be opened later by uploading it at spark.lucko.me.

## Settings

The file is `/etc/gtnh/gtnh.conf`. Change it with `gtnh set KEY value` or via menu → Settings. The most important keys:

| Key | Default | Description |
|---|---|---|
| `JAVA_VERSION` | `auto` | e.g. `21`, `25` |
| `HEAP` | `auto` | e.g. `10G` |
| `GC` | `auto` | `g1` / `zgc` / `shenandoah` / `pack` |
| `JVM_MODE` | `pack` | `pack` / `tuned` / `custom` (see Performance) |
| `PACK_CHANNEL` | `stable` | `stable` / `beta` (betas and RCs of the next GTNH version) |
| `JVM_EXTRA` | — | extra JVM flags |
| `FML_AUTO_CONFIRM` | `no` | always auto-accept missing block IDs |
| `BACKUP_KEEP` | `14` | how many automatic backups to keep |
| `RESTART_WARN` | `300 60 30 10 5` | warning times (seconds) before a restart |

## Publishing your own copy

The tool downloads its files from a Git repository. After pushing the project to GitHub, run `misc/prepare-publish.sh OWNER/REPO minisign.pub` to replace every `CHANGE_ME` placeholder and embed your signing key. See [RELEASING.md](RELEASING.md).

Testing without GitHub: on the host, in the repository directory, run `python3 -m http.server 8765`, and in a second terminal `COMMUNITY_SCRIPTS_URL=http://<host-ip>:8765 bash ct/gtnh.sh`.

Submitting to community-scripts/ProxmoxVE: remove the `export COMMUNITY_SCRIPTS_URL=…` line from `ct/gtnh.sh` and host `src/gtnh` as a separate project. The installer already has a fallback download from `GTNH_HOME_REPO`.

### Signed releases

`gtnh self-update` installs only signed releases (channel `stable`):

- it downloads `SHA256SUMS` and its minisign signature from the latest GitHub release and checks the signature against `SIGN_PUBKEY`, the public key built into `src/gtnh`;
- every file must match its checksum before anything is replaced;
- an older release is never installed as "latest", so nobody can roll you back to an old, still validly signed version;
- `gtnh self-update --channel main` takes the head of the main branch without a signature (development only). Set `UPDATE_CHANNEL=main` in `/etc/gtnh/gtnh.conf` to make that the default.

One-time setup for the maintainer, on a trusted machine:

```bash
minisign -G -W -p gtnh.pub -s gtnh.key   # -W: no password, so CI can sign
```

1. Paste the second line of `gtnh.pub` into `SIGN_PUBKEY="…"` in `src/gtnh`.
2. Store the full contents of `gtnh.key` as the repository secret `MINISIGN_SECRET_KEY`.
3. Keep an offline copy of `gtnh.key`; never commit it.

To release, set `GTNH_CLI_VERSION` in `src/gtnh`, commit, and push the tag `vX.Y.Z`. [release.yml](.github/workflows/release.yml) checks that the tag matches, runs the tests, signs `SHA256SUMS` and publishes the release. Tags with a suffix (`v1.0.0-beta.1`) become pre-releases, which `self-update` skips.

## Development and testing

Every push and pull request goes through CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)):

- **Lint:** `bash -n`, ShellCheck, panel syntax (Python) and a line-ending check (LF only).
- **Bash tests** ([tests/bats](tests/bats)):
  - `gtnh` logic: heap/GC/Java selection, pack detection, `config-set`, the config change filter, safe writes to `gtnh.conf`, data masking in `support-bundle`, JVM arguments from the pack;
  - the `gtnh-priv` whitelist: every allowed call goes through, and every disallowed one is refused.
- **Panel tests** (`tests/python`) on Python 3.11 (Debian 12) and 3.13 (Debian 13).

To run them locally (Debian/Ubuntu: `apt install shellcheck bats python3 make`):

```bash
make          # lint + all tests
make test     # tests only
```

Once a week, the [canary](.github/workflows/canary.yml) checks external dependencies:

- whether the GTNH download page still offers the server pack;
- whether the Adoptium API returns Java with checksums;
- whether the community-scripts engine still has the functions the installer uses.

If something changes, the canary opens an issue before the problem reaches new users.

## License / EULA

The project's code is licensed under [MIT](LICENSE). Running the server requires accepting the [Minecraft EULA](https://aka.ms/MinecraftEULA). This project is not affiliated with the GT New Horizons team.
