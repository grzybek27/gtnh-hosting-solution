#!/usr/bin/env bash
# Standalone repo: fetch install/ + src/ from this repo, not upstream ProxmoxVE.
# (Drop this line when submitting to community-scripts/ProxmoxVE.)
export COMMUNITY_SCRIPTS_URL="${COMMUNITY_SCRIPTS_URL:-https://raw.githubusercontent.com/grzybek27/gtnh-hosting-solution/main}"
_cs_boot="${COMMUNITY_SCRIPTS_CORE_DIR:-$(dirname "${BASH_SOURCE[0]}")/../../core}/core/build.func"
source "$_cs_boot" 2>/dev/null || source <(curl -fsSL "${COMMUNITY_SCRIPTS_CORE_URL:-https://raw.githubusercontent.com/community-scripts/core/main}/core/build.func")
# Fallback: a failed download sources an empty stream and still "succeeds", so check
# that the engine really loaded. If not, keep working without it.
if ! declare -F build_container >/dev/null; then
  echo "community-scripts engine unavailable — falling back to the standalone installer" >&2
  if [[ -x /opt/gtnh/bin/gtnh ]] && ! command -v pct >/dev/null; then   # `update` inside the container
    /opt/gtnh/bin/gtnh self-update || true
    exec /opt/gtnh/bin/gtnh update
  fi
  _gtnh_fb="$(dirname "${BASH_SOURCE[0]}")/../misc/gtnh-standalone.sh"
  [[ -f $_gtnh_fb ]] && exec bash "$_gtnh_fb" "$@"
  exec bash <(curl -fsSL "${COMMUNITY_SCRIPTS_URL}/misc/gtnh-standalone.sh") "$@"
fi
# Copyright (c) 2021-2026 community-scripts ORG
# Author: grzybek27
# License: MIT | https://github.com/community-scripts/ProxmoxVE/raw/main/LICENSE
# Source: https://www.gtnewhorizons.com/

APP="GTNH"
var_tags="${var_tags:-gaming;minecraft}"
var_cpu="${var_cpu:-4}"
var_ram="${var_ram:-12288}"
var_disk="${var_disk:-40}"
var_os="${var_os:-debian}"
var_version="${var_version:-13}"
var_arm64="${var_arm64:-yes}"
var_unprivileged="${var_unprivileged:-1}"

header_info "$APP"
variables
color
catch_errors

function update_script() {
  header_info
  check_container_storage
  check_container_resources
  if [[ ! -x /opt/gtnh/bin/gtnh ]]; then
    msg_error "No ${APP} Installation Found!"
    exit
  fi

  msg_info "Updating gtnh manager"
  # signed release (stable channel); never block the GTNH update on it
  if $STD /opt/gtnh/bin/gtnh self-update; then
    msg_ok "Updated gtnh manager to $(/opt/gtnh/bin/gtnh version)"
  else
    msg_warn "gtnh manager not updated (run: gtnh self-update)"
  fi

  # gtnh update: download → back up world → warn players → rebuild with your overlay → restart
  /opt/gtnh/bin/gtnh update || msg_warn "GTNH update skipped"
  /opt/gtnh/bin/gtnh java update || msg_warn "Java update skipped"
  exit
}

start
build_container
description

# Host shutdown/reboot: give the server time to save a large world before the CT is killed.
pct set "$CTID" --startup "down=300" >/dev/null 2>&1 || true

msg_ok "Completed successfully!\n"
echo -e "${CREATING}${GN}${APP} setup has been successfully initialized!${CL}"
echo -e "${INFO}${YW}Connect your Minecraft client (GTNH modpack) to:${CL}"
echo -e "${GATEWAY}${BGN}${IP}:${GTNH_SERVER_PORT:-25565}${CL}"
echo -e "${INFO}${YW}The first server start takes 2–5 minutes (watch it with:${CL} ${BGN}gtnh logs -f${YW})${CL}"
echo -e "${INFO}${YW}Web dashboard — login and initial password are in the container: ${BGN}cat ~/gtnh-web.creds${CL}"
echo -e "${GATEWAY}${BGN}http://${IP}:8080${CL}"
echo -e "${INFO}${YW}Manage the server inside the container with:${CL} ${BGN}gtnh${CL}"
echo -e "${INFO}${YW}The whitelist is on by default:${CL} ${BGN}gtnh cmd whitelist add <nick>${CL}"
