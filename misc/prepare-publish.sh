#!/usr/bin/env bash
# =============================================================================
#  prepare-publish.sh — point the project at your GitHub repository and
#  embed your minisign public key. Run once before the first release.
#
#    misc/prepare-publish.sh OWNER/REPO [minisign.pub] [author]
#
#  Replaces the CHANGE_ME placeholders in ct/, install/, misc/, src/gtnh and
#  both READMEs. Safe to re-run: only CHANGE_ME placeholders are touched.
# =============================================================================
set -Eeuo pipefail
cd "$(dirname "$0")/.."

die() { echo "error: $*" >&2; exit 1; }

REPO=${1:-}
PUB=${2:-}
AUTHOR=${3:-}
[[ $REPO =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die "usage: $0 OWNER/REPO [minisign.pub] [author]"

FILES=(ct/gtnh.sh install/gtnh-install.sh misc/gtnh-standalone.sh src/gtnh README.md README.pl.md)
for f in "${FILES[@]}"; do [[ -f $f ]] || die "missing $f"; done

# repository paths (raw URLs and README links)
sed -i "s#CHANGE_ME/gtnh-proxmox#${REPO}#g" "${FILES[@]}"

if [[ -n $AUTHOR ]]; then
  [[ $AUTHOR != *[\#\&\\]* ]] || die "author must not contain # & or \\"
  sed -i "s#^\(\# Author: \)CHANGE_ME\$#\1${AUTHOR}#" ct/gtnh.sh install/gtnh-install.sh
fi

if [[ -n $PUB ]]; then
  [[ -f $PUB ]] || die "no such file: $PUB"
  key=$(grep -v '^untrusted comment:' "$PUB" | head -n1 | tr -d '\r[:space:]')
  [[ $key =~ ^RW[A-Za-z0-9+/=]{40,}$ ]] || die "$PUB does not look like a minisign public key"
  sed -i "s#^SIGN_PUBKEY=\"CHANGE_ME\"\$#SIGN_PUBKEY=\"${key}\"#" src/gtnh
  grep -q "^SIGN_PUBKEY=\"${key}\"\$" src/gtnh || die "SIGN_PUBKEY line not found in src/gtnh"
fi

echo "Remaining placeholders:"
grep -rn --include='*.sh' --include='*.md' --include=gtnh CHANGE_ME ct install misc src README.md README.pl.md \
  | grep -v 'misc/prepare-publish.sh' | grep -v '\*CHANGE_ME\*\|CHANGE_ME/\*' || echo "  none"
