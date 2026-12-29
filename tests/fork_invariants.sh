#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
CORE="$ROOT/wrt_core"

[[ -x "$ROOT/build.sh" ]] || { echo "FAIL: build.sh must remain executable" >&2; exit 1; }
[[ -x "$CORE/update.sh" ]] || { echo "FAIL: update.sh must remain executable" >&2; exit 1; }

fail() {
    echo "FAIL: $*" >&2
    exit 1
}
pass() {
    echo "PASS: $*"
}

for file in jdcloud_ipq60xx_immwrt.ini jdcloud_ipq60xx_libwrt.ini; do
    grep -Fq "re_ss_01_custom" "$CORE/compilecfg/$file" ||
        fail "$file no longer includes re_ss_01_custom"
done
[[ -f "$CORE/deconfig/common/re_ss_01_custom.config" ]] || fail "JDCloud custom fragment missing"
grep -Fq "CONFIG_PACKAGE_luci-app-openclash=y" "$CORE/deconfig/common/re_ss_01_custom.config" ||
    fail "OpenClash selection missing from JDCloud custom fragment"
grep -Fq "CONFIG_PACKAGE_shadow-useradd=y" "$CORE/deconfig/common/re_ss_01_custom.config" ||
    fail "shadow-useradd selection missing from JDCloud custom fragment"
pass "JDCloud profiles retain their local plugin fragment"

grep -Fq "luci-app-openclash" "$CORE/modules/custom_feed.sh" || fail "OpenClash source missing"
grep -Fq "immortalwrt/homeproxy.git" "$CORE/modules/custom_feed.sh" || fail "HomeProxy source missing"
grep -Fq "nikkinikki-org/OpenWrt-nikki.git" "$CORE/modules/custom_feed.sh" || fail "Nikki source missing"
grep -Fq "weicaixian86/luci-app-vnt2cli.git" "$CORE/modules/custom_feed.sh" || fail "VNT2 source missing"
for package in luci-app-openclash luci-app-homeproxy luci-app-vnt2cli luci-app-nikki; do
    grep -Fq "$package" "$CORE/modules/verify.sh" || fail "$package post-install verification missing"
done
pass "OpenClash, HomeProxy, Nikki and VNT2 feed sources remain protected"

[[ ! -e "$ROOT/.github/workflows/build_ffmpeg.yml" ]] || fail "obsolete standalone FFmpeg workflow remains"
if grep -R -Fq "CONFIG_PACKAGE_ffmpeg=m" "$CORE/deconfig"; then
    fail "obsolete standalone FFmpeg module selection remains in firmware configs"
fi
for file in jdcloud_ipq60xx_immwrt.ini jdcloud_ipq60xx_libwrt.ini; do
    grep -Fq "ffmpeg_" "$CORE/compilecfg/$file" || fail "$file does not select its FFmpeg profile"
done
grep -Fq "CONFIG_PACKAGE_ffmpeg=y" "$CORE/deconfig/common/ffmpeg_immwrt.config" || fail "ImmortalWrt FFmpeg CLI missing"
grep -Fq "CONFIG_PACKAGE_ffprobe=y" "$CORE/deconfig/common/ffmpeg_immwrt.config" || fail "ImmortalWrt ffprobe missing"
grep -Fq "CONFIG_FFMPEG_MUXER_matroska=y" "$CORE/deconfig/common/ffmpeg_immwrt.config" || fail "ImmortalWrt Matroska muxer missing"
grep -Fq "CONFIG_FFMPEG_MUXER_aac=y" "$CORE/deconfig/common/ffmpeg_immwrt.config" || fail "ImmortalWrt AAC muxer missing"
grep -Fq "CONFIG_FFMPEG_MUXER_flac=y" "$CORE/deconfig/common/ffmpeg_immwrt.config" || fail "ImmortalWrt FLAC muxer missing"
grep -Fq "CONFIG_FFMPEG_MUXER_wav=y" "$CORE/deconfig/common/ffmpeg_immwrt.config" || fail "ImmortalWrt WAV muxer missing"
grep -Fq "CONFIG_PACKAGE_libffmpeg-custom=y" "$CORE/deconfig/common/ffmpeg_libwrt.config" || fail "LibWrt custom FFmpeg library missing"
grep -Fq "CONFIG_FFMPEG_CUSTOM_PROGRAMS=y" "$CORE/deconfig/common/ffmpeg_libwrt.config" || fail "LibWrt FFmpeg/ffprobe programs missing"
grep -Fq "CONFIG_FFMPEG_CUSTOM_MUXER_webm=y" "$CORE/deconfig/common/ffmpeg_libwrt.config" || fail "LibWrt WebM muxer missing"
grep -Fq "CONFIG_FFMPEG_CUSTOM_MUXER_aac=y" "$CORE/deconfig/common/ffmpeg_libwrt.config" || fail "LibWrt AAC muxer missing"
grep -Fq "CONFIG_FFMPEG_CUSTOM_MUXER_flac=y" "$CORE/deconfig/common/ffmpeg_libwrt.config" || fail "LibWrt FLAC muxer missing"
grep -Fq "CONFIG_FFMPEG_CUSTOM_MUXER_wav=y" "$CORE/deconfig/common/ffmpeg_libwrt.config" || fail "LibWrt WAV muxer missing"
! grep -Fq "CONFIG_PACKAGE_ffmpeg=m" "$CORE/deconfig/common/compile_base.config" || fail "global FFmpeg module selection remains"
python3 "$CORE/ci/patch_ffmpeg_components.py" --self-test
python3 "$CORE/ci/audit_ffmpeg_ipk_dependencies.py" --self-test
grep -Fq "audit_ffmpeg_ipk_dependencies.py" "$ROOT/.github/workflows/ffmpeg-package-only.yml" || fail "FFmpeg package workflow does not run dependency closure audit"
for option in --enable-swresample --disable-avdevice --disable-avfilter --disable-swscale; do
    grep -Fq -- "$option" "$CORE/ci/patch_ffmpeg_components.py" || fail "lean FFmpeg recipe option missing: $option"
done
grep -Fq "patch_legacy_install_rules" "$CORE/ci/patch_ffmpeg_components.py" || fail "LibWrt legacy install-rule pruning missing"
[[ -f "$ROOT/.github/workflows/ffmpeg-package-only.yml" ]] || fail "manual FFmpeg package-only workflow missing"
grep -Fq "workflow_dispatch:" "$ROOT/.github/workflows/ffmpeg-package-only.yml" || fail "FFmpeg package-only workflow is not manual"
if grep -Eq '^  (push|pull_request):' "$ROOT/.github/workflows/ffmpeg-package-only.yml"; then
    fail "FFmpeg package-only workflow must not run automatically"
fi
pass "Standalone FFmpeg IPK is retired; IPQ60xx uses trimmed profiles and manual package-only validation"

grep -Fq "CONFIG_PACKAGE_block-mount=y" "$CORE/deconfig/common/usb.config" || fail "USB block-mount missing"
grep -Fq "CONFIG_PACKAGE_block-mount=y" "$CORE/deconfig/common/emmc.config" || fail "eMMC block-mount missing"
grep -Fq "CONFIG_PACKAGE_luci-app-usteer-plus=y" "$CORE/deconfig/common/nss.config" || fail "NSS usteer-plus missing"
! grep -Fq "CONFIG_PACKAGE_luci-app-usteer=y" "$CORE/deconfig/common/nss.config" || fail "legacy NSS usteer package remains"
grep -Fq "CONFIG_PACKAGE_luci-app-usteer-plus=y" "$CORE/deconfig/common/nssppe.config" || fail "NSS/PPE usteer-plus missing"
! grep -Fq "CONFIG_PACKAGE_luci-app-usteer=y" "$CORE/deconfig/common/nssppe.config" || fail "legacy NSS/PPE usteer package remains"
grep -Fq "luci-app-usteer-plus" "$CORE/modules/verify.sh" || fail "usteer-plus post-install verification missing"
grep -Fq "CONFIG_PACKAGE_luci-theme-vantage=y" "$CORE/deconfig/common/compile_base.config" || fail "Vantage theme missing"
pass "Storage, usteer and Vantage baseline selections remain enabled"

grep -Fq "ipq40xx|ipq806x" "$CORE/files/misc/tempinfo" || fail "legacy temperature path support missing"
pass "Legacy IPQ40xx/IPQ806x temperature handling remains in place"
