#!/usr/bin/env bash

# Copyright (c) 2021-2026 community-scripts ORG
# Author: grzybek27
# License: MIT | https://github.com/community-scripts/ProxmoxVE/raw/main/LICENSE
# Source: https://www.gtnewhorizons.com/

source /dev/stdin <<<"$FUNCTIONS_FILE_PATH"
color
verb_ip6
catch_errors
setting_up_container
network_check
update_os

msg_info "Installing Dependencies"
$STD apt install -y \
  jq \
  unzip \
  zstd \
  whiptail \
  nano \
  python3 \
  sudo
msg_ok "Installed Dependencies"

# The gtnh manager is a single bash script. It is taken from the repo this
# installer came from (fork / local mirror), falling back to its home repo.
msg_info "Installing gtnh manager"
GTNH_HOME_REPO="https://raw.githubusercontent.com/grzybek27/gtnh-hosting-solution/main"
for GTNH_REPO_RAW in "${GTNH_LOCAL_SRC:+file://$GTNH_LOCAL_SRC}" "${COMMUNITY_SCRIPTS_URL:-}" "$GTNH_HOME_REPO"; do
  [[ -n "$GTNH_REPO_RAW" ]] || continue
  curl -fsSL "${GTNH_REPO_RAW}/src/gtnh" -o /tmp/gtnh 2>/dev/null && bash -n /tmp/gtnh && break
  rm -f /tmp/gtnh
done
[[ -f /tmp/gtnh ]] || {
  msg_error "Could not download src/gtnh"
  exit 1
}
# self-update must point at a remote repo, never at the temporary local copy
# REPO_RAW (self-update --channel main) follows the branch, not the pinned commit
GTNH_UPDATE_URL="${GTNH_REPO_MAIN:-$GTNH_REPO_RAW}"; [[ $GTNH_UPDATE_URL == file://* ]] && GTNH_UPDATE_URL="${COMMUNITY_SCRIPTS_URL:-$GTNH_HOME_REPO}"
$STD env INIT_REPO_RAW="$GTNH_UPDATE_URL" bash /tmp/gtnh _setup
rm -f /tmp/gtnh
msg_ok "Installed gtnh manager $(/opt/gtnh/bin/gtnh version)"

# Web dashboard (Python stdlib only: src/gtnh-web + .html; runs as gtnh-web, root actions via src/gtnh-priv).
# The first-setup wizard in the panel installs the chosen GTNH version, so the panel is required.
msg_info "Installing web dashboard"
if ! { $STD /opt/gtnh/bin/gtnh _web-fetch "$GTNH_REPO_RAW" && $STD /opt/gtnh/bin/gtnh _web-setup; }; then
  msg_error "Could not install the web dashboard (download or validation failed)"
  exit 1
fi
# First setup: no admin account and no server yet; a one-time code opens the wizard.
$STD /opt/gtnh/bin/gtnh setup begin
$STD /opt/gtnh/bin/gtnh web enable
msg_ok "Installed web dashboard on port 8080"

mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\nSystemMaxUse=500M\n' >/etc/systemd/journald.conf.d/gtnh.conf
$STD systemctl restart systemd-journald

# The server itself (GTNH version, Java, EULA, world, first start) is set up by
# the first-setup wizard in the web panel.
GTNH_SETUP_URL=$(sed -n 1p /root/gtnh-setup.txt)
GTNH_SETUP_CODE=$(sed -n 2p /root/gtnh-setup.txt)
echo -e "${TAB3}First setup: open ${GTNH_SETUP_URL} and enter the setup code ${GTNH_SETUP_CODE}"
echo -e "${TAB3}(lost it? run: gtnh setup code)"

motd_ssh
customize
cleanup_lxc
