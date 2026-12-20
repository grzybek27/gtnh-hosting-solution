#!/usr/bin/env bats
# Message language of src/gtnh: English by default, Polish on request, and
# every _t format string has a Polish translation in PL_MSG (and vice versa).

GTNH="$BATS_TEST_DIRNAME/../../src/gtnh"

setup() {
  TMP=$(mktemp -d)
  printf 'GTNH_HOME=%q\n' "$TMP/home" > "$TMP/gtnh.conf"
  export GTNH_CONF="$TMP/gtnh.conf"
}

teardown() { rm -rf "$TMP"; }

# lang_of [VAR=value…] → prints GTNH_I18N after sourcing src/gtnh in a clean
# environment (no inherited GTNH_LANG / LANG / LC_*).
lang_of() {
  env -u GTNH_LANG -u LANG -u LC_ALL -u LC_MESSAGES "$@" \
    bash -c 'source "$1"; printf %s "$GTNH_I18N"' _ "$GTNH"
}

# Format strings that are built at run time and so cannot be found as a
# literal `_t '…'` in the source. Keep this list explicit; it is empty today.
DYNAMIC_FORMATS=()

# Literal first arguments of every _t call (comment lines skipped), one per line.
# Single-quoted literals are taken as is; double-quoted ones must not contain
# anything bash would expand or unescape ($, `, \), so they are literal too.
source_formats() {
  grep -vE '^[[:space:]]*#' "$GTNH" \
    | grep -oP "\\b_t '\\K[^']*(?=')|\\b_t \"\\K[^\"]*(?=\")"
}

# ------------------------------------------------------------ (a) default ---
@test "English by default: GTNH_LANG and LANG unset" {
  [ "$(lang_of)" = en ]
}

@test "English by default: LANG=C.UTF-8" {
  [ "$(lang_of LANG=C.UTF-8)" = en ]
  [ "$(lang_of LANG=C.UTF-8 GTNH_LANG=auto)" = en ]
}

@test "English: GTNH_LANG=en wins over a Polish locale" {
  [ "$(lang_of LANG=pl_PL.UTF-8 GTNH_LANG=en)" = en ]
}

@test "English output: help and messages" {
  run env -u GTNH_LANG -u LANG -u LC_ALL -u LC_MESSAGES bash "$GTNH" help
  [ "$status" -eq 0 ]
  [[ $output == *"GT New Horizons server manager"* ]]
  [[ $output == *"interactive menu"* ]]
  [[ $output != *"menu interaktywne"* ]]
  out=$(env -u GTNH_LANG -u LANG bash -c 'source "$1"; _t "Backup ready: %s" 2.1G' _ "$GTNH")
  [ "$out" = "Backup ready: 2.1G" ]
}

# ------------------------------------------------------------- (b) Polish ---
@test "Polish: GTNH_LANG=pl" {
  [ "$(lang_of GTNH_LANG=pl)" = pl ]
  [ "$(lang_of GTNH_LANG=pl LANG=C.UTF-8)" = pl ]
}

@test "Polish: GTNH_LANG=auto with LANG=pl_PL.UTF-8" {
  [ "$(lang_of GTNH_LANG=auto LANG=pl_PL.UTF-8)" = pl ]
  [ "$(lang_of LANG=pl_PL.UTF-8)" = pl ]
}

@test "Polish: GTNH_LANG=pl in the config file" {
  echo 'GTNH_LANG=pl' >> "$GTNH_CONF"
  [ "$(lang_of)" = pl ]
}

@test "Polish output: help and messages" {
  run env GTNH_LANG=pl bash "$GTNH" help
  [ "$status" -eq 0 ]
  [[ $output == *"menedżer serwera GT New Horizons"* ]]
  [[ $output == *"menu interaktywne"* ]]
  out=$(GTNH_LANG=pl bash -c 'source "$1"; _t "Backup ready: %s" 2.1G' _ "$GTNH")
  [ "$out" = "Backup gotowy: 2.1G" ]
}

@test "Polish: translations survive sourcing from inside a function" {
  # bats setup() sources src/gtnh in a function; PL_MSG must stay global.
  out=$(GTNH_LANG=pl bash -c 'load() { source "$1"; }; load "$1"; _t "Server ready."' _ "$GTNH")
  [ "$out" = "Serwer gotowy." ]
}

@test "Polish: an untranslated format falls back to English" {
  out=$(GTNH_LANG=pl bash -c 'source "$1"; _t "no such message %s" x' _ "$GTNH")
  [ "$out" = "no such message x" ]
}

# -------------------------------------------------------- (c) consistency ---
@test "every _t call has a literal format string" {
  # `_t` followed by anything but a quote would hide its format from this test.
  bad=$(grep -vE '^[[:space:]]*#' "$GTNH" | grep -nP "\\b_t\\s+(?!['\"])" || true)
  [ -z "$bad" ] || { echo "non-literal _t: $bad"; return 1; }
  # double-quoted literals must not contain $ ` \ (single-quoted may hold \n)
  bad=$(grep -vE '^[[:space:]]*#' "$GTNH" | grep -oP '\b_t "\K[^"]*(?=")' | grep -E '[$`\\]' || true)
  [ -z "$bad" ] || { echo "expanding double-quoted format: $bad"; return 1; }
}

@test "every _t format has a PL_MSG entry" {
  # shellcheck source=../../src/gtnh
  source "$GTNH"
  local f missing=()
  while IFS= read -r f; do
    [[ -n ${PL_MSG[$f]+x} ]] || missing+=("$f")
  done < <(source_formats | sort -u)
  for f in "${DYNAMIC_FORMATS[@]}"; do [[ -n ${PL_MSG[$f]+x} ]] || missing+=("$f"); done
  (( ${#missing[@]} == 0 )) || { printf 'no translation: %s\n' "${missing[@]}"; return 1; }
}

@test "every PL_MSG key is used" {
  # shellcheck source=../../src/gtnh
  source "$GTNH"
  local -A used=()
  local f unused=()
  while IFS= read -r f; do used[$f]=1; done < <(source_formats)
  for f in "${DYNAMIC_FORMATS[@]}"; do used[$f]=1; done
  for f in "${!PL_MSG[@]}"; do [[ -n ${used[$f]+x} ]] || unused+=("$f"); done
  (( ${#unused[@]} == 0 )) || { printf 'unused translation: %s\n' "${unused[@]}"; return 1; }
}

@test "PL_MSG has a reasonable number of entries" {
  # shellcheck source=../../src/gtnh
  source "$GTNH"
  (( ${#PL_MSG[@]} > 200 ))
}

# ---------------------------------------------------- (d) format arguments ---
# Conversion specifiers in order, after dropping literal %%: "%s %d" → "sd".
specs() { local s=${1//%%/}; grep -oE '%[sd]' <<<"$s" | tr -d '%\n'; }

@test "every PL_MSG pair has the same %s/%d sequence" {
  # shellcheck source=../../src/gtnh
  source "$GTNH"
  local k bad=()
  for k in "${!PL_MSG[@]}"; do
    [[ $(specs "$k") == "$(specs "${PL_MSG[$k]}")" ]] || bad+=("$k  ⇢  ${PL_MSG[$k]}")
  done
  (( ${#bad[@]} == 0 )) || { printf 'mismatch: %s\n' "${bad[@]}"; return 1; }
}

@test "no format uses a conversion other than %s, %d or %%" {
  # shellcheck source=../../src/gtnh
  source "$GTNH"
  local k bad=()
  for k in "${!PL_MSG[@]}" "${PL_MSG[@]}"; do
    local s=${k//%%/}
    grep -qE '%[^sd]|%$' <<<"$s" && bad+=("$k")
  done
  (( ${#bad[@]} == 0 )) || { printf 'bad conversion: %s\n' "${bad[@]}"; return 1; }
}
