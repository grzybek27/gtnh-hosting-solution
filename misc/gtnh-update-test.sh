#!/usr/bin/env bash
# =============================================================================
#  gtnh-update-test.sh — try a GTNH update on a throw-away clone first.
#
#  Run on the Proxmox host:
#      bash gtnh-update-test.sh <CTID> [version] [--keep]
#
#  1. saves the world on <CTID> and takes a short-lived snapshot,
#  2. clones it to a new container (no autostart, tag gtnh-test),
#  3. runs `gtnh update` in the clone and waits for the server to come up,
#  4. reports start time, TPS and errors, then destroys the clone
#     (--keep leaves it running so you can join and look around).
#
#  The original container keeps running; it only sees a world save and a
#  snapshot that is removed again right after cloning.
# =============================================================================
set -Eeuo pipefail

die()  { echo -e "\e[31m✘ $*\e[0m" >&2; exit 1; }
info() { echo -e "\e[34m›\e[0m $*"; }
ok()   { echo -e "\e[32m✔\e[0m $*"; }
warn() { echo -e "\e[33m!\e[0m $*" >&2; }

SRC="" VER="" KEEP=0
for a in "$@"; do
  case $a in
    --keep) KEEP=1 ;;
    -h|--help) sed -n '3,16p' "$0" | sed 's/^#  \{0,1\}//'; exit 0 ;;
    *) if [[ -z $SRC ]]; then SRC=$a; else VER=$a; fi ;;
  esac
done
[[ $SRC =~ ^[0-9]+$ ]] || die "Usage: $0 <CTID> [version] [--keep]"
command -v pct >/dev/null || die "Run this on the Proxmox host."
pct config "$SRC" >/dev/null 2>&1 || die "Container $SRC does not exist."
[[ $(pct status "$SRC") == "status: running" ]] || die "Container $SRC must be running."
G=/opt/gtnh/bin/gtnh
pct exec "$SRC" -- test -x "$G" || die "Container $SRC has no gtnh manager."

NEW=$(pvesh get /cluster/nextid)
SNAP="gtnh-test-$(date +%Y%m%d%H%M%S)"
CLONED=0
SAVEOFF=0
cleanup() {
  if (( SAVEOFF )); then pct exec "$SRC" -- "$G" cmd "save-on" >/dev/null 2>&1 || true; fi
  pct delsnapshot "$SRC" "$SNAP" >/dev/null 2>&1 || true
  if (( CLONED && ! KEEP )); then
    info "Removing test container $NEW"
    pct stop "$NEW" >/dev/null 2>&1 || true
    pct destroy "$NEW" --purge >/dev/null 2>&1 || warn "Could not destroy $NEW — remove it by hand: pct destroy $NEW"
  fi
}
trap cleanup EXIT

info "Saving the world on CT $SRC"
# save-off: no chunk writes while the snapshot is taken; save-on right after
if pct exec "$SRC" -- "$G" cmd "save-off" >/dev/null 2>&1; then
  SAVEOFF=1
  pct exec "$SRC" -- "$G" cmd "save-all" >/dev/null 2>&1 || true
  sleep 15
else
  warn "Server console unavailable (server stopped?) — continuing"
fi
info "Snapshot $SNAP"
pct snapshot "$SRC" "$SNAP" --description "temporary, for gtnh-update-test" >/dev/null \
  || die "Snapshot failed — the container's storage must support snapshots (ZFS, LVM-thin, Ceph)."
if (( SAVEOFF )); then
  pct exec "$SRC" -- "$G" cmd "save-on" >/dev/null 2>&1 || warn "save-on failed on CT $SRC — run there: gtnh cmd save-on"
  SAVEOFF=0
fi
info "Cloning CT $SRC → $NEW (full clone)"
pct clone "$SRC" "$NEW" --snapname "$SNAP" --full 1 --hostname "gtnh-test-$SRC" >/dev/null
CLONED=1
pct delsnapshot "$SRC" "$SNAP" >/dev/null 2>&1 || true
pct set "$NEW" --onboot 0 --tags "gtnh-test" --description "Temporary GTNH update test of CT $SRC" >/dev/null
pct start "$NEW"
for _ in $(seq 60); do pct exec "$NEW" -- getent hosts downloads.gtnewhorizons.com >/dev/null 2>&1 && break; sleep 2; done

# the clone boots the old server; stop it, the update test starts it again
pct exec "$NEW" -- systemctl stop gtnh >/dev/null 2>&1 || true
FROM=$(pct exec "$NEW" -- cat /opt/gtnh/state/version 2>/dev/null || echo "?")
info "Updating the clone: GTNH $FROM → ${VER:-latest}"
t0=$SECONDS
rc=0
pct exec "$NEW" -- env LC_ALL=C.UTF-8 "$G" -y update ${VER:+"$VER"} 2>&1 | sed 's/^/    /' || rc=$?
(( rc == 0 )) || die "gtnh update failed in the clone (exit $rc). Production is untouched."
TO=$(pct exec "$NEW" -- cat /opt/gtnh/state/version)
# the clone also booted the old version once; only look at the log from here on
SINCE=$(pct exec "$NEW" -- date "+%Y-%m-%d %H:%M:%S")

info "Waiting for the server on $TO to start"
pct exec "$NEW" -- systemctl start gtnh >/dev/null 2>&1 || true
started=0
for _ in $(seq 240); do
  if pct exec "$NEW" -- journalctl -u gtnh -o cat --since "$SINCE" 2>/dev/null | grep -q 'Done ('; then started=1; break; fi
  # crashed, or exited cleanly after a fatal error (FML "world is corrupted" exits 0)
  case $(pct exec "$NEW" -- systemctl is-active gtnh 2>/dev/null) in failed|inactive) break ;; esac
  sleep 5
done
dur=$(( SECONDS - t0 ))

echo
if (( started )); then
  ok "GTNH $FROM → $TO: the server started on the updated world ($(( dur / 60 )) min incl. download)."
  sleep 30
  tps=$(pct exec "$NEW" -- env GTNH_CMD_WAIT=4 "$G" cmd "forge tps" 2>/dev/null | grep -iE 'overall' | tail -n1 || true)
  [[ -n $tps ]] && info "TPS: ${tps##*] }"
else
  warn "The server did NOT start on $TO. Do not update production yet."
fi
errs=$(pct exec "$NEW" -- journalctl -u gtnh -o cat --since "$SINCE" 2>/dev/null \
  | grep -E 'Exception|ERROR|FATAL|Missing|missing mods|corrupted' | grep -v 'Ignoring' | sort | uniq -c | sort -rn | head -n 15 || true)
if [[ -n $errs ]]; then warn "Most frequent errors in the log:"; echo "$errs" | sed 's/^/    /'; fi
if (( KEEP )); then
  ip=$(pct exec "$NEW" -- hostname -I 2>/dev/null | awk '{print $1}')
  info "Test container kept: CT $NEW at ${ip:-?}:25565 — remove it with: pct destroy $NEW --purge --force"
fi
(( started ))
