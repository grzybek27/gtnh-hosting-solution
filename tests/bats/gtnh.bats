#!/usr/bin/env bats
# Unit tests for src/gtnh. The script only runs main() when executed, so
# sourcing it gives access to its functions. Nothing here needs root,
# systemd or network: those calls are stubbed per test.

setup() {
  TMP=$(mktemp -d)
  printf 'GTNH_HOME=%q\n' "$TMP/home" > "$TMP/gtnh.conf"
  export GTNH_CONF="$TMP/gtnh.conf"
  export GTNH_LANG=pl   # message assertions below check the Polish texts
  # shellcheck source=../../src/gtnh
  source "$BATS_TEST_DIRNAME/../../src/gtnh"
  set +u   # bats internals are not nounset-clean
  need_root() { :; }
}

teardown() { rm -rf "$TMP"; }

# ------------------------------------------------------------------ heap ---
heap_for() { MEM_STUB=$1; mem_total_mb() { echo "$MEM_STUB"; }; HEAP=auto GC=${2:-auto} heap_mb; }

@test "heap auto: 8 GB container leaves a 2.5 GB reserve" {
  [ "$(heap_for 8192)" = 5632 ]
}
@test "heap auto: 12 GB container (G1)" {
  [ "$(heap_for 12288)" = 9216 ]
}
@test "heap auto: 16 GB container switches to ZGC reserve" {
  [ "$(heap_for 16384)" = 12288 ]
}
@test "heap auto: capped at 16 GB" {
  [ "$(heap_for 65536)" = 16384 ]
}
@test "heap auto: never below 4 GB" {
  [ "$(heap_for 4096)" = 4096 ]
}
@test "heap auto: forced G1 keeps the small reserve" {
  [ "$(heap_for 16384 g1)" = 12800 ]
}
@test "heap explicit G and M" {
  HEAP=10G; [ "$(heap_mb)" = 10240 ]
  HEAP=6144M; [ "$(heap_mb)" = 6144 ]
}
@test "heap invalid value is rejected" {
  HEAP=lots
  run heap_mb
  [ "$status" -eq 1 ]
}
@test "GC auto: G1 below 12 GB heap, ZGC from 12 GB" {
  GC=auto
  [ "$(effective_gc 9216)" = g1 ]
  [ "$(effective_gc 12288)" = zgc ]
  GC=shenandoah; [ "$(effective_gc 4096)" = shenandoah ]
}

# ------------------------------------------------------------------ java ---
@test "java auto: newest LTS supported by the pack" {
  JAVA_VERSION=auto
  for pair in 17:17 20:17 21:21 24:21 25:25 26:25 28:25 29:29; do
    release_java_max() { echo "${pair%%:*}"; }
    [ "$(java_for_version)" = "${pair##*:}" ]
  done
}
@test "java explicit version wins" {
  JAVA_VERSION=21; release_java_max() { echo 26; }
  [ "$(java_for_version)" = 21 ]
}

# --------------------------------------------------------- pack resolving ---
@test "resolve: local zip gives version and max Java" {
  f="$TMP/GT_New_Horizons_2.9.3_Server_Java_17-26.zip"; : > "$f"
  resolve_target "$f"
  [ "$T_VER" = 2.9.3 ]
  [ "$T_JAVA_MAX" = 26 ]
  [ "$T_FILE" = "$f" ]
}
@test "resolve: beta version and underscore Java range" {
  f="$TMP/GT_New_Horizons_2.8.0-beta-2_Server_Java_17_20.zip"; : > "$f"
  resolve_target "$f"
  [ "$T_VER" = 2.8.0-beta-2 ]
  [ "$T_JAVA_MAX" = 20 ]
}
@test "resolve: Java 8 packs are rejected" {
  f="$TMP/GT_New_Horizons_2.6.1_Server_Java_8.zip"; : > "$f"
  run resolve_target "$f"
  [ "$status" -eq 1 ]
  [[ $output == *"Java 17+"* ]]
}
@test "resolve: latest picks the highest version from the downloads page" {
  curl() {
    cat <<'EOF'
<a href="https://downloads.gtnewhorizons.com/ServerPacks/GT_New_Horizons_2.9.3_Server_Java_17-26.zip">2.9.3</a>
<a href="https://downloads.gtnewhorizons.com/ServerPacks/GT_New_Horizons_2.10.0_Server_Java_17-26.zip">2.10.0</a>
<a href="https://downloads.gtnewhorizons.com/ServerPacks/GT_New_Horizons_2.9.3_Server_Java_8.zip">old</a>
<a href="https://downloads.gtnewhorizons.com/ServerPacks/GT_New_Horizons_2.8.4_Server_Java_17-25.zip">2.8.4</a>
EOF
  }
  resolve_target latest
  [ "$T_VER" = 2.10.0 ]
  [ "$T_URL" = "$PACK_BASE_URL/GT_New_Horizons_2.10.0_Server_Java_17-26.zip" ]
}
@test "resolve: unreachable downloads page fails with a hint" {
  curl() { return 22; }
  run resolve_target latest
  [ "$status" -eq 1 ]
  [[ $output == *"gtnh update 2.9.3"* ]]
}

# ------------------------------------------------------------- config-set ---
@test "cfg: Forge config typed keys, including quoted names" {
  SERVER_DIR=$TMP
  f="$TMP/x.cfg"
  cat > "$f" <<'EOF'
general {
    # B:enableFoo=false  (comment, untouched)
    B:enableFoo=false
    I:"some key"=5
    S:other=keep
}
EOF
  cfg_apply_one "$f" enableFoo true
  cfg_apply_one "$f" "some key" 7
  grep -qx '    B:enableFoo=true' "$f"
  grep -qx '    I:"some key"=7' "$f"
  grep -qx '    # B:enableFoo=false  (comment, untouched)' "$f"
  grep -qx '    S:other=keep' "$f"
}
@test "cfg: properties file, special characters kept verbatim" {
  SERVER_DIR=$TMP
  f="$TMP/server.properties"
  printf '#comment=x\nmotd=old\nview-distance = 10\n' > "$f"
  cfg_apply_one "$f" motd 'A & B \ C / D'
  cfg_apply_one "$f" view-distance 12
  grep -qxF 'motd=A & B \ C / D' "$f"
  grep -qx 'view-distance=12' "$f"
  grep -qx '#comment=x' "$f"
}
@test "cfg: missing key leaves the file unchanged and returns 3" {
  SERVER_DIR=$TMP
  f="$TMP/server.properties"; printf 'a=1\n' > "$f"
  run cfg_apply_one "$f" nope 2
  [ "$status" -eq 3 ]
  [ "$(cat "$f")" = "a=1" ]
}

# -------------------------------------------------------- config tracking ---
@test "config changes: runtime cache/lock/log files are ignored" {
  result=$(printf '%s\n' \
    config/mobsinfo/drops.cache \
    'config/foo.lock (nowy)' \
    config/a/b.log \
    config/GregTech/GregTech.cfg \
    'config/new.cfg (nowy)' | config_filter_ignored)
  [ "$result" = "$(printf '%s\n' config/GregTech/GregTech.cfg 'config/new.cfg (nowy)')" ]
}

# ---------------------------------------------------------------- helpers ---
@test "append_line adds the missing trailing newline first" {
  f="$TMP/p"; printf 'motd=x' > "$f"
  append_line "$f" view-distance=12
  [ "$(cat "$f")" = "$(printf 'motd=x\nview-distance=12')" ]
}
@test "append_line on an empty or missing file" {
  append_line "$TMP/new" a=1
  [ "$(cat "$TMP/new")" = a=1 ]
}
@test "fmt_secs and trim" {
  [ "$(fmt_secs 300)" = "5 min" ]
  [ "$(fmt_secs 90)" = "90 s" ]
  [ "$(trim $'  a b \t')" = "a b" ]
}

# ---------------------------------------------------------------- conf_set ---
@test "conf_set: hostile values round-trip without executing" {
  for v in 'plain' 'two words' '$(touch PWNED)' '`id`' "it's \"quoted\"" 'a;b|c&d' $'multi\nline'; do
    conf_set JVM_EXTRA "$v"
    got=$(cd "$TMP" && bash -c 'source "$1"; printf %s "$JVM_EXTRA"' _ "$CONF_FILE")
    [ "$got" = "$v" ]
  done
  [ ! -e "$TMP/PWNED" ]
  [ "$(grep -c '^JVM_EXTRA=' "$CONF_FILE")" -eq 1 ]
}
@test "conf_set: invalid key names are refused" {
  run conf_set 'X;rm' 1
  [ "$status" -eq 1 ]
}
@test "set: unknown keys are refused" {
  running() { return 1; }
  run cmd_set NOT_A_KEY 1
  [ "$status" -eq 1 ]
}

# ------------------------------------------------------------------ redact ---
@test "redact: secrets, URL credentials and backup hook" {
  out=$(redact <<'EOF'
rcon.password=hunter2
WEB_PASSWORD: s3cret
api_key = abc
BACKUP_HOOK='rclone copy "$1" remote:'
url https://bob:pw@example.com/x
motd=Hello 192.168.1.5
EOF
)
  [[ $out != *hunter2* && $out != *s3cret* && $out != *abc* && $out != *rclone* && $out != *bob:pw* ]]
  [[ $out == *"rcon.password=<redacted>"* ]]
  [[ $out == *"https://<redacted>@example.com/x"* ]]
  [[ $out == *"192.168.1.5"* ]]   # IPs only masked with --anonymize
}
@test "redact --anonymize: IPv4 and UUIDs" {
  out=$(printf '%s\n' 'ip 10.0.0.12 joined' 'uuid 123e4567-e89b-12d3-a456-426614174000' | redact --anonymize)
  [[ $out == *"ip x.x.x.x joined"* ]]
  [[ $out == *"uuid <uuid>"* ]]
}

# --------------------------------------------------------- pack JVM args ---
@test "jvm pack mode: java9args.txt is inlined, heap flags dropped" {
  SERVER_DIR="$TMP/srv"; STATE="$TMP/state"; mkdir -p "$SERVER_DIR" "$STATE"
  : > "$SERVER_DIR/lwjgl3ify-forgePatches.jar"
  printf 'java -Xms6G -Xmx6G -Dfml.readTimeout=180 @java9args.txt -jar lwjgl3ify-forgePatches.jar nogui\n' \
    > "$SERVER_DIR/startserver-java9.sh"
  printf -- '-Xmx2G\n--add-opens\njava.base/java.lang=ALL-UNNAMED\n-Djava.system.class.loader=x.Rfb\n' \
    > "$SERVER_DIR/java9args.txt"
  JVM_MODE=pack HEAP=8G GC=auto FML_AUTO_CONFIRM=no JVM_EXTRA=""
  java_home() { echo "$TMP/java/25"; }
  jvm_build_args
  args=$(cat "$STATE/pack-jvm.args")
  [[ $args != *@* ]]
  [[ $args != *-Xm* ]]
  [[ $args == *"-Dfml.readTimeout=180"* ]]
  [[ $args == *"--add-opens"* ]]
  [[ $args == *"-Djava.system.class.loader=x.Rfb"* ]]
  [[ " ${JVM_ARGS[*]} " == *" -Xmx8192M "* ]]
}

# ------------------------------------------------------------ self-update ---
@test "release URLs: derived from REPO_RAW, GTNH_REPO or RELEASE_BASE" {
  RELEASE_BASE="" GTNH_REPO="" REPO_RAW=https://raw.githubusercontent.com/acme/gtnh-proxmox/main
  [ "$(release_url)" = https://github.com/acme/gtnh-proxmox/releases/latest/download ]
  [ "$(release_url 1.2.0)" = https://github.com/acme/gtnh-proxmox/releases/download/v1.2.0 ]
  [ "$(release_url v1.2.0)" = https://github.com/acme/gtnh-proxmox/releases/download/v1.2.0 ]
  GTNH_REPO=other/repo; [ "$(release_url)" = https://github.com/other/repo/releases/latest/download ]
  RELEASE_BASE=http://127.0.0.1:8765; [ "$(release_url)" = http://127.0.0.1:8765/latest/download ]
}
@test "release URLs: unconfigured placeholder repo is refused" {
  RELEASE_BASE="" GTNH_REPO="" REPO_RAW=https://raw.githubusercontent.com/CHANGE_ME/gtnh-proxmox/main
  run release_url
  [ "$status" -ne 0 ]
}
@test "self-update without a public key refuses before downloading" {
  SIGN_PUBKEY=CHANGE_ME; curl() { echo CURL; }
  run self_update_release latest 0
  [ "$status" -eq 1 ]
  [[ $output != *CURL* ]]
}
@test "ver_lt orders versions" {
  ver_lt 0.1.0 0.1.1; ver_lt 0.9.0 0.10.0; ver_lt 1.0.0-beta.1 1.0.0
  for p in "0.1.1 0.1.0" "0.1.0 0.1.0" "1.0.0 1.0.0-beta.1"; do
    run ver_lt $p; [ "$status" -ne 0 ] || { echo "wrongly lt: $p"; return 1; }
  done
  ver_lt 1.0.0-beta.1 1.0.0-beta.2; ver_lt 1.0.0 1.0.1-beta.1
}

# ------------------------------------------------------ input validation ---
@test "set: values that would break start or the panel are refused" {
  mem_total_mb() { echo 12288; }
  for kv in "HEAP banana" "HEAP 99G" "HEAP 512M" "GC foo" "BACKUP_KEEP -5" "WEB_PORT 99999" \
            "JAVA_VERSION 8" "JAVA_VERSION abc" "JVM_MODE fast" "GTNH_LANG de" "BACKUP_DIR rel/path"; do
    run conf_validate ${kv% *} "${kv#* }"
    [ "$status" -ne 0 ] || { echo "accepted: $kv"; return 1; }
  done
  run conf_validate HEAP banana
  [[ $output == *"dozwolone"* ]]
}
@test "set: sane values pass" {
  mem_total_mb() { echo 12288; }
  for kv in "HEAP auto" "HEAP 10G" "HEAP 8192M" "GC zgc" "BACKUP_KEEP 1" "WEB_PORT 8443" \
            "JAVA_VERSION 21" "JAVA_VERSION auto" "JVM_MODE tuned" "GTNH_LANG en" "RESTART_WARN 300 60 10" "BACKUP_DIR /srv/b"; do
    conf_validate ${kv%% *} "${kv#* }" || { echo "refused: $kv"; return 1; }
  done
}
@test "backup: tag must be lowercase letters/digits (prune matches on it)" {
  backup_create() { echo "CREATED $1"; }
  run cmd_backup create --tag pre2
  [ "$status" -eq 0 ] && [[ $output == "CREATED pre2" ]]
  for t in "bad tag/x" "x-auto" "" "Upper"; do
    run cmd_backup create --tag "$t"
    [ "$status" -ne 0 ] || { echo "accepted: $t"; return 1; }
  done
  run cmd_backup create --tag
  [ "$status" -ne 0 ]
}
@test "prop: keys are matched literally, values checked" {
  SERVER_DIR=$TMP; GTNH_USER=$(id -un); running() { return 1; }
  printf 'max-players=20\nmotd=hi\n' > "$TMP/server.properties"
  run cmd_prop get max.players
  [ "$status" -ne 0 ]; [[ $output != *20* ]]
  run cmd_prop set view-distance abc
  [ "$status" -ne 0 ]
  cmd_prop set max-players 5 >/dev/null
  [ "$(cmd_prop get max-players)" = 5 ]
  run cmd_prop get
  [ "$status" -ne 0 ]
}
@test "confirm: default-no on a non-terminal refuses and says why" {
  ASSUME_YES=0
  run confirm "Usunąć?" n </dev/null
  [ "$status" -ne 0 ] && [[ $output == *"-y"* ]]
  run confirm "Dalej?" y </dev/null
  [ "$status" -eq 0 ]
}
@test "heap auto: explicit ZGC keeps more headroom than G1 on 12 GB" {
  [ "$(heap_for 12288 zgc)" = 8192 ]
  [ "$(heap_for 12288 g1)" = 9216 ]
}
@test "jvm tuned: pre-touch only with 16 GB+, ZGC hugepages need shmem THP" {
  mkdir -p "$SERVER_DIR"; : > "$SERVER_DIR/lwjgl3ify-forgePatches.jar"
  java_major() { echo 25; }
  JVM_MODE=tuned HEAP=8G HUGEPAGES=auto COMPACT_HEADERS=no
  mem_total_mb() { echo 12288; }; GC=g1 jvm_build_args
  [[ " ${JVM_ARGS[*]} " != *" -XX:+AlwaysPreTouch "* ]]
  mem_total_mb() { echo 32768; }; GC=g1 jvm_build_args
  [[ " ${JVM_ARGS[*]} " == *" -XX:+AlwaysPreTouch "* ]]
  HUGEPAGES=yes GC=zgc jvm_build_args
  [[ " ${JVM_ARGS[*]} " == *" -XX:+UseTransparentHugePages "* ]]
}

# ----------------------------------------------------------- safe_write ---
@test "safe_write: replaces a symlink instead of writing through it, leaves no temp files" {
  mkdir -p "$GTNH_HOME/state"; chmod 2770 "$GTNH_HOME/state"
  echo keep > "$TMP/outside"
  ln -s "$TMP/outside" "$GTNH_HOME/state/version"
  GTNH_USER=$(id -un)
  printf '2.9.3\n' | safe_write "$GTNH_HOME/state/version"
  [ "$(cat "$TMP/outside")" = keep ]
  [ ! -L "$GTNH_HOME/state/version" ]
  [ "$(cat "$GTNH_HOME/state/version")" = 2.9.3 ]
  [ "$(stat -c %a "$GTNH_HOME/state/version")" = 660 ]
  [ -z "$(find "$GTNH_HOME" -name '.gtnh*')" ]
}

@test "safe_write: refuses when the temp name is taken, keeps the existing file" {
  mkdir -p "$GTNH_HOME/state"; echo old > "$GTNH_HOME/state/f"
  echo keep > "$TMP/outside"
  GTNH_USER=$(id -un)
  mktemp() { echo "$GTNH_HOME/state/.gtnh.taken"; }
  ln -s "$TMP/outside" "$GTNH_HOME/state/.gtnh.taken"
  run safe_write "$GTNH_HOME/state/f" <<<new
  [ "$status" -ne 0 ]
  [ "$(cat "$TMP/outside")" = keep ]
  [ "$(cat "$GTNH_HOME/state/f")" = old ]
}

@test "set: WEB_PROXY_FROM takes only IP addresses" {
  conf_validate WEB_PROXY_FROM ""
  conf_validate WEB_PROXY_FROM "192.168.8.195"
  conf_validate WEB_PROXY_FROM "192.168.8.195 10.0.0.2,fd00::1"
  for v in "proxy.example.com" '1.2.3.4;id' "1.2.3.4 \$(id)" "*"; do
    run conf_validate WEB_PROXY_FROM "$v"
    [ "$status" -ne 0 ] || { echo "accepted: $v"; return 1; }
  done
}

@test "fix_perms: panel data dirs belong to the panel user, symlinks are skipped" {
  [ "$EUID" -eq 0 ] || skip "needs root"
  id gtnh-web >/dev/null 2>&1 || skip "needs the gtnh-web user"
  WEB_USER=gtnh-web; GTNH_USER=$(id -gn gtnh-web)
  mkdir -p "$STATE" "$TMP/elsewhere"
  ln -s "$TMP/elsewhere" "$STATE/players"
  fix_perms
  [ "$(stat -c '%U %a' "$STATE/metrics")" = "gtnh-web 2770" ]
  [ -L "$STATE/players" ]
  [ "$(stat -c %U "$TMP/elsewhere")" = root ]
}
