# Contributing

Thanks for helping. This file covers how to build, test and submit changes. For how the pieces fit together, read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) first.

## Repository layout

| Path | What it is |
|---|---|
| `src/gtnh` | the management tool (bash), installed as `/opt/gtnh/bin/gtnh` |
| `src/gtnh-priv` | the only privileged entry point of the web panel (bash, run through sudo) |
| `src/gtnh-web`, `src/gtnh-web.html` | the web panel: Python standard library only, plus a single-page UI |
| `ct/gtnh.sh`, `install/gtnh-install.sh` | installer in community-scripts style |
| `misc/` | standalone installer fallback, update test on a clone, publish helper |
| `tools/` | one-off migration helpers |
| `tests/bats/` | bash tests (`gtnh`, `gtnh-priv`, update logic, i18n) |
| `tests/python/` | panel tests (`unittest`) |

## Running the checks

You need `bash`, `make`, `shellcheck`, `bats` and `python3` (Debian/Ubuntu: `apt install shellcheck bats python3 make`).

```bash
make lint test     # what CI runs
make test          # tests only (test-bash + test-python)
make test-bash     # bats tests/bats
make test-python   # python3 -m unittest discover -s tests/python -v
```

`make lint` does the following:

- `bash -n` on every shell file listed in `SHELL_FILES` in the `Makefile`;
- ShellCheck at two levels:
  - `-S warning` for `src/gtnh`, `src/gtnh-priv`, `misc/gtnh-standalone.sh`, `misc/gtnh-update-test.sh`, `misc/prepare-publish.sh`;
  - `-S error` for `ct/gtnh.sh`, `install/gtnh-install.sh`, `misc/install-shim.func`, `tools/migrate-discopanel.sh`. These run inside the community-scripts engine, whose variables ShellCheck cannot see;
- a Python syntax check of `src/gtnh-web`;
- a check that no tracked file contains CRLF line endings.

A new shell file must be added to `SHELL_FILES` in both the `Makefile` and `.github/workflows/ci.yml`. Fix ShellCheck findings rather than silencing them. If a `# shellcheck disable=` is really needed, add a short reason on the same line, as the existing ones do.

The bats tests source `src/gtnh` (it runs `main` only when executed) and stub `need_root`, systemd and network calls. Nothing in the test suite needs root, systemd or network access. Keep it that way.

Panel tests must pass on Python 3.11 (Debian 12) and 3.13 (Debian 13). The panel must not depend on anything outside the standard library.

## Line endings: LF only

Every file uses LF. `.gitattributes` enforces it on checkout, and `make lint` and CI fail on any CR character. On Windows, check that your editor does not save CRLF:

```bash
git ls-files -z | xargs -0 grep -lI $'\r'    # must print nothing
```

## Messages and translations (i18n)

`src/gtnh` prints English by default and Polish with `GTNH_LANG=pl` (or `auto` with a Polish locale). The rules:

- Every user-facing message goes through `_t` with a **literal** English printf format as the first argument:
  ```bash
  ok "$(_t 'Backup ready: %s' "$size")"
  die "$(_t 'Backup not found: %s' "$1")"
  ```
- Use single quotes. A double-quoted format must not contain `$`, a backtick or `\`.
- Only `%s`, `%d` and `%%` are allowed.
- Every format needs a matching entry in `PL_MSG` at the bottom of `src/gtnh`, with the same `%s`/`%d` sequence:
  ```bash
  PL_MSG+=(
    ["Backup ready: %s"]="Backup gotowy: %s"
  )
  ```
- When you change or remove a message, update or remove its `PL_MSG` entry too.

`tests/bats/i18n.bats` enforces all of this. It fails on a `_t` call without a literal format, a format without a translation, an unused translation, or a pair whose conversions differ.

The `gtnh help` text is two separate heredocs in `cmd_help`, one per language. Change both.

## Documentation

- `README.md` (English) and `README.pl.md` (Polish) are kept in sync, section by section. Update them together in the same pull request.
- User-visible changes go under `## [Unreleased]` in `CHANGELOG.md`.
- Before you document a command or option, check it against `src/gtnh` (`cmd_help` and the `cmd_*` functions). Do not document flags that do not exist.

## Testing on a real Proxmox host

The unit tests cannot cover systemd, LXC, Java or the GTNH pack. For anything that touches installation, start/stop, updates, backups or the panel, also test on a real host, in a **throw-away container**, never on a server people play on.

1. Serve your working copy from the host:
   ```bash
   python3 -m http.server 8765                  # in the repository directory
   ```
2. In a second terminal, install a test container from it:
   ```bash
   COMMUNITY_SCRIPTS_URL=http://<host-ip>:8765 bash ct/gtnh.sh
   ```
   For unattended runs, see the `mode=default var_ctid=…` example in the README.
3. Exercise what you changed (`gtnh status`, `gtnh doctor`, `gtnh update --dry-run`, a backup and restore, the panel…).
4. Destroy the container when you are done: `pct stop <CTID> && pct destroy <CTID>`.

To test a GTNH update against a copy of a real world without touching it, use the clone script on the host:

```bash
bash misc/gtnh-update-test.sh <CTID> [version] [--keep]
```

It saves the world, snapshots and clones the container, updates only the clone and reports the result. It needs snapshot-capable storage (ZFS, LVM-thin, Ceph).

## Pull request checklist

- [ ] `make lint test` passes locally.
- [ ] New or changed behaviour has a bats or Python test where practical.
- [ ] Every new message in `src/gtnh` uses `_t '…'` and has a `PL_MSG` entry.
- [ ] Both help heredocs in `cmd_help` are updated if commands or options changed.
- [ ] `README.md` and `README.pl.md` are updated together.
- [ ] `CHANGELOG.md` has an entry under `[Unreleased]`.
- [ ] Panel actions that need root go through `gtnh-priv`, and its whitelist and `tests/bats/gtnh-priv.bats` are updated to match.
- [ ] No CRLF line endings, secrets, keys or personal data (IPs, player names) in the diff.
- [ ] Changes to install, update, backup or the panel were tried in a throw-away container.

Security problems are not reported through pull requests or issues. See [SECURITY.md](SECURITY.md).
