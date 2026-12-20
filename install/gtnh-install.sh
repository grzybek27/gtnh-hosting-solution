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

# Web dashboard (Python stdlib only: src/gtnh-web + .html; runs as gtnh-web, root actions via src/gtnh-priv) — optional, never fatal
msg_info "Installing web dashboard"
if $STD /opt/gtnh/bin/gtnh _web-fetch "$GTNH_REPO_RAW" && $STD /opt/gtnh/bin/gtnh _web-setup && $STD /opt/gtnh/bin/gtnh web enable; then
  msg_ok "Installed web dashboard on port 8080 (login: /root/gtnh-web.creds)"
else
  msg_warn "Web dashboard skipped (download or validation failed) — retry later: gtnh self-update && gtnh web enable"
fi

msg_info "Installing GT New Horizons server + Java (Patience)"
# Unattended options (all optional): GTNH_VERSION, GTNH_SERVER_PORT,
# GTNH_ACCEPT_EULA=yes|no, GTNH_START=yes|no, GTNH_BACKUP_TIMER=yes|no
$STD /opt/gtnh/bin/gtnh update ${GTNH_VERSION:+"$GTNH_VERSION"} --yes --no-start
msg_ok "Installed GT New Horizons $(cat /opt/gtnh/state/version)"
if [[ ${GTNH_SERVER_PORT:-} =~ ^[0-9]+$ ]]; then
  $STD /opt/gtnh/bin/gtnh prop set server-port "$GTNH_SERVER_PORT"
  msg_ok "Server port ${GTNH_SERVER_PORT}"
fi
if [[ ${GTNH_BACKUP_TIMER:-no} == yes ]]; then
  $STD /opt/gtnh/bin/gtnh schedule backup daily
  msg_ok "Enabled daily full backups (gtnh-backup.timer)"
fi

mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\nSystemMaxUse=500M\n' >/etc/systemd/journald.conf.d/gtnh.conf
$STD systemctl restart systemd-journald

case ${GTNH_ACCEPT_EULA:-} in
  yes) prompt=y ;;
  no) prompt=n ;;
  *)
    echo -e "${TAB3}Minecraft EULA: https://aka.ms/MinecraftEULA"
    [[ -t 0 ]] || msg_warn "No terminal to ask about the EULA: for an unattended install set GTNH_ACCEPT_EULA=yes"
    read -r -p "${TAB3}Do you accept the Minecraft EULA? <y/N> " prompt || prompt="n" ;;
esac
if [[ "${prompt,,}" =~ ^(y|yes)$ ]]; then
  /opt/gtnh/bin/gtnh eula accept >/dev/null
  if [[ ${GTNH_START:-yes} == yes ]]; then
    msg_info "Starting GTNH server (first start generates the world)"
    systemctl start --no-block gtnh
    msg_ok "Started GTNH server"
  else
    msg_ok "EULA accepted — server not started (gtnh start)"
  fi
else
  msg_warn "EULA not accepted — server not started. Accept later with: gtnh eula accept && gtnh start"
fi

motd_ssh
customize
cleanup_lxc
