#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
SOURCE="$WORK/source"
RELATIVE="package/network/config/wifi-scripts/files/lib/wifi/mac80211.uc"
mkdir -p "$SOURCE/${RELATIVE%/*}"
cp "$ROOT/tests/fixtures/vikingyfy-owrt-mac80211.uc" "$SOURCE/$RELATIVE"

(
    cd "$SOURCE"
    patch --dry-run --batch --fuzz=0 -p1 < "$ROOT/wrt_core/patches/vikingyfy-mac80211-early-wifi-defaults.patch"
    patch --batch --fuzz=0 -p1 < "$ROOT/wrt_core/patches/vikingyfy-mac80211-early-wifi-defaults.patch"
    grep -Fq 'let created = [];' "$RELATIVE"
    grep -Fq "'/usr/libexec/992_set-wifi-uci.sh', '--hotplug'" "$RELATIVE"
    patch --dry-run --reverse --batch --fuzz=0 -p1 < "$ROOT/wrt_core/patches/vikingyfy-mac80211-early-wifi-defaults.patch"
    patch --reverse --batch --fuzz=0 -p1 < "$ROOT/wrt_core/patches/vikingyfy-mac80211-early-wifi-defaults.patch"
)
cmp "$SOURCE/$RELATIVE" "$ROOT/tests/fixtures/vikingyfy-owrt-mac80211.uc"
echo "PASS: VIKINGYFY mac80211 patch applies with zero fuzz, reverses cleanly, and preserves source fixture"
