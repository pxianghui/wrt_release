#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
CORE="$ROOT/wrt_core"

fail() {
    echo "FAIL: $*" >&2
    exit 1
}
pass() {
    echo "PASS: $*"
}

for file in jdcloud_ipq60xx_immwrt.ini jdcloud_ipq60xx_libwrt.ini; do
    grep -Eq '^CONFIG_FRAGMENTS=.*re_ss_01_custom' "$CORE/compilecfg/$file" ||
        fail "$file no longer includes re_ss_01_custom"
done
[[ -f "$CORE/deconfig/common/re_ss_01_custom.config" ]] || fail "JDCloud custom fragment missing"
grep -q '^CONFIG_PACKAGE_luci-app-openclash=y$' "$CORE/deconfig/common/re_ss_01_custom.config" ||
    fail "OpenClash selection missing from JDCloud custom fragment"
grep -q '^CONFIG_PACKAGE_shadow-useradd=y$' "$CORE/deconfig/common/re_ss_01_custom.config" ||
    fail "shadow-useradd selection missing from JDCloud custom fragment"
pass "JDCloud profiles retain their local plugin fragment"

grep -q 'luci-app-openclash' "$CORE/modules/custom_feed.sh" || fail "OpenClash source missing"
grep -q 'immortalwrt/homeproxy.git' "$CORE/modules/custom_feed.sh" || fail "HomeProxy source missing"
grep -q 'nikkinikki-org/OpenWrt-nikki.git' "$CORE/modules/custom_feed.sh" || fail "Nikki source missing"
grep -q 'weicaixian86/luci-app-vnt2cli.git' "$CORE/modules/custom_feed.sh" || fail "VNT2 source missing"
for package in luci-app-openclash luci-app-homeproxy luci-app-vnt2cli luci-app-nikki; do
    grep -q "$package" "$CORE/modules/verify.sh" || fail "$package post-install verification missing"
done
pass "OpenClash, HomeProxy, Nikki and VNT2 feed sources remain protected"

[[ -f "$ROOT/.github/workflows/build_ffmpeg.yml" ]] || fail "FFmpeg workflow bootstrap missing"
grep -q '^CONFIG_PACKAGE_ffmpeg=m

grep -q '^CONFIG_PACKAGE_block-mount=y$' "$CORE/deconfig/common/usb.config" || fail "USB block-mount missing"
grep -q '^CONFIG_PACKAGE_block-mount=y$' "$CORE/deconfig/common/emmc.config" || fail "eMMC block-mount missing"
grep -q '^CONFIG_PACKAGE_luci-app-usteer=y$' "$CORE/deconfig/common/nss.config" || fail "NSS usteer missing"
grep -q '^CONFIG_PACKAGE_luci-app-usteer=y$' "$CORE/deconfig/common/nssppe.config" || fail "NSS/PPE usteer missing"
grep -q '^CONFIG_PACKAGE_luci-theme-vantage=y$' "$CORE/deconfig/common/compile_base.config" || fail "Vantage theme missing"
pass "Storage, usteer and Vantage baseline selections remain enabled"

grep -q 'ipq40xx|ipq806x' "$CORE/files/misc/tempinfo" || fail "legacy temperature path support missing"
pass "Legacy IPQ40xx/IPQ806x temperature handling remains in place"
 "$CORE/deconfig/common/re_ss_01_custom.config" ||
    fail "standalone FFmpeg package selection missing"
pass "Main retains FFmpeg=m selection and the workflow bootstrap; full builder remains in its pending feature PR"

grep -q '^CONFIG_PACKAGE_block-mount=y$' "$CORE/deconfig/common/usb.config" || fail "USB block-mount missing"
grep -q '^CONFIG_PACKAGE_block-mount=y$' "$CORE/deconfig/common/emmc.config" || fail "eMMC block-mount missing"
grep -q '^CONFIG_PACKAGE_luci-app-usteer=y$' "$CORE/deconfig/common/nss.config" || fail "NSS usteer missing"
grep -q '^CONFIG_PACKAGE_luci-app-usteer=y$' "$CORE/deconfig/common/nssppe.config" || fail "NSS/PPE usteer missing"
grep -q '^CONFIG_PACKAGE_luci-theme-vantage=y$' "$CORE/deconfig/common/compile_base.config" || fail "Vantage theme missing"
pass "Storage, usteer and Vantage baseline selections remain enabled"

grep -q 'ipq40xx|ipq806x' "$CORE/files/misc/tempinfo" || fail "legacy temperature path support missing"
pass "Legacy IPQ40xx/IPQ806x temperature handling remains in place"
