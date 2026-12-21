#!/usr/bin/env bats
# Update planning: mod identity, the pre-update report and stepwise paths.

setup() {
  TMP=$(mktemp -d)
  printf 'GTNH_HOME=%q\n' "$TMP/home" > "$TMP/gtnh.conf"
  export GTNH_CONF="$TMP/gtnh.conf"
  export GTNH_LANG=pl   # message assertions below check the Polish texts
  # shellcheck source=../../src/gtnh
  source "$BATS_TEST_DIRNAME/../../src/gtnh"
  set +u
  need_root() { :; }
  mkdir -p "$REL_DIR" "$STATE" "$SERVER_DIR" "$OVERLAY/mods" "$OVERLAY/config"
}

teardown() { rm -rf "$TMP"; }

mkpack() {  # <version> <jar…>
  local v=$1; shift
  mkdir -p "$REL_DIR/$v/mods" "$REL_DIR/$v/config"
  printf 'VERSION=%s\nJAVA_MAX=25\n' "$v" > "$REL_DIR/$v/.gtnh-release"
  local j; for j in "$@"; do : > "$REL_DIR/$v/mods/$j"; done
}

@test "mod_keys strips versions and lowercases" {
  out=$(printf '%s\n' GT5-Unofficial-5.09.51.400.jar journeymap-1.7.10-5.2.33-unlimited.jar \
        1.7.10/Baubles-Expanded-2.2.30-GTNH.jar gtnhlib-0.6.40.jar sharedprospecting-2.0.4.jar | mod_keys | cut -f1)
  [ "$out" = "$(printf '%s\n' gt5-unofficial journeymap baubles-expanded gtnhlib sharedprospecting)" ]
}

@test "report: pack mod diff, overlay duplicate, dead disable pattern" {
  mkpack 2.8.4 gtnhlib-0.5.0.jar oldmod-1.0.jar Botania-1.13.44-GTNH.jar
  mkpack 2.9.3 gtnhlib-0.6.40.jar Botania-1.13.44-GTNH.jar sparkNH-1.0.jar sharedprospecting-2.1.0.jar
  : > "$OVERLAY/mods/sharedprospecting-2.0.4.jar"
  : > "$OVERLAY/mods/my-private-mod-1.0.jar"
  printf '# comment\noldmod*\nbotania*\n' > "$OVERLAY/mods-disabled.txt"
  run update_report 2.8.4 2.9.3
  [ "$status" -eq 0 ]
  [[ $output == *"2 nowych, 1 usuniętych, 1 zaktualizowanych"* ]]
  [[ $output == *"+ sparkNH-1.0.jar"* ]]
  [[ $output == *"- oldmod-1.0.jar"* ]]
  [[ $output == *"overlay/mods/sharedprospecting-2.0.4.jar: paczka 2.9.3 zawiera już sharedprospecting-2.1.0.jar"* ]]
  [[ $output != *"my-private-mod"* ]]
  [[ $output == *"'oldmod*' nie pasuje"* ]]
  [[ $output != *"'botania*' nie pasuje"* ]]
  [[ $output == *"Do sprawdzenia: 2"* ]]
  grep -q 'gtnhlib-0.5.0.jar  →  gtnhlib-0.6.40.jar' "$STATE/update-plan-2.8.4-to-2.9.3.txt"
}

@test "report: whole-file config override of a file the pack changed or dropped" {
  mkpack 2.8.4; mkpack 2.9.3
  mkdir -p "$REL_DIR/2.8.4/config/GregTech" "$REL_DIR/2.9.3/config/GregTech" "$OVERLAY/config/GregTech"
  echo 'B:a=true' > "$REL_DIR/2.8.4/config/GregTech/GregTech.cfg"
  printf 'B:a=true\nB:new=false\n' > "$REL_DIR/2.9.3/config/GregTech/GregTech.cfg"
  echo 'B:a=false' > "$OVERLAY/config/GregTech/GregTech.cfg"
  echo 'x' > "$REL_DIR/2.8.4/config/Gone.cfg"; echo 'mine' > "$OVERLAY/config/Gone.cfg"
  echo 'same' > "$REL_DIR/2.8.4/config/Same.cfg"; echo 'same' > "$REL_DIR/2.9.3/config/Same.cfg"; echo 'mine' > "$OVERLAY/config/Same.cfg"
  run update_report 2.8.4 2.9.3
  [[ $output == *"overlay/config/GregTech/GregTech.cfg: paczka 2.9.3 zmienia ten plik"* ]]
  [[ $output == *"overlay/config/Gone.cfg: paczka 2.9.3 już nie ma tego pliku"* ]]
  [[ $output != *"Same.cfg"* ]]
}

@test "report: config-set key that disappeared" {
  mkpack 2.8.4; mkpack 2.9.3
  printf 'general {\n    B:kept=true\n}\n' > "$REL_DIR/2.9.3/config/x.cfg"
  printf 'config/x.cfg|kept|false\nconfig/x.cfg|renamed|1\nconfig/missing.cfg|k|1\n' > "$OVERLAY/config-set.txt"
  run update_report 2.8.4 2.9.3
  [[ $output == *"klucza 'renamed' nie ma już w config/x.cfg"* ]]
  [[ $output != *"'kept'"* ]]
  [[ $output != *"missing.cfg"* ]]
}

@test "report: clean overlay gives no warnings; changelog summary" {
  mkpack 2.8.4 a-1.jar; mkpack 2.9.3 a-2.jar
  printf '# New Mods: \n> * sparkNH\n# Updated - a - 1 --> 2\nstuff\n' > "$REL_DIR/2.9.3/changelog from 2.9.2 to 2.9.3.md"
  run update_report 2.8.4 2.9.3
  [[ $output == *"Brak konfliktów"* ]]
  [[ $output == *"# New Mods:"* ]]
  [[ $output == *"sparkNH"* ]]
  [[ $output == *"(1 modów zaktualizowanych)"* ]]
}

@test "steps: latest patch of every skipped major version" {
  pack_available() { case $1 in 2.8.[0-4]|2.7.[0-2]) return 0 ;; *) return 1 ;; esac; }
  [ "$(update_steps 2.7.2 2.9.3)" = 2.8.4 ]
  [ "$(update_steps 2.6.1 2.9.3)" = "$(printf '2.7.2\n2.8.4')" ]
  [ -z "$(update_steps 2.8.4 2.9.3)" ]
  [ -z "$(update_steps 1.9.0 2.9.3)" ]
}

@test "steps: a missing major version stops the update" {
  pack_available() { return 1; }
  run update_steps 2.7.2 2.9.3
  [ "$status" -eq 1 ]
  [[ $output == *"2.8.x"* ]]
}

@test "update: downgrade over an existing world needs --force" {
  state_set version 2.9.3
  mkdir -p "$SERVER_DIR/World"
  f="$TMP/GT_New_Horizons_2.8.4_Server_Java_17-25.zip"; : > "$f"
  fetch_release() { echo FETCHED; }
  run cmd_update -y "$f"
  [ "$status" -eq 1 ]
  [[ $output == *"gtnh rollback"* ]]
  [[ $output != *FETCHED* ]]
}

@test "update: --dry-run fetches and reports but builds nothing" {
  state_set version 2.8.4
  mkpack 2.8.4 a-1.jar; mkpack 2.9.3 a-2.jar
  f="$TMP/GT_New_Horizons_2.9.3_Server_Java_17-26.zip"; : > "$f"
  build_instance() { echo BUILT; }
  server_stop() { echo STOPPED; }
  backup_create() { echo BACKUP; }
  run cmd_update --dry-run "$f"
  [ "$status" -eq 0 ]
  [[ $output == *"Plan aktualizacji: GTNH 2.8.4 → 2.9.3"* ]]
  [[ $output == *"nic nie zmieniono"* ]]
  [[ $output != *BUILT* && $output != *STOPPED* && $output != *BACKUP* ]]
  [ "$(state_get version)" = 2.8.4 ]
}

@test "pack versions: beta < RC < release" {
  pack_ver_lt 2.9.0-beta-2 2.9.0-RC-1
  pack_ver_lt 2.9.0-beta-2 2.9.0-beta-10
  pack_ver_lt 2.9.0-RC-1 2.9.0
  pack_ver_lt 2.8.4 2.9.0-beta-1
  ! pack_ver_lt 2.9.0 2.9.0-RC-1
  ! pack_ver_lt 2.9.0-RC-1 2.9.0-beta-3
}

# Fake download server: the listed paths exist, everything else is a 404.
fake_server() {
  EXIST=("$@")
  curl() {
    local a u=""; for a in "$@"; do [[ $a == http* ]] && u=$a; done
    if [[ $u == "$DOWNLOADS_PAGE" ]]; then
      echo '<a href="https://x/GT_New_Horizons_2.8.4_Server_Java_17-21.zip">'; return 0
    fi
    local e; for e in "${EXIST[@]}"; do [[ $u == "$PACK_BASE_URL/$e" ]] && return 0; done
    return 22
  }
}

@test "beta channel: newest RC of the next minor version, else the newest beta" {
  fake_server betas/GT_New_Horizons_2.9.0-beta-1_Server_Java_17-25.zip \
              betas/GT_New_Horizons_2.9.0-beta-2_Server_Java_17-25.zip \
              betas/GT_New_Horizons_2.9.0-RC-1_Server_Java_17-26.zip
  resolve_target beta
  [ "$T_VER" = 2.9.0-RC-1 ]
  [ "$T_URL" = "$PACK_BASE_URL/betas/GT_New_Horizons_2.9.0-RC-1_Server_Java_17-26.zip" ]
  [ "$T_JAVA_MAX" = 26 ]
  fake_server betas/GT_New_Horizons_2.9.0-beta-1_Server_Java_17-25.zip \
              betas/GT_New_Horizons_2.9.0-beta-2_Server_Java_17-25.zip
  PACK_CHANNEL=beta resolve_target latest
  [ "$T_VER" = 2.9.0-beta-2 ]
}

@test "beta channel without pre-releases stays on the stable release; stable ignores betas" {
  fake_server betas/GT_New_Horizons_2.9.0-beta-1_Server_Java_17-25.zip
  resolve_target latest
  [ "$T_VER" = 2.8.4 ]
  fake_server
  PACK_CHANNEL=beta resolve_target latest
  [ "$T_VER" = 2.8.4 ]
}

@test "an explicit pre-release version is found under betas/" {
  fake_server betas/GT_New_Horizons_2.9.0-beta-2_Server_Java_17-25.zip
  resolve_target 2.9.0-beta-2
  [ "$T_URL" = "$PACK_BASE_URL/betas/GT_New_Horizons_2.9.0-beta-2_Server_Java_17-25.zip" ]
  run resolve_target '2.9.0/../x'
  [ "$status" -ne 0 ]
}

# Automatic update: stubs for the parts that touch the network and systemd.
au_setup() {
  GTNH_USER=$(id -un)
  printf '%s\n' "$1" > "$STATE/version"
  NEXT=$2 UPD_RC=${3:-0} START_RC=${4:-0}
  running() { return 0; }
  resolve_target() { T_VER=$NEXT; }
  cmd_update() {
    echo "UPDATE $*"
    [[ $UPD_RC == dl ]] && return 1        # failed before touching the server
    : > "$BACKUP_DIR/gtnh-20990101-000000-$(cat "$STATE/version")-update.tar.zst"
    printf '%s\n' "$NEXT" > "$STATE/version"
    return "$UPD_RC"
  }
  server_start() { echo START; return "$START_RC"; }
  server_stop() { :; }
  cmd_rollback() { echo ROLLBACK; printf '%s\n' "$CUR0" > "$STATE/version"; }
  CUR0=$1
  mkdir -p "$BACKUP_DIR"
}

@test "autoupdate: a patch release is installed and the server checked" {
  au_setup 2.9.2 2.9.3
  run cmd__autoupdate
  [ "$status" -eq 0 ]
  [[ $output == *"UPDATE --no-start 2.9.3"* ]]
  [[ $output == *START* ]]
  [[ $output != *ROLLBACK* ]]
  [ "$(cat "$STATE/version")" = 2.9.3 ]
}

@test "autoupdate: up to date, or a new version line, changes nothing" {
  au_setup 2.9.3 2.9.3
  run cmd__autoupdate
  [ "$status" -eq 0 ]; [[ $output != *UPDATE* ]]
  au_setup 2.8.4 2.9.3
  run cmd__autoupdate
  [ "$status" -eq 0 ]; [[ $output != *UPDATE* ]]
  [[ $output == *"gtnh update --dry-run"* ]]
}

@test "autoupdate: a version that does not start is rolled back and not retried" {
  au_setup 2.9.2 2.9.3 0 1
  run cmd__autoupdate
  [ "$status" -eq 1 ]
  [[ $output == *ROLLBACK* ]]
  [ "$(cat "$STATE/version")" = 2.9.2 ]
  [ "$(cat "$STATE/autoupdate-failed")" = 2.9.3 ]
  au_setup 2.9.2 2.9.3
  run cmd__autoupdate
  [ "$status" -eq 0 ]; [[ $output != *UPDATE* ]]
}

@test "autoupdate: a download error neither rolls back nor blocks the next try" {
  au_setup 2.9.2 2.9.3 dl
  run cmd__autoupdate
  [ "$status" -eq 1 ]
  [[ $output != *ROLLBACK* ]]
  [ ! -e "$STATE/autoupdate-failed" ]
  [ "$(cat "$STATE/version")" = 2.9.2 ]
}

@test "autoupdate: skipped while the server is stopped" {
  au_setup 2.9.2 2.9.3
  running() { return 1; }
  run cmd__autoupdate
  [ "$status" -eq 0 ]; [[ $output != *UPDATE* ]]
}

@test "update --reinstall: same version again, but never a downgrade" {
  printf '2.9.3\n' > "$STATE/version"
  resolve_target() { T_VER=${1:-2.9.3}; [[ $T_VER == latest ]] && T_VER=2.9.3; return 0; }
  fetch_release() { echo FETCH; return 1; }
  run cmd_update 2.9.3
  [ "$status" -eq 0 ]; [[ $output != *FETCH* ]]
  run cmd_update --reinstall 2.9.3
  [[ $output == *FETCH* ]]
  mkdir -p "$(world_dir)"
  run cmd_update --reinstall 2.9.2
  [ "$status" -ne 0 ]; [[ $output != *FETCH* ]]
  [[ $output == *"gtnh rollback"* ]]
}

@test "update history: tab-separated lines, newest last, at most 50" {
  local i
  for i in $(seq 1 55); do history_add 2.9.$i 2.9.$((i + 1)) ok; done
  [ "$(wc -l < "$STATE/update-history")" -eq 50 ]
  tail -n1 "$STATE/update-history" | grep -qP '^\d+\t2\.9\.55\t2\.9\.56\tok\tmanual$'
  head -n1 "$STATE/update-history" | grep -qP '\t2\.9\.6\t'
}

@test "autoupdate: history records the failure and the rollback as auto" {
  au_setup 2.9.2 2.9.3 0 1
  cmd_rollback() { echo ROLLBACK; printf '%s\n' "$CUR0" > "$STATE/version"; history_add 2.9.3 2.9.2 rollback; }
  run cmd__autoupdate
  [ "$status" -eq 1 ]
  grep -qP '\t2\.9\.2\t2\.9\.3\tfail\tauto$' "$STATE/update-history"
  grep -qP '\t2\.9\.3\t2\.9\.2\trollback\tauto$' "$STATE/update-history"
}

@test "backup prune keeps the rollback backup of the previous version" {
  mkdir -p "$BACKUP_DIR"
  state_set previous_version 2.9.2
  BACKUP_KEEP_UPDATE=2
  : > "$BACKUP_DIR/gtnh-20990101-000000-2.9.2-update.tar.zst"
  : > "$BACKUP_DIR/gtnh-20990102-000000-2.9.3-update.tar.zst"
  : > "$BACKUP_DIR/gtnh-20990103-000000-2.9.3-update.tar.zst"
  : > "$BACKUP_DIR/gtnh-20990104-000000-2.9.3-update.tar.zst"
  local i; for i in $(seq 10 23); do mkdir -p "$BACKUP_DIR/config-changes-209901${i}-000000-abcd"; done
  backup_prune >/dev/null 2>&1
  [ -f "$BACKUP_DIR/gtnh-20990101-000000-2.9.2-update.tar.zst" ]
  [ ! -f "$BACKUP_DIR/gtnh-20990102-000000-2.9.3-update.tar.zst" ]
  [ -f "$BACKUP_DIR/gtnh-20990104-000000-2.9.3-update.tar.zst" ]
  [ "$(find "$BACKUP_DIR" -maxdepth 1 -name 'config-changes-*' | wc -l)" -eq 10 ]
  [ -d "$BACKUP_DIR/config-changes-20990123-000000-abcd" ]
}
