#!/usr/bin/env bash
set -Eeuo pipefail
REPO_ROOT="$(cd "$(dirname "$0")" && pwd -P)"
DEVICE="${1:-jdcloud_ipq60xx_immwrt}"
EXPECTED_ARCH="aarch64_cortex-a53"
if [[ "$DEVICE" != "jdcloud_ipq60xx_immwrt" ]]; then
    echo "Only jdcloud_ipq60xx_immwrt (RE-SS-01 / IPQ60xx) is supported." >&2
    exit 2
fi
INI_FILE="$REPO_ROOT/wrt_core/compilecfg/$DEVICE.ini"
[[ -f "$INI_FILE" ]] || { echo "Missing device ini: $INI_FILE" >&2; exit 2; }
BUILD_DIR_VALUE="$(awk -F= '$1 == "BUILD_DIR" { print $2; exit }' "$INI_FILE")"
[[ -n "$BUILD_DIR_VALUE" ]] || { echo "BUILD_DIR is not set in $INI_FILE" >&2; exit 2; }
resolve_build_root() {
    if [[ -d "$REPO_ROOT/action_build" ]]; then
        BUILD_ROOT="$REPO_ROOT/action_build"
    elif [[ "$BUILD_DIR_VALUE" = /* ]]; then
        BUILD_ROOT="$BUILD_DIR_VALUE"
    else
        BUILD_ROOT="$REPO_ROOT/$BUILD_DIR_VALUE"
    fi
}
resolve_build_root
BACKUP_CONFIG=""
if [[ -f "$BUILD_ROOT/.config" ]]; then
    BACKUP_CONFIG="$(mktemp)"
    cp -p "$BUILD_ROOT/.config" "$BACKUP_CONFIG"
fi
restore_config() {
    local status=$?
    if [[ -n "$BACKUP_CONFIG" ]]; then
        cp -p "$BACKUP_CONFIG" "$BUILD_ROOT/.config"
        rm -f "$BACKUP_CONFIG"
    fi
    exit "$status"
}
trap restore_config EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

FFMPEG_MAKEFILE="$BUILD_ROOT/package/feeds/packages/ffmpeg/Makefile"
NEEDS_PREPARE=0
if [[ ! -f "$BUILD_ROOT/.config" ]] ||
   [[ ! -f "$FFMPEG_MAKEFILE" ]] ||
   ! grep -q -- '--disable-alsa' "$FFMPEG_MAKEFILE" ||
   grep -Eq '(^|[[:space:]])\+alsa-lib([[:space:]]|$)' "$FFMPEG_MAKEFILE"; then
    NEEDS_PREPARE=1
fi
if (( NEEDS_PREPARE )); then
    echo "Preparing RE-SS-01 source and feeds in debug mode (no firmware build)..."
    "$REPO_ROOT/build.sh" "$DEVICE" debug
    resolve_build_root
    FFMPEG_MAKEFILE="$BUILD_ROOT/package/feeds/packages/ffmpeg/Makefile"
fi
[[ -f "$BUILD_ROOT/.config" ]] || { echo "Missing .config in build tree: $BUILD_ROOT" >&2; exit 1; }
[[ -f "$FFMPEG_MAKEFILE" ]] || { echo "Missing packages feed FFmpeg recipe: $FFMPEG_MAKEFILE" >&2; exit 1; }
grep -q -- '--disable-alsa' "$FFMPEG_MAKEFILE" || {
    echo "The selected FFmpeg recipe does not disable ALSA; refusing to build." >&2
    exit 1
}
if grep -Eq '(^|[[:space:]])\+alsa-lib([[:space:]]|$)' "$FFMPEG_MAKEFILE"; then
    echo "The selected FFmpeg recipe still depends on alsa-lib; refusing to build." >&2
    exit 1
fi
if [[ -z "$BACKUP_CONFIG" ]]; then
    BACKUP_CONFIG="$(mktemp)"
    cp -p "$BUILD_ROOT/.config" "$BACKUP_CONFIG"
fi

cd "$BUILD_ROOT"
# OpenWrt/ImmortalWrt 的 scripts/config 是 Kconfig 源码目录，
# 实际解析器为 scripts/config/conf；它不支持 Linux scripts/config 的
# --enable/--disable 命令行接口，因此先精确更新 .config，再执行 defconfig。
[[ -x "$BUILD_ROOT/scripts/config/conf" ]] || {
    echo "Missing Kconfig parser: $BUILD_ROOT/scripts/config/conf" >&2
    exit 1
}
set_kconfig_symbol() {
    local symbol="$1"
    local state="$2"
    sed -i -E \
        "/^CONFIG_${symbol}=.*/d; /^# CONFIG_${symbol} is not set$/d" .config
    if [[ "$state" == "y" ]]; then
        printf 'CONFIG_%s=y\n' "$symbol" >> .config
    else
        printf '# CONFIG_%s is not set\n' "$symbol" >> .config
    fi
}
for symbol in PACKAGE_ffmpeg PACKAGE_ffprobe PACKAGE_libffmpeg PACKAGE_libopus PACKAGE_lame-lib FFMPEG_PROGRAMS FFMPEG_LIBOPUS FFMPEG_LAME FFMPEG_TLS_NONE FFMPEG_OPTIMIZE_SIZE FFMPEG_ICONV FFMPEG_BZLIB; do
    set_kconfig_symbol "$symbol" y
done
for symbol in PACKAGE_alsa-lib PACKAGE_kmod-sound-core PACKAGE_libffmpeg-mini FFMPEG_GPL FFMPEG_VERSION3 FFMPEG_NONFREE FFMPEG_LIBDRM FFMPEG_V4L2_M2M FFMPEG_V4L2_REQUEST FFMPEG_LIBV4L2 FFMPEG_TLS_GNUTLS FFMPEG_TLS_OPENSSL FFMPEG_LZMA FFMPEG_LIBVORBIS FFMPEG_LIBVPX FFMPEG_LIBWEBP FFMPEG_LIBSPEEX FFMPEG_LIBXML2 FFMPEG_SHINE FFMPEG_LIBX264 FFMPEG_FDK_AAC FFMPEG_SELECT_COMPONENTS; do
    set_kconfig_symbol "$symbol" n
done
make defconfig
for expected in CONFIG_PACKAGE_ffmpeg=y CONFIG_PACKAGE_ffprobe=y CONFIG_PACKAGE_libffmpeg=y CONFIG_PACKAGE_libopus=y CONFIG_PACKAGE_lame-lib=y CONFIG_FFMPEG_PROGRAMS=y CONFIG_FFMPEG_LIBOPUS=y CONFIG_FFMPEG_LAME=y CONFIG_FFMPEG_TLS_NONE=y CONFIG_FFMPEG_OPTIMIZE_SIZE=y CONFIG_FFMPEG_BZLIB=y; do
    grep -Fxq "$expected" .config || { echo "defconfig dropped required option: $expected" >&2; exit 1; }
done
if grep -Eq '^CONFIG_PACKAGE_(alsa-lib|kmod-sound-core)=y$' .config; then
    echo "ALSA or kmod-sound-core was selected; refusing to build." >&2
    exit 1
fi
echo "Building standalone FFmpeg IPKs for $EXPECTED_ARCH"
echo "Enabled: ffmpeg, ffprobe, libffmpeg, libopus, lame-lib"
echo "Disabled: ALSA, SDL, DRM, V4L2, GPL/nonfree, FFmpeg TLS, kernel modules"
for package in ffmpeg ffprobe libffmpeg libopus lame-lib; do
    find "$BUILD_ROOT/bin/packages" -type f -name "$package"_*.ipk -delete 2>/dev/null || true
done
JOBS="${JOBS:-$(nproc)}"
# Build and install the target toolchain explicitly before packaging. This
# prevents a partially restored or merely stamped toolchain from producing
# packages with missing runtime libraries such as libgcc_s.so.
make toolchain/install -j"$JOBS" V=s
TOOLCHAIN_LIBGCC="$(find "$BUILD_ROOT/staging_dir" -type f -o -type l | grep -E '/libgcc_s\\.so([.][0-9]+)*

OUTPUT_DIR="$REPO_ROOT/ffmpeg-packages/$DEVICE"
rm -rf "$OUTPUT_DIR"
mkdir -p "$OUTPUT_DIR"
for package in ffmpeg ffprobe libffmpeg libopus lame-lib; do
    MATCH_COUNT="$(find "$BUILD_ROOT/bin/packages" -type f -name "$package"_*.ipk | wc -l)"
    if [[ "$MATCH_COUNT" -ne 1 ]]; then
        echo "Expected exactly one $package IPK; found $MATCH_COUNT." >&2
        find "$BUILD_ROOT/bin/packages" -type f -name "$package"_*.ipk >&2 || true
        exit 1
    fi
    MATCH="$(find "$BUILD_ROOT/bin/packages" -type f -name "$package"_*.ipk -print -quit)"
    cp -f "$MATCH" "$OUTPUT_DIR/"
done
python3 "$REPO_ROOT/wrt_core/ci/verify_ffmpeg_ipks.py" --dir "$OUTPUT_DIR" --arch "$EXPECTED_ARCH"
UPSTREAM_COMMIT="$(git -C "$BUILD_ROOT" rev-parse HEAD 2>/dev/null || echo unknown)"
FEED_COMMIT="$(git -C "$BUILD_ROOT/feeds/packages" rev-parse HEAD 2>/dev/null || echo unknown)"
FFMPEG_VERSION="$(awk -F= '$1 ~ /^PKG_VERSION:?$/ { print $2; exit }' "$FFMPEG_MAKEFILE")"
{
    echo "# RE-SS-01 custom FFmpeg build"
    echo
    echo "- Device: $DEVICE"
    echo "- Target: qualcommax/ipq60xx"
    echo "- Architecture: $EXPECTED_ARCH"
    echo "- Upstream commit: $UPSTREAM_COMMIT"
    echo "- packages feed commit: $FEED_COMMIT"
    echo "- FFmpeg source version: $FFMPEG_VERSION"
    echo "- Output: standalone IPKs; not added to default firmware config"
    echo
    echo "Native container formats and stream-copy remux are retained."
    echo "Native AAC, libopus and LAME encoders are included for optional audio extraction."
    echo "ALSA, SDL, DRM, V4L2, capture devices, FFmpeg TLS, GPL/nonfree libraries and kernel modules are disabled."
    echo "Runtime dependencies are checked for ALSA/libasound and kmod packages."
    echo
    echo "SHA256:"
    (cd "$OUTPUT_DIR" && sha256sum ./*.ipk)
} > "$OUTPUT_DIR/BUILD_INFO.md"

echo "Custom FFmpeg IPKs are ready in: $OUTPUT_DIR"
ls -lh "$OUTPUT_DIR"
 | head -n 1 || true)"
if [[ -z "$TOOLCHAIN_LIBGCC" ]]; then
    echo "Target toolchain is incomplete: libgcc_s.so was not installed." >&2
    exit 1
fi
echo "Target runtime toolchain ready: $TOOLCHAIN_LIBGCC"
make package/feeds/packages/ffmpeg/compile -j"$JOBS" V=s

OUTPUT_DIR="$REPO_ROOT/ffmpeg-packages/$DEVICE"
rm -rf "$OUTPUT_DIR"
mkdir -p "$OUTPUT_DIR"
for package in ffmpeg ffprobe libffmpeg libopus lame-lib; do
    MATCH_COUNT="$(find "$BUILD_ROOT/bin/packages" -type f -name "$package"_*.ipk | wc -l)"
    if [[ "$MATCH_COUNT" -ne 1 ]]; then
        echo "Expected exactly one $package IPK; found $MATCH_COUNT." >&2
        find "$BUILD_ROOT/bin/packages" -type f -name "$package"_*.ipk >&2 || true
        exit 1
    fi
    MATCH="$(find "$BUILD_ROOT/bin/packages" -type f -name "$package"_*.ipk -print -quit)"
    cp -f "$MATCH" "$OUTPUT_DIR/"
done
python3 "$REPO_ROOT/wrt_core/ci/verify_ffmpeg_ipks.py" --dir "$OUTPUT_DIR" --arch "$EXPECTED_ARCH"
UPSTREAM_COMMIT="$(git -C "$BUILD_ROOT" rev-parse HEAD 2>/dev/null || echo unknown)"
FEED_COMMIT="$(git -C "$BUILD_ROOT/feeds/packages" rev-parse HEAD 2>/dev/null || echo unknown)"
FFMPEG_VERSION="$(awk -F= '$1 ~ /^PKG_VERSION:?$/ { print $2; exit }' "$FFMPEG_MAKEFILE")"
{
    echo "# RE-SS-01 custom FFmpeg build"
    echo
    echo "- Device: $DEVICE"
    echo "- Target: qualcommax/ipq60xx"
    echo "- Architecture: $EXPECTED_ARCH"
    echo "- Upstream commit: $UPSTREAM_COMMIT"
    echo "- packages feed commit: $FEED_COMMIT"
    echo "- FFmpeg source version: $FFMPEG_VERSION"
    echo "- Output: standalone IPKs; not added to default firmware config"
    echo
    echo "Native container formats and stream-copy remux are retained."
    echo "Native AAC, libopus and LAME encoders are included for optional audio extraction."
    echo "ALSA, SDL, DRM, V4L2, capture devices, FFmpeg TLS, GPL/nonfree libraries and kernel modules are disabled."
    echo "Runtime dependencies are checked for ALSA/libasound and kmod packages."
    echo
    echo "SHA256:"
    (cd "$OUTPUT_DIR" && sha256sum ./*.ipk)
} > "$OUTPUT_DIR/BUILD_INFO.md"

echo "Custom FFmpeg IPKs are ready in: $OUTPUT_DIR"
ls -lh "$OUTPUT_DIR"
