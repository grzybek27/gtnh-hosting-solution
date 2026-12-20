#!/usr/bin/env bats
# CLI commands added recently: config paths and rules, the pre-update config
# guard, backups with overlay/, cleanup confirmations, status, mods disable and
# the unknown-command path of main. Nothing here needs systemd or network.

setup() {
  TMP=$(mktemp -d)
  printf 'GTNH_HOME=%q\nGTNH_USER=%q\n' "$TMP/home" "$(id -un)" > "$TMP/gtnh.conf"
  export GTNH_CONF="$TMP/gtnh.conf"
  export GTNH_LANG=pl   # message assertions below check the Polish texts
  # shellcheck source=../../src/gtnh
  source "$BATS_TEST_DIRNAME/../../src/gtnh"
  set +u   # bats internals are not nounset-clean
  need_root() { :; }
  running() { return 1; }
  mkdir -p "$REL_DIR" "$STATE" "$SERVER_DIR/config" "$OVERLAY"
}

teardown() { rm -rf "$TMP"; }

mkcfg() {  # GregTech config with a typed key and a quoted key
  mkdir -p "$SERVER_DIR/config/GregTech"
  printf 'general {\n    B:D1=true\n    I:"Max Size"=5\n}\n' > "$SERVER_DIR/config/GregTech/GregTech.cfg"
}

need_zstd() { command -v zstd >/dev/null || skip "zstd not installed"; }

# -------------------------------------------------------------- cfg_path ---
@test "cfg_path: short name resolves under config/" {
  [ "$(cfg_path GregTech/GregTech.cfg)" = config/GregTech/GregTech.cfg ]
  [ "$(cfg_path ./GregTech/GregTech.cfg)" = config/GregTech/GregTech.cfg ]
}
@test "cfg_path: config/… and server.properties stay unchanged" {
  [ "$(cfg_path config/GregTech/GregTech.cfg)" = config/GregTech/GregTech.cfg ]
  [ "$(cfg_path server.properties)" = server.properties ]
}
@test "cfg_path: a file only at the server root keeps its root path" {
  : > "$SERVER_DIR/whitelist.json"
  [ "$(cfg_path whitelist.json)" = whitelist.json ]
  # …unless config/ has the same name, which wins
  : > "$SERVER_DIR/config/whitelist.json"
  [ "$(cfg_path whitelist.json)" = config/whitelist.json ]
}

# ------------------------------------------------------------ cmd_config ---
@test "config get: key with a type prefix (B:D1)" {
  mkcfg
  run cmd_config get GregTech/GregTech.cfg B:D1
  [ "$status" -eq 0 ]
  [[ $output == *"B:D1=true"* ]]
  run cmd_config get GregTech/GregTech.cfg D1
  [ "$status" -eq 0 ]
  [[ $output == *"B:D1=true"* ]]
}
@test "config get: missing key fails" {
  mkcfg
  run cmd_config get GregTech/GregTech.cfg NoSuchKey
  [ "$status" -ne 0 ]
}
@test "config set: changes the file and writes overlay/config-set.txt" {
  mkcfg
  run cmd_config set GregTech/GregTech.cfg B:D1 false
  [ "$status" -eq 0 ]
  grep -qx '    B:D1=false' "$SERVER_DIR/config/GregTech/GregTech.cfg"
  [ "$(cat "$OVERLAY/config-set.txt")" = "config/GregTech/GregTech.cfg|D1|false" ]
  # setting it again replaces the rule instead of adding a second one
  run cmd_config set config/GregTech/GregTech.cfg D1 true
  [ "$status" -eq 0 ]
  [ "$(cat "$OVERLAY/config-set.txt")" = "config/GregTech/GregTech.cfg|D1|true" ]
}
@test "config set: unknown key fails and writes no rule" {
  mkcfg
  run cmd_config set GregTech/GregTech.cfg B:Nope 1
  [ "$status" -ne 0 ]
  [ ! -s "$OVERLAY/config-set.txt" ]
}
@test "config unset: removes only the matching rule" {
  mkcfg
  printf '%s\n' 'config/GregTech/GregTech.cfg|D1|false' 'config/other.cfg|D1|1' > "$OVERLAY/config-set.txt"
  run cmd_config unset GregTech/GregTech.cfg B:D1
  [ "$status" -eq 0 ]
  [ "$(cat "$OVERLAY/config-set.txt")" = "config/other.cfg|D1|1" ]
}
@test "config diff: missing file fails" {
  run cmd_config diff GregTech/Nope.cfg
  [ "$status" -ne 0 ]
  [[ $output == *"config/GregTech/Nope.cfg"* ]]
}

# ---------------------------------------------- config_guard_before_update ---
@test "config guard: no baseline copies the whole config/" {
  mkcfg
  rm -f "$STATE/config-baseline.sha256"
  run config_guard_before_update
  [ "$status" -eq 0 ]
  d=$(find "$BACKUP_DIR" -maxdepth 1 -name 'config-changes-*' | head -n1)
  [ -n "$d" ]
  cmp "$SERVER_DIR/config/GregTech/GregTech.cfg" "$d/config/GregTech/GregTech.cfg"
}
@test "config guard: -y keeps a safety copy and never writes overlay/config" {
  mkcfg
  ( cd "$SERVER_DIR" && find config -type f -exec sha256sum {} + ) > "$STATE/config-baseline.sha256"
  echo changed >> "$SERVER_DIR/config/GregTech/GregTech.cfg"
  config_uncaptured() { echo config/GregTech/GregTech.cfg; }
  ASSUME_YES=1
  run config_guard_before_update
  [ "$status" -eq 0 ]
  d=$(find "$BACKUP_DIR" -maxdepth 1 -name 'config-changes-*' | head -n1)
  [ -n "$d" ]
  cmp "$SERVER_DIR/config/GregTech/GregTech.cfg" "$d/config/GregTech/GregTech.cfg"
  [ ! -e "$OVERLAY/config" ]
}
@test "config guard: real change detection against the baseline (-y)" {
  mkcfg
  printf 'a=1\n' > "$SERVER_DIR/config/same.cfg"
  ( cd "$SERVER_DIR" && find config -type f -exec sha256sum {} + ) > "$STATE/config-baseline.sha256"
  echo changed >> "$SERVER_DIR/config/GregTech/GregTech.cfg"
  ASSUME_YES=1
  run config_guard_before_update
  [ "$status" -eq 0 ]
  d=$(find "$BACKUP_DIR" -maxdepth 1 -name 'config-changes-*' | head -n1)
  [ -f "$d/config/GregTech/GregTech.cfg" ]
  [ ! -e "$d/config/same.cfg" ]
  [ ! -e "$OVERLAY/config" ]
}
@test "config guard: nothing changed does nothing" {
  mkcfg
  : > "$STATE/config-baseline.sha256"
  config_uncaptured() { :; }
  run config_guard_before_update
  [ "$status" -eq 0 ]
  [ -z "$(find "$BACKUP_DIR" -maxdepth 1 -name 'config-changes-*' 2>/dev/null)" ]
}

# ------------------------------------------------------------ backups ---
@test "backup create: archive carries overlay/ as .gtnh-overlay/" {
  need_zstd
  mkdir -p "$OVERLAY/mods" "$SERVER_DIR/World"
  : > "$OVERLAY/mods/extra.jar"; echo w > "$SERVER_DIR/World/level.dat"
  state_set version 2.8.4
  run backup_create test
  [ "$status" -eq 0 ]
  f=$(find "$BACKUP_DIR" -name 'gtnh-*-2.8.4-test.tar.zst')
  [ -n "$f" ]
  list=$(tar --use-compress-program=zstd -tf "$f")
  grep -qx '.gtnh-overlay/mods/extra.jar' <<<"$list"
  grep -qx './World/level.dat' <<<"$list"
  grep -qx './.gtnh-backup' <<<"$list"
  [ -z "$(grep '^overlay' <<<"$list")" ]
}
@test "backup create: no overlay/ means no .gtnh-overlay entries" {
  need_zstd
  rm -rf "$OVERLAY"
  run backup_create test
  [ "$status" -eq 0 ]
  f=$(find "$BACKUP_DIR" -name 'gtnh-*-test.tar.zst')
  [ -n "$f" ]
  [ -z "$(tar --use-compress-program=zstd -tf "$f" | grep gtnh-overlay)" ]
}
@test "backup restore --overlay: overlay comes back, the old one is moved aside" {
  need_zstd
  mkdir -p "$OVERLAY/mods" "$SERVER_DIR/World" "$REL_DIR/2.8.4"
  echo old > "$OVERLAY/mods/backed-up.jar"; echo w > "$SERVER_DIR/World/level.dat"
  state_set version 2.8.4
  backup_create test >/dev/null
  f=$(find "$BACKUP_DIR" -name 'gtnh-*-test.tar.zst')
  # change things after the backup
  rm -rf "$OVERLAY"; mkdir -p "$OVERLAY/mods"; echo new > "$OVERLAY/mods/later.jar"
  echo changed > "$SERVER_DIR/World/level.dat"
  build_instance() { echo "BUILD $1"; }
  server_stop() { :; }; server_start() { echo STARTED; }
  ensure_java() { :; }; fix_perms() { :; }
  resolve_target() { echo RESOLVE; }; fetch_release() { echo FETCH; }
  ASSUME_YES=1
  run backup_restore "$f" --overlay
  [ "$status" -eq 0 ]
  [[ $output == *"BUILD 2.8.4"* ]]
  [[ $output != *RESOLVE* && $output != *FETCH* && $output != *STARTED* ]]
  [ "$(cat "$OVERLAY/mods/backed-up.jar")" = old ]
  [ ! -e "$OVERLAY/mods/later.jar" ]
  ova=$(find "$GTNH_HOME" -maxdepth 1 -name 'overlay.pre-restore-*')
  [ "$(cat "$ova/mods/later.jar")" = new ]
  [ "$(cat "$SERVER_DIR/World/level.dat")" = w ]
  [ ! -e "$SERVER_DIR/.gtnh-overlay" ]
  [ -n "$(find "$GTNH_HOME" -maxdepth 1 -name 'server.pre-restore-*')" ]
  [ -f "$STATE/confirm-once" ]
}
@test "backup restore --overlay: backup without overlay fails, nothing moved" {
  need_zstd
  mkdir -p "$SERVER_DIR/World" "$REL_DIR/2.8.4"
  rm -rf "$OVERLAY"
  state_set version 2.8.4
  backup_create test >/dev/null
  f=$(find "$BACKUP_DIR" -name 'gtnh-*-test.tar.zst')
  mkdir -p "$OVERLAY"; echo keep > "$OVERLAY/marker"
  build_instance() { echo BUILD; }
  server_stop() { :; }; ensure_java() { :; }; fix_perms() { :; }
  ASSUME_YES=1
  run backup_restore "$f" --overlay
  [ "$status" -ne 0 ]
  [[ $output != *BUILD* ]]
  [ "$(cat "$OVERLAY/marker")" = keep ]
  [ -d "$SERVER_DIR/World" ]
}

# ------------------------------------------------------------ cmd_cleanup ---
@test "cleanup: without -y and without a terminal, pre-restore copies are kept" {
  prune_releases() { :; }
  mkdir -p "$GTNH_HOME/server.pre-restore-20260101-000000" "$GTNH_HOME/overlay.pre-restore-20260101-000000"
  ASSUME_YES=0
  run cmd_cleanup </dev/null
  [ "$status" -eq 0 ]
  [ -d "$GTNH_HOME/server.pre-restore-20260101-000000" ]
  [ -d "$GTNH_HOME/overlay.pre-restore-20260101-000000" ]
  [[ $output == *"Zostawiono"* ]]
}
@test "cleanup: with -y pre-restore copies are removed" {
  prune_releases() { :; }
  mkdir -p "$GTNH_HOME/server.pre-restore-20260101-000000" "$GTNH_HOME/overlay.pre-restore-20260101-000000"
  ASSUME_YES=1
  run cmd_cleanup </dev/null
  [ "$status" -eq 0 ]
  [ ! -e "$GTNH_HOME/server.pre-restore-20260101-000000" ]
  [ ! -e "$GTNH_HOME/overlay.pre-restore-20260101-000000" ]
}

# ------------------------------------------------------------- cmd_status ---
status_stubs() {  # <ActiveState> <SubState>
  SVC_ACTIVE=$1 SVC_SUB=$2
  systemctl() {
    [[ $1 == show && $2 == -p ]] || return 1
    case $3 in
      ActiveState) echo "$SVC_ACTIVE" ;;
      SubState) echo "$SVC_SUB" ;;
      MainPID) echo 0 ;;
      NRestarts) echo 3 ;;
      ActiveEnterTimestamp) echo "Mon 2026-12-21 10:00:00 UTC" ;;
      *) echo "" ;;
    esac
  }
  mem_total_mb() { echo 8192; }
  players_online() { echo 0; }
  hostname() { echo 10.0.0.5; }
}
@test "status: SubState auto-restart shows the crashed text" {
  status_stubs activating auto-restart
  run cmd_status
  [ "$status" -eq 0 ]
  [[ $output == *"padł, restartuje się"* ]]
  [[ $output == *"restartów dotąd: 3"* ]]
}
@test "status: activating without auto-restart is just starting" {
  status_stubs activating start
  run cmd_status --brief
  [ "$status" -eq 0 ]
  [[ $output != *"padł"* ]]
}

# ------------------------------------------------------------ mods disable ---
@test "mods disable: a pattern with a directory is rejected" {
  run cmd_mods disable mods/journeymap*
  [ "$status" -eq 1 ]
  [[ $output == *"bez katalogu"* ]]
  [ ! -s "$OVERLAY/mods-disabled.txt" ]
}
@test "mods disable: duplicate detected case-insensitively" {
  run cmd_mods disable 'journeymap*'
  [ "$status" -eq 0 ]
  run cmd_mods disable 'JOURNEYMAP*'
  [ "$status" -eq 0 ]
  [[ $output == *"Już wyłączony"* ]]
  [ "$(grep -c . "$OVERLAY/mods-disabled.txt")" -eq 1 ]
}

# ------------------------------------------------------------------- main ---
@test "main: unknown command exits 1 with the Polish message" {
  run main no-such-command
  [ "$status" -eq 1 ]
  [[ $output == *"Nieznane polecenie: no-such-command"* ]]
}

# spark profile: fake console that answers one chunk per j_read
prof_setup() {
  SERVER_DIR=$TMP/srv; mkdir -p "$SERVER_DIR/mods"
  running() { return 0; }
  j_init() { :; }
  send_cmd() { echo "SENT $*" >> "$TMP/sent"; }
  sleep() { :; }
  CHUNKS=("$@"); CI=0
  j_read() { J_NEW=${CHUNKS[$CI]:-}; CI=$((CI + 1)); }
}

@test "profile: needs spark in the mods folder" {
  prof_setup
  run cmd_profile 30
  [ "$status" -ne 0 ]
  [[ $output == *spark* ]]
}

@test "profile: starts spark with the timeout and prints the link" {
  prof_setup "[Server thread/INFO] [spark]: [⚡] Starting a new profiler" "" \
             "[⚡] Profiler stopped & upload complete!" "[⚡] https://spark.lucko.me/AbC123xyz"
  : > "$SERVER_DIR/mods/sparkNH-1.0.5.jar"
  run cmd_profile 30
  [ "$status" -eq 0 ]
  grep -qx 'SENT spark profiler start --timeout 30' "$TMP/sent"
  [[ $output == *"https://spark.lucko.me/AbC123xyz"* ]]
}

@test "profile: --local saves to a file; bad input and a running profiler are refused" {
  prof_setup "[⚡] Data has been written to: /opt/gtnh/server/config/spark/profile.sparkprofile"
  : > "$SERVER_DIR/mods/sparkNH-1.0.5.jar"
  run cmd_profile --local 20
  [ "$status" -eq 0 ]
  grep -q -- '--timeout 20 --save-to-file' "$TMP/sent"
  [[ $output == *"config/spark/profile.sparkprofile"* ]]
  run cmd_profile 5
  [ "$status" -ne 0 ]
  prof_setup "[⚡] A profiler is already running!"
  : > "$SERVER_DIR/mods/sparkNH-1.0.5.jar"
  run cmd_profile 30
  [ "$status" -ne 0 ]
  [[ $output == *cancel* ]]
}

@test "config tracking ignores runtime files, including spark's own config" {
  out=$(printf '%s\n' config/spark/config.json config/foo.cfg config/x/y.log 'config/new.cfg (nowy)' | config_filter_ignored)
  [ "$out" = "$(printf '%s\n' config/foo.cfg 'config/new.cfg (nowy)')" ]
}
