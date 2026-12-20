#!/usr/bin/env bash
# =============================================================================
#  migrate-discopanel.sh — przeniesienie serwera GTNH z DiscoPanel (Docker,
#  itzg/minecraft-server) do kontenera LXC zarządzanego przez gtnh.
#
#  Uruchamiaj na hoście Proxmox jako root. Źródło jest tylko CZYTANE:
#  skrypt nigdy nie zatrzymuje ani nie zmienia serwera w DiscoPanel.
#
#  Tryby:
#    --rehearsal  próba generalna: świat z najnowszego backupu ServerUtilities
#                 (spójna kopia), produkcja może dalej działać.
#    --final      właściwa migracja: wymaga, żeby serwer w DiscoPanel był
#                 ZATRZYMANY (zatrzymaj go w DiscoPanel), kopiuje żywy świat.
#
#  Przykład:
#    ./migrate-discopanel.sh --src-ct 103 \
#        --src-dir /opt/discopanel/data/servers/gt_new_horizons_..._7d08… \
#        --dst-ct 128 --rehearsal --config config/bogosorter.cfg --start
# =============================================================================
set -Eeuo pipefail

SRC_CT="" SRC_DIR="" DST_CT="" MODE="" PORT="" START=no
CONFIGS=()
GTNH_HOME=/opt/gtnh
GTNH_BIN=$GTNH_HOME/bin/gtnh
# Dane spoza paczki, które trzeba przenieść (jeśli istnieją w źródle).
DATA_DIRS="World serverutilities visualprospecting journeymap"
DATA_FILES="whitelist.json ops.json banned-players.json banned-ips.json usercache.json usernamecache.json"
# Ustawienia z server.properties celu, które zostają (RCON panelu, port).
KEEP_PROPS="enable-rcon rcon.port rcon.password"

c_g=$'\e[32m' c_y=$'\e[33m' c_r=$'\e[31m' c_b=$'\e[1m' c_0=$'\e[0m'
info() { printf '%s›%s %s\n' "$c_b" "$c_0" "$*"; }
ok()   { printf '%s✔%s %s\n' "$c_g" "$c_0" "$*"; }
warn() { printf '%s!%s %s\n' "$c_y" "$c_0" "$*" >&2; }
die()  { printf '%s✘%s %s\n' "$c_r" "$c_0" "$*" >&2; exit 1; }

usage() {
  sed -n '2,22p' "$0" | sed 's/^#  \{0,1\}//'
  cat <<'EOF'
Opcje:
  --src-ct ID        kontener z DiscoPanel (np. 103)
  --src-dir PATH     katalog serwera w tym kontenerze (/opt/discopanel/data/servers/…)
  --dst-ct ID        kontener z gtnh (cel)
  --rehearsal | --final
  --config REL       config do przeniesienia jako manualny (powtarzalne), np. config/bogosorter.cfg
  --port N           server-port w celu (domyślnie: zostaje obecny portu celu)
  --start            uruchom serwer po migracji
EOF
  exit "${1:-0}"
}

while (( $# )); do
  case $1 in
    --src-ct) SRC_CT=$2; shift 2 ;;
    --src-dir) SRC_DIR=${2%/}; shift 2 ;;
    --dst-ct) DST_CT=$2; shift 2 ;;
    --rehearsal) MODE=rehearsal; shift ;;
    --final) MODE=final; shift ;;
    --config) CONFIGS+=("$2"); shift 2 ;;
    --port) PORT=$2; shift 2 ;;
    --start) START=yes; shift ;;
    -h|--help) usage 0 ;;
    *) warn "Nieznana opcja: $1"; usage 2 ;;
  esac
done
[[ -n $SRC_CT && -n $SRC_DIR && -n $DST_CT && -n $MODE ]] || usage 2
[[ $SRC_CT != "$DST_CT" ]] || die "Źródło i cel to ten sam kontener."
[[ -z $PORT || $PORT =~ ^[0-9]{2,5}$ ]] || die "Nieprawidłowy port: $PORT"
for c in "${CONFIGS[@]}"; do [[ $c == config/* && $c != *..* ]] || die "Config musi być w config/: $c"; done
command -v pct >/dev/null || die "Uruchom na hoście Proxmox (brak pct)."
[[ $EUID -eq 0 ]] || die "Uruchom jako root."

# Źródło wyłączone (np. cały CT DiscoPanel zatrzymany): czytamy prosto z jego
# dysku na hoście, tylko do odczytu. Docker wtedy na pewno nie działa.
SRC_ROOT=""
if [[ $(pct status "$SRC_CT" 2>/dev/null) != *running* ]]; then
  vol=$(pct config "$SRC_CT" | sed -n 's/^rootfs: \([^,]*\).*/\1/p')
  [[ -n $vol ]] && SRC_ROOT=$(pvesm path "$vol" 2>/dev/null || true)
  [[ -n $SRC_ROOT && -d $SRC_ROOT/etc ]] || die "CT $SRC_CT jest wyłączony i nie umiem znaleźć jego dysku."
  info "CT $SRC_CT jest wyłączony: czytam dane z dysku ($SRC_ROOT), bez uruchamiania go."
fi
src() {
  if [[ -n $SRC_ROOT ]]; then bash -c "set -eo pipefail; $1"
  else pct exec "$SRC_CT" -- bash -c "set -eo pipefail; $1"; fi
}
dst() { pct exec "$DST_CT" -- bash -c "set -eo pipefail; $1"; }
q() { printf '%q' "$1"; }
SD=$(q "$SRC_ROOT$SRC_DIR")

# ------------------------------------------------------------- kontrola ---
info "Sprawdzam źródło (CT $SRC_CT) i cel (CT $DST_CT)…"
src "test -f $SD/server.properties && test -d $SD/mods" || die "W CT $SRC_CT nie ma serwera w $SRC_DIR"
dst "test -x $GTNH_BIN" || die "W CT $DST_CT nie ma gtnh ($GTNH_BIN)."

level=$(src "sed -n 's/^level-name=//p' $SD/server.properties | tr -d '\r'")
level=${level:-World}
[[ $level == World ]] || DATA_DIRS="${DATA_DIRS/World/$level}"
src_ver=$(src "ls $SD | sed -nE 's/^changelog from .* to ([0-9.]+)\.md$/\1/p' | sort -V | tail -1")
dst_ver=$(dst "cat $GTNH_HOME/state/version 2>/dev/null")
info "Wersja GTNH: źródło ${src_ver:-?}, cel ${dst_ver:-?}. Świat: $level"
if [[ -n $src_ver && -n $dst_ver && $src_ver != "$dst_ver" ]]; then
  if [[ $(printf '%s\n%s\n' "$src_ver" "$dst_ver" | sort -V | head -1) == "$dst_ver" ]]; then
    die "Cel ma starszą wersję ($dst_ver) niż źródło ($src_ver). Świata nie da się cofnąć do starszej wersji."
  fi
  warn "Cel ma nowszą wersję ($dst_ver). Świat zostanie zaktualizowany przy pierwszym starcie (jak przy gtnh update)."
fi

cid=$(basename "$SRC_DIR" | grep -oE '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' || true)
src_running=no
if [[ -n $cid && -z $SRC_ROOT ]] && src "docker ps --format '{{.Names}}' | grep -qx 'discopanel-server-$cid'"; then src_running=yes; fi
if [[ $MODE == final && $src_running == yes ]]; then
  die "Serwer w DiscoPanel nadal działa (discopanel-server-$cid). Zatrzymaj go w DiscoPanel i uruchom skrypt ponownie."
fi
if [[ $MODE == rehearsal ]]; then
  [[ $src_running == yes ]] && st="działa dalej" || st="jest zatrzymana"
  info "Próba generalna: produkcja $st i nie zostanie zmieniona."
fi

# ----------------------------------------------------------- cel: stop ---
state=$(dst "systemctl show -p ActiveState --value gtnh.service")
if [[ $state != inactive && $state != failed ]]; then
  info "Zatrzymuję serwer w celu (stan: $state)…"
  dst "$GTNH_BIN stop --now" >/dev/null || true
  for _ in $(seq 60); do
    state=$(dst "systemctl show -p ActiveState --value gtnh.service")
    [[ $state == inactive || $state == failed ]] && break
    sleep 5
  done
fi
[[ $state == inactive || $state == failed ]] || die "Serwer w celu nie chce się zatrzymać (stan: $state)."
ts=$(date +%Y%m%d-%H%M%S)
info "Odkładam obecne dane celu jako *.pre-migration-$ts…"
for e in $DATA_DIRS $DATA_FILES server.properties; do
  dst "cd $GTNH_HOME/server && if [ -e $(q "$e") ]; then mv $(q "$e") $(q "$e.pre-migration-$ts"); fi"
done

# --------------------------------------------------------- przenoszenie ---
copy_from_src() {  # copy_from_src "lista wpisów" — tar ze źródła do server/ celu
  local want="" e
  for e in $1; do src "test -e $SD/$(q "$e")" && want+=" $(q "$e")"; done
  [[ -n $want ]] || return 0
  src "cd $SD && tar -cf - $want" | dst "cd $GTNH_HOME/server && tar -xf - --no-same-owner"
}

if [[ $MODE == rehearsal ]]; then
  zip=$(src "ls -t $SD/backups/*.zip 2>/dev/null | head -1")
  [[ -n $zip ]] || die "Brak backupów ServerUtilities w $SRC_DIR/backups (użyj --final przy zatrzymanym serwerze)."
  info "Świat z backupu ServerUtilities: ${zip##*/} ($(src "du -h $(q "$zip") | cut -f1"))"
  src "cat $(q "$zip")" | dst "cat > /root/migration-world.zip"
  dst "cd $GTNH_HOME/server && python3 - <<'PY'
import os, zipfile
root = os.path.realpath('.')
with zipfile.ZipFile('/root/migration-world.zip') as z:
    for n in z.namelist():
        if n.endswith('/') or n.startswith('.serverutilities'):
            continue
        p = os.path.realpath(os.path.join(root, n))
        if not p.startswith(root + os.sep):
            continue
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with z.open(n) as fi, open(p, 'wb') as fo:
            while True:
                b = fi.read(1 << 20)
                if not b:
                    break
                fo.write(b)
PY
rm -f /root/migration-world.zip"
  # Reszta (małe pliki) z żywego katalogu: to, czego nie ma w backupie SU.
  rest=""
  for e in $DATA_DIRS; do [[ $e == "$level" || $e == serverutilities || $e == visualprospecting ]] || rest+=" $e"; done
  copy_from_src "$rest $DATA_FILES"
else
  info "Kopiuję żywe dane (serwer w DiscoPanel jest zatrzymany)…"
  copy_from_src "$DATA_DIRS $DATA_FILES"
fi
ok "Świat i dane graczy skopiowane ($(dst "du -sh $GTNH_HOME/server/$(q "$level") | cut -f1"))."

# ------------------------------------------------------ server.properties ---
info "Przenoszę server.properties (RCON i port zostają z celu)…"
src "cat $SD/server.properties" | dst "cat > $GTNH_HOME/server/server.properties.src"
keep_props=$KEEP_PROPS
[[ -z $PORT ]] && keep_props+=" server-port"
dst "cd $GTNH_HOME/server && python3 - $(q "$keep_props") $(q "${PORT}") <<'PY'
import sys
keep, port = sys.argv[1].split(), sys.argv[2]
old = {}
for f in [p for p in ('server.properties.pre-migration-$ts',) ]:
    try:
        for l in open(f, encoding='utf-8'):
            if '=' in l and not l.startswith('#'):
                k, v = l.rstrip('\n').split('=', 1)
                old[k] = v
    except OSError:
        pass
out, seen = [], set()
for l in open('server.properties.src', encoding='utf-8'):
    l = l.rstrip('\r\n')
    if '=' in l and not l.startswith('#'):
        k = l.split('=', 1)[0]
        seen.add(k)
        if k in keep and k in old:
            l = f'{k}={old[k]}'
        elif k == 'server-port' and port:
            l = f'{k}={port}'
    out.append(l)
for k in keep:
    if k not in seen and k in old:
        out.append(f'{k}={old[k]}')
open('server.properties', 'w', encoding='utf-8').write('\n'.join(out) + '\n')
PY
rm -f server.properties.src"

# --------------------------------------------------- mody i configi manualne ---
info "Szukam modów dodanych ręcznie (spoza paczki ${dst_ver})…"
src "cd $SD/mods && find . -maxdepth 1 -type f -name '*.jar' -printf '%f\n'" | sort > /tmp/mig-src-mods.$$
dst "cd $GTNH_HOME/releases/$dst_ver/mods && find . -maxdepth 1 -type f -name '*.jar' -printf '%f\n'" | sort > /tmp/mig-dst-mods.$$
base() { sed -E 's/\.jar$//; s/[-_ ]v?[0-9].*$//' | tr 'A-Z' 'a-z'; }
manual=()
while IFS= read -r m; do
  b=$(base <<<"$m")
  base < /tmp/mig-dst-mods.$$ | grep -qxF "$b" || manual+=("$m")
done < /tmp/mig-src-mods.$$
rm -f /tmp/mig-src-mods.$$ /tmp/mig-dst-mods.$$
dst "mkdir -p $GTNH_HOME/overlay/mods $GTNH_HOME/overlay/config"
for m in "${manual[@]}"; do
  src "cat $SD/mods/$(q "$m")" | dst "cat > $GTNH_HOME/overlay/mods/$(q "$m")"
  ok "Mod manualny: $m"
done
(( ${#manual[@]} )) || info "Brak modów spoza paczki."
for c in "${CONFIGS[@]}"; do
  src "test -f $SD/$(q "$c")" || { warn "Brak $c w źródle — pomijam"; continue; }
  dst "mkdir -p $(q "$GTNH_HOME/overlay/$(dirname "$c")")"
  src "cat $SD/$(q "$c")" | dst "cat > $(q "$GTNH_HOME/overlay/$c")"
  ok "Config manualny: $c"
done
# JourneyMapServer (ustawienia mapy serwera) gtnh zachowuje przy przebudowie.
if src "test -d $SD/config/JourneyMapServer"; then
  src "cd $SD/config && tar -cf - JourneyMapServer" | dst "mkdir -p $GTNH_HOME/server/config && cd $GTNH_HOME/server/config && rm -rf JourneyMapServer && tar -xf - --no-same-owner"
  ok "Ustawienia JourneyMapServer przeniesione."
fi

# ---------------------------------------------------------- uprawnienia ---
info "Przebudowa serwera w celu (paczka + mody i configi manualne, uprawnienia)…"
dst "chown -R gtnh:gtnh $GTNH_HOME/server $GTNH_HOME/overlay && $GTNH_BIN -y rebuild" | sed 's/^/  /'
# Pierwszy start na przeniesionym świecie: FML ma zatwierdzić brakujące/zmienione ID
# (inna wersja paczki, mody manualne) zamiast zatrzymać start na pytaniu.
dst "touch $GTNH_HOME/state/confirm-once && chown gtnh: $GTNH_HOME/state/confirm-once"

echo
ok "Migracja ($MODE) gotowa."
echo "  Online-mode: $(dst "sed -n 's/^online-mode=//p' $GTNH_HOME/server/server.properties"), port: $(dst "sed -n 's/^server-port=//p' $GTNH_HOME/server/server.properties"), MOTD: $(dst "sed -n 's/^motd=//p' $GTNH_HOME/server/server.properties")"
echo "  Poprzednie dane celu: $GTNH_HOME/server/*.pre-migration-$ts (usuń po sprawdzeniu)."
if [[ $START == yes ]]; then
  info "Uruchamiam serwer w celu…"
  dst "$GTNH_BIN start" | sed 's/^/  /'
fi
