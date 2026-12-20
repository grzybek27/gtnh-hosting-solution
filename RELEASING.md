# Releasing

## One-time setup

1. Push the project to GitHub.
2. Create the signing key on your own machine. It never goes into the repository.
   ```bash
   minisign -G -W -p minisign.pub -s minisign.key   # -W: no password; CI signs unattended
   ```
3. Add the secret key to the repository: **Settings → Secrets and variables → Actions**.
   - Name: `MINISIGN_SECRET_KEY`
   - Value: the full contents of `minisign.key`
4. Point the project at your repository and embed the public key:
   ```bash
   misc/prepare-publish.sh OWNER/REPO minisign.pub "Your Name"
   ```
   This replaces every `CHANGE_ME` placeholder in `ct/`, `install/`, `misc/`, `src/gtnh` and both READMEs.
5. Commit and push. CI must be green.

Keep `minisign.key` offline and backed up. If you lose it, existing installations cannot verify new releases until their `SIGN_PUBKEY` is changed by hand.

## Every release

1. Set `GTNH_CLI_VERSION` in `src/gtnh` to the new version, for example `0.2.0` or `0.2.0-rc.1`.
2. Move the `[Unreleased]` entries in `CHANGELOG.md` under the new version heading.
3. Update `README.md` and `README.pl.md` together.
4. Run `make lint test`.
5. Tag the release and push the tag:
   ```bash
   git tag v0.2.0 && git push origin v0.2.0
   ```

`release.yml` then does the rest:
- checks that the tag matches `GTNH_CLI_VERSION`;
- runs the tests;
- signs `SHA256SUMS`;
- publishes the GitHub release.

A tag with a suffix such as `-rc.1` becomes a pre-release.

Installed servers pick the release up with `gtnh self-update`, or through `update` in the community-scripts menu. A release older than the installed version is refused unless `--force` is given.

## Before the first public release

- Test a fresh install on a real Proxmox host. Use `ct/gtnh.sh`, and also `misc/gtnh-standalone.sh` as the fallback.
- Test `gtnh self-update` from the previous release to the new one.
- Run `misc/gtnh-update-test.sh <CTID>` against a real world before you announce a GTNH pack update.
