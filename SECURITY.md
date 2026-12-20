# Security policy

## Supported versions

Only the latest release receives fixes. Update with `gtnh self-update`.

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Use GitHub's private advisory instead: *Security → Report a vulnerability* on this repository. Include:

- the affected version (`gtnh version`);
- what an attacker can do, and from where (network, web panel role, local user in the container);
- steps to reproduce.

You should get an answer within a week. Fixes are released as a new signed version, and the advisory is published once users can update.

## Security model, in short

- **Web panel:** runs as the unprivileged user `gtnh-web` in a systemd sandbox. Accounts use PBKDF2-SHA256 hashes, roles (viewer / operator / admin), login rate limiting and an audit log. Terminate TLS in a reverse proxy; see the README.
- **Privileged actions:** the panel cannot run arbitrary commands as root. It calls `sudo /opt/gtnh/bin/gtnh-priv`, which accepts only a fixed whitelist of argument shapes and logs every call (`journalctl -t gtnh-priv`). Bugs that let a panel user get past this whitelist are in scope.
- **Group-writable trees:** `overlay/`, `server/`, `state/` and `backups/` are writable by group `gtnh` (the panel and the Minecraft process). When `gtnh` runs as root it does not follow symlinks there, does not run code from there, and checks that paths read from there stay inside the server directory. Post-build hooks are taken only from `/etc/gtnh/hooks/post-build.d` (root-owned). A way for group `gtnh` to get root through these trees is in scope.
- **Updates:** `gtnh self-update` installs only releases whose `SHA256SUMS` is signed with the project's minisign key, and refuses to go back to an older version. GTNH packs and Java are downloaded over HTTPS from their official sources; Java archives are checked against the Adoptium checksums.
- **Out of scope:** the Minecraft server and its mods, and Proxmox itself.
