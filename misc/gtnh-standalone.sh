#!/usr/bin/env bash
# =============================================================================
#  GTNH — standalone Proxmox LXC installer (fallback)
#
#  ct/gtnh.sh runs this automatically when the community-scripts engine
#  (community-scripts/core) cannot be loaded. It creates the container with
#  pct directly and runs the same install/gtnh-install.sh, feeding it
#  misc/install-shim.func instead of the engine's install.func.
#
#  Same var_* overrides as community-scripts: var_ctid var_hostname var_cpu
#  var_ram var_disk var_container_storage var_template_storage var_brg var_net
#  var_gateway var_vlan var_unprivileged var_tags.  mode=default skips the prompt.
#  Unattended install: GTNH_VERSION (default latest), GTNH_SERVER_PORT,
#  GTNH_ACCEPT_EULA=yes|no, GTNH_START=yes|no, GTNH_BACKUP_TIMER=yes|no.
# =============================================================================
set -Eeuo pipefail
COMMUNITY_SCRIPTS_URL="${COMMUNITY_SCRIPTS_URL:-https://raw.githubusercontent.com/grzybek27/gtnh-hosting-solution/main}"
# raw.githubusercontent.com caches each file for ~5 minutes, so right after a
# push the files could come from different commits. Pin one commit for this
# install; the installed system keeps following the branch (GTNH_REPO_MAIN).
GTNH_REPO_MAIN=$COMMUNITY_SCRIPTS_URL
if [[ $COMMUNITY_SCRIPTS_URL =~ ^https://raw\.githubusercontent\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/main$ ]]; then
  _gh="${BASH_REMATCH[1]}/${BASH_REMATCH[2]}"
  _sha=$(curl -fsSL -H 'Accept: application/vnd.github.sha' \
    "https://api.github.com/repos/$_gh/commits/main" 2>/dev/null || true)
  if [[ $_sha =~ ^[0-9a-f]{40}$ ]]; then COMMUNITY_SCRIPTS_URL="https://raw.githubusercontent.com/$_gh/$_sha"; fi
fi
# Local checkout only when run as a file (not via bash -c "$(curl …)").
SRC_DIR=""
if [[ -f ${BASH_SOURCE[0]:-} ]]; then SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." 2>/dev/null && pwd || true)"; fi

YW=$'\e[33m' GN=$'\e[32m' RD=$'\e[31m' BD=$'\e[1m' CL=$'\e[0m'
msg_info() { printf ' %s⏳%s  %s\n' "$YW" "$CL" "$*"; }
msg_ok()   { printf ' %s✔%s  %s\n' "$GN" "$CL" "$*"; }
die()      { printf ' %s✘  %s%s\n' "$RD" "$*" "$CL" >&2; exit 1; }

# Fetch a repo file: local checkout first, then COMMUNITY_SCRIPTS_URL.
fetch() {
  if [[ -n $SRC_DIR && -f $SRC_DIR/$1 ]]; then cat "$SRC_DIR/$1"; else curl -fsSL "$COMMUNITY_SCRIPTS_URL/$1"; fi
}

[[ $EUID -eq 0 ]] || die "Run as root on the Proxmox VE host."
command -v pct >/dev/null && command -v pveam >/dev/null || die "This is not a Proxmox VE host."

CTID_CREATED=""
on_error() {
  local rc=$? line=$1
  printf ' %s✘  Failed (exit %s) at line %s: %s%s\n' "$RD" "$rc" "$line" "$BASH_COMMAND" "$CL" >&2
  [[ -n $CTID_CREATED ]] && echo "    Container $CTID_CREATED kept for inspection — remove with: pct destroy $CTID_CREATED --purge" >&2
  exit "$rc"
}
trap 'on_error $LINENO' ERR

ARCH=$(dpkg --print-architecture)
CTID=${var_ctid:-$(pvesh get /cluster/nextid)}
HN=${var_hostname:-gtnh}
CORES=${var_cpu:-4}
RAM=${var_ram:-12288}
DISK=${var_disk:-40}
BRIDGE=${var_brg:-vmbr0}
NET=${var_net:-dhcp}
GATE=${var_gateway:-}
VLAN=${var_vlan:-}
UNPRIV=${var_unprivileged:-1}
# default storage: active rootdir storage with the most free space
STORAGE=${var_container_storage:-$(pvesm status -content rootdir 2>/dev/null | awk 'NR>1 && $3=="active" {print $6, $1}' | sort -rn | awk 'NR==1 {print $2}')}
TSTORAGE=${var_template_storage:-$(pvesm status -content vztmpl 2>/dev/null | awk 'NR>1 && $3=="active" {print $1}' | head -n1)}
[[ -n $STORAGE && -n $TSTORAGE ]] || die "No usable container/template storage found."
pct status "$CTID" >/dev/null 2>&1 && die "Container $CTID already exists."

echo -e "\n ${BD}GT New Horizons — standalone installer${CL} (community-scripts engine unavailable)\n"
printf '   CT %s (%s) · %s cores · %s MiB RAM · %s GB on %s · %s %s\n\n' "$CTID" "$HN" "$CORES" "$RAM" "$DISK" "$STORAGE" "$BRIDGE" "$NET"
if [[ ${mode:-} != default && -t 0 ]]; then
  read -r -p " Create this container? <Y/n> " a
  [[ ${a,,} =~ ^(|y|yes)$ ]] || exit 0
fi

msg_info "Looking up the Debian template"
pveam update >/dev/null 2>&1 || true
TEMPLATE=""
for d in debian-13-standard debian-12-standard; do
  TEMPLATE=$(pveam available --section system 2>/dev/null \
    | awk -v d="$d" -v a="_${ARCH}." '$2 ~ "^"d && index($2, a) {print $2}' | sort -V | tail -n1)
  [[ -n $TEMPLATE ]] && break
done
[[ -n $TEMPLATE ]] || die "No Debian template for $ARCH."
pveam list "$TSTORAGE" 2>/dev/null | grep -q "$TEMPLATE" || pveam download "$TSTORAGE" "$TEMPLATE" >/dev/null
msg_ok "Template $TEMPLATE"

NET0="name=eth0,bridge=$BRIDGE,ip=$NET"
[[ -n $GATE ]] && NET0+=",gw=$GATE"
[[ -n $VLAN ]] && NET0+=",tag=$VLAN"
msg_info "Creating container $CTID"
pct create "$CTID" "$TSTORAGE:vztmpl/$TEMPLATE" \
  --hostname "$HN" --cores "$CORES" --memory "$RAM" --swap 512 \
  --rootfs "$STORAGE:$DISK" --net0 "$NET0" \
  --unprivileged "$UNPRIV" --features nesting=1 --onboot 1 --ostype debian \
  --tags "${var_tags:-gaming;minecraft}" --timezone host --startup "down=300" >/dev/null
CTID_CREATED=$CTID
pct start "$CTID"
msg_ok "Container $CTID created and started"

msg_info "Waiting for the container network"
for _ in $(seq 1 30); do pct exec "$CTID" -- getent hosts deb.debian.org >/dev/null 2>&1 && break; sleep 2; done
pct exec "$CTID" -- getent hosts deb.debian.org >/dev/null 2>&1 || die "Container has no network/DNS."
msg_ok "Container network is up"

tmp=$(mktemp -d)
fetch install/gtnh-install.sh >"$tmp/install.sh" || die "Cannot fetch install/gtnh-install.sh"
fetch misc/install-shim.func >"$tmp/shim.func" || die "Cannot fetch misc/install-shim.func"
pct push "$CTID" "$tmp/install.sh" /root/gtnh-install.sh
pct push "$CTID" "$tmp/shim.func" /root/gtnh-install-shim.func
if [[ -n $SRC_DIR && -f $SRC_DIR/src/gtnh ]]; then   # local checkout: ship the manager too
  pct exec "$CTID" -- mkdir -p /root/gtnh-src/src
  for f in gtnh gtnh-web gtnh-web.html gtnh-priv; do
    [[ -f $SRC_DIR/src/$f ]] && pct push "$CTID" "$SRC_DIR/src/$f" "/root/gtnh-src/src/$f"
  done
fi
rm -rf "$tmp"

# The install script does `source /dev/stdin <<<"$FUNCTIONS_FILE_PATH"`.
pct exec "$CTID" -- env LANG=C.UTF-8 LC_ALL=C.UTF-8 COMMUNITY_SCRIPTS_URL="$COMMUNITY_SCRIPTS_URL" GTNH_REPO_MAIN="$GTNH_REPO_MAIN" \
  GTNH_LOCAL_SRC=/root/gtnh-src GTNH_VERSION="${GTNH_VERSION:-}" GTNH_SERVER_PORT="${GTNH_SERVER_PORT:-}" \
  GTNH_ACCEPT_EULA="${GTNH_ACCEPT_EULA:-}" GTNH_START="${GTNH_START:-}" GTNH_BACKUP_TIMER="${GTNH_BACKUP_TIMER:-}" \
  bash -c 'FUNCTIONS_FILE_PATH="$(cat /root/gtnh-install-shim.func)" bash /root/gtnh-install.sh'
pct exec "$CTID" -- rm -rf /root/gtnh-install.sh /root/gtnh-install-shim.func /root/gtnh-src
CTID_CREATED=""

IP=$(pct exec "$CTID" -- hostname -I 2>/dev/null | awk '{print $1}')
echo
msg_ok "GTNH installed in container $CTID"
G=/opt/gtnh/bin/gtnh   # pct exec has no /usr/local/bin in PATH
case $(pct exec "$CTID" -- systemctl is-active gtnh 2>/dev/null || true) in
  active|activating)
    echo "   The server is starting now; the first start takes 2–5 minutes (watch: pct exec $CTID -- $G logs -f)." ;;
  *)
    if pct exec "$CTID" -- grep -qs '^eula=true' /opt/gtnh/server/eula.txt; then
      echo "   The server is not started. Start it with: pct exec $CTID -- $G start"
    else
      echo "   ${YW}The Minecraft EULA is not accepted, so the server is not started.${CL}"
      echo "   Accept it and start: pct exec $CTID -- $G eula accept && pct exec $CTID -- $G start"
    fi ;;
esac
echo "   Game:      ${IP:-<ip>}:${GTNH_SERVER_PORT:-25565}"
echo "   Panel:     http://${IP:-<ip>}:8080   (login: pct exec $CTID -- cat /root/gtnh-web.creds)"
echo "   Manage:    pct enter $CTID   →   gtnh"
