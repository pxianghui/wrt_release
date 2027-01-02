#!/usr/bin/env python3
"""Create a minimal OpenWrt .config for an FFmpeg package-only build.

This preserves target/toolchain and FFmpeg component settings but removes
firmware profile/device package selections that pull unrelated kernel modules
into package/feeds/packages/ffmpeg/compile.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT_PACKAGES = {
    "modern": ("ffmpeg", "ffprobe", "libffmpeg"),
    "legacy": ("ffmpeg-custom", "ffprobe-custom", "libffmpeg-custom"),
}
BASE_RUNTIME = ("libc", "libgcc", "libatomic", "libpthread")
REQUIRED_SUPPORT = ("libopus", "lame-lib", "zlib", "libbz2")
PACKAGE_LINE = re.compile(r"^(?:# )?CONFIG_PACKAGE_([A-Za-z0-9_+.-]+)(?:=.*| is not set)$")
FFMPEG_OPTION_LINE = re.compile(r"^(?:# )?CONFIG_FFMPEG_LIBDAV1D(?:=.*| is not set)$")
DEVICE_PROFILE_LINE = re.compile(r"^CONFIG_TARGET_DEVICE_(?:PACKAGES_)?[A-Za-z0-9_+.-]+=")
DEFAULT_PACKAGE_LINE = re.compile(r"^(?:# )?CONFIG_DEFAULT_(?!TARGET_)[A-Za-z0-9_+.-]+(?:=.*| is not set)$")
MODULE_DEFAULT_LINE = re.compile(r"^(?:# )?CONFIG_MODULE_DEFAULT_[A-Za-z0-9_+.-]+(?:=.*| is not set)$")
TARGET_IMAGE_MODE_LINE = re.compile(r"^(?:# )?CONFIG_TARGET_(?:MULTI_PROFILE|PER_DEVICE_ROOTFS)(?:=.*| is not set)$")


def prepare(text: str, variant: str) -> str:
    if variant not in ROOT_PACKAGES:
        raise ValueError(f"unsupported FFmpeg package variant: {variant}")

    kept: list[str] = []
    for line in text.splitlines():
        # FFmpeg Kconfig defaults libdav1d to y. This build targets audio
        # encoding and container remuxing, so omit AV1 software decoding.
        if FFMPEG_OPTION_LINE.match(line):
            continue
        if (
            DEVICE_PROFILE_LINE.match(line)
            or DEFAULT_PACKAGE_LINE.match(line)
            or MODULE_DEFAULT_LINE.match(line)
            or TARGET_IMAGE_MODE_LINE.match(line)
        ):
            continue

        match = PACKAGE_LINE.match(line)
        if match:
            package = match.group(1)
            continue

        kept.append(line)

    # Keep the target runtime providers selected. The normal device profile
    # includes libc and libgcc in DEFAULT_PACKAGES; stripping every
    # CONFIG_PACKAGE_* line would otherwise make shared-library dependency
    # checks fail before FFmpeg is reached. Device package sets also appear
    # as CONFIG_DEFAULT_<package>; remove those to avoid dragging kernel and
    # firmware packages into this isolated package-only build.
    package_lines = [f"CONFIG_PACKAGE_{name}=y" for name in ROOT_PACKAGES[variant]]
    package_lines.extend(f"CONFIG_PACKAGE_{name}=y" for name in BASE_RUNTIME)
    package_lines.extend(f"CONFIG_PACKAGE_{name}=y" for name in REQUIRED_SUPPORT)
    package_lines.extend((
        "# CONFIG_TARGET_MULTI_PROFILE is not set",
        "# CONFIG_TARGET_PER_DEVICE_ROOTFS is not set",
        "# CONFIG_FFMPEG_LIBDAV1D is not set",
    ))

    result = "\n".join(kept).rstrip()
    if result:
        result += "\n"
    result += "\n".join(package_lines) + "\n"

    required_non_package = (
        "CONFIG_TARGET_qualcommax=y",
        "CONFIG_TARGET_qualcommax_ipq60xx=y",
    )
    for symbol in required_non_package:
        if symbol not in result.splitlines():
            raise ValueError(f"target architecture selection was lost: {symbol}")

    required_program_option = (
        "CONFIG_FFMPEG_PROGRAMS=y" if variant == "modern"
        else "CONFIG_FFMPEG_CUSTOM_PROGRAMS=y"
    )
    if required_program_option not in result.splitlines():
        raise ValueError(f"required FFmpeg option was lost: {required_program_option}")

    forbidden = (
        "CONFIG_PACKAGE_gpio-button-hotplug=",
        "CONFIG_PACKAGE_kmod-",
        "CONFIG_MODULE_DEFAULT_",
        "CONFIG_TARGET_DEVICE_",
        "CONFIG_TARGET_MULTI_PROFILE=y",
        "CONFIG_TARGET_PER_DEVICE_ROOTFS=y",
    )
    for prefix in forbidden:
        if any(line.startswith(prefix) for line in result.splitlines()):
            raise ValueError(f"package-only config still contains forbidden selection: {prefix}")

    return result


def self_test() -> None:
    sample = """CONFIG_TARGET_qualcommax=y
CONFIG_TARGET_qualcommax_ipq60xx=y
CONFIG_TARGET_DEVICE_qualcommax_ipq60xx_DEVICE_jdcloud_re-ss-01=y
CONFIG_TARGET_DEVICE_PACKAGES_qualcommax_ipq60xx_DEVICE_jdcloud_re-ss-01="gpio-button-hotplug kmod-ath11k"
CONFIG_TARGET_ROOTFS_PARTSIZE=256
CONFIG_USE_APK=n
CONFIG_DEFAULT_kmod-ath11k=y
CONFIG_DEFAULT_gpio-button-hotplug=y
CONFIG_DEFAULT_TARGET_OPTIMIZATION="-Os -pipe -mcpu=cortex-a53"
CONFIG_DEFAULT_TARGET_qualcommax_ipq60xx=y
CONFIG_TARGET_MULTI_PROFILE=y
CONFIG_TARGET_PER_DEVICE_ROOTFS=y
CONFIG_MODULE_DEFAULT_kmod-ath11k=y
CONFIG_MODULE_DEFAULT_kmod-gpio-button-hotplug=y
CONFIG_MODULE_DEFAULT_libustream-openssl=y
CONFIG_FFMPEG_PROGRAMS=y
CONFIG_FFMPEG_ENCODER_aac=y
CONFIG_FFMPEG_MUXER_matroska=y
CONFIG_FFMPEG_LIBDAV1D=y
CONFIG_PACKAGE_ffmpeg=y
CONFIG_PACKAGE_ffprobe=y
CONFIG_PACKAGE_libffmpeg=y
CONFIG_PACKAGE_libopus=y
CONFIG_PACKAGE_lame-lib=m
CONFIG_PACKAGE_gpio-button-hotplug=y
CONFIG_PACKAGE_kmod-ath11k=m
# CONFIG_PACKAGE_luci-app-dockerman is not set
"""
    modern = prepare(sample, "modern")
    assert "CONFIG_PACKAGE_ffmpeg=y" in modern
    assert "CONFIG_PACKAGE_ffprobe=y" in modern
    assert "CONFIG_PACKAGE_libffmpeg=y" in modern
    assert "CONFIG_PACKAGE_libc=y" in modern
    assert "CONFIG_PACKAGE_libgcc=y" in modern
    assert "CONFIG_PACKAGE_libatomic=y" in modern
    assert "CONFIG_PACKAGE_libpthread=y" in modern
    assert "CONFIG_PACKAGE_libopus=y" in modern
    assert "CONFIG_PACKAGE_lame-lib=y" in modern
    assert "CONFIG_PACKAGE_zlib=y" in modern
    assert "CONFIG_PACKAGE_libbz2=y" in modern
    assert "CONFIG_FFMPEG_ENCODER_aac=y" in modern
    assert "CONFIG_FFMPEG_MUXER_matroska=y" in modern
    assert "# CONFIG_FFMPEG_LIBDAV1D is not set" in modern
    assert "CONFIG_FFMPEG_LIBDAV1D=y" not in modern
    assert "CONFIG_TARGET_ROOTFS_PARTSIZE=256" in modern
    assert "CONFIG_USE_APK=n" in modern
    assert "CONFIG_DEFAULT_kmod-ath11k" not in modern
    assert "CONFIG_DEFAULT_gpio-button-hotplug" not in modern
    assert 'CONFIG_DEFAULT_TARGET_OPTIMIZATION="-Os -pipe -mcpu=cortex-a53"' in modern
    assert "CONFIG_DEFAULT_TARGET_qualcommax_ipq60xx=y" in modern
    assert "CONFIG_PACKAGE_gpio-button-hotplug" not in modern
    assert "CONFIG_PACKAGE_kmod-" not in modern
    assert "CONFIG_DEFAULT_kmod-" not in modern
    assert "CONFIG_MODULE_DEFAULT_" not in modern
    assert "CONFIG_TARGET_MULTI_PROFILE=y" not in modern
    assert "CONFIG_TARGET_PER_DEVICE_ROOTFS=y" not in modern
    assert "# CONFIG_TARGET_MULTI_PROFILE is not set" in modern
    assert "# CONFIG_TARGET_PER_DEVICE_ROOTFS is not set" in modern
    assert "CONFIG_TARGET_DEVICE_" not in modern
    assert prepare(modern, "modern") == modern

    legacy_sample = sample.replace("CONFIG_FFMPEG_PROGRAMS=y", "CONFIG_FFMPEG_CUSTOM_PROGRAMS=y")
    legacy = prepare(legacy_sample.replace("CONFIG_PACKAGE_ffmpeg=y", "CONFIG_PACKAGE_ffmpeg-custom=y"), "legacy")
    assert "CONFIG_PACKAGE_ffmpeg-custom=y" in legacy
    assert "CONFIG_PACKAGE_ffprobe-custom=y" in legacy
    assert "CONFIG_PACKAGE_libffmpeg-custom=y" in legacy
    assert "CONFIG_PACKAGE_libc=y" in legacy
    assert "CONFIG_PACKAGE_libgcc=y" in legacy
    assert "CONFIG_PACKAGE_libatomic=y" in legacy
    assert "CONFIG_PACKAGE_libpthread=y" in legacy
    assert "CONFIG_PACKAGE_zlib=y" in legacy
    assert "CONFIG_PACKAGE_libbz2=y" in legacy
    assert "# CONFIG_FFMPEG_LIBDAV1D is not set" in legacy
    assert "CONFIG_FFMPEG_LIBDAV1D=y" not in legacy
    assert "CONFIG_PACKAGE_ffmpeg=y" not in legacy
    assert "CONFIG_MODULE_DEFAULT_" not in legacy
    assert "# CONFIG_TARGET_PER_DEVICE_ROOTFS is not set" in legacy
    assert prepare(legacy, "legacy") == legacy
    print("PASS: package-only config removes device/module defaults, disables multi-profile rootfs modes and preserves IPQ60xx target, FFmpeg and runtime selections")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path)
    parser.add_argument("--variant", choices=("modern", "legacy"))
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    try:
        if args.self_test:
            self_test()
            return 0
        if args.config is None or args.variant is None:
            parser.error("--config and --variant are required unless --self-test is used")
        original = args.config.read_text(encoding="utf-8")
        result = prepare(original, args.variant)
        args.config.write_text(result, encoding="utf-8")
        print(f"Prepared {args.variant} FFmpeg package-only configuration: {args.config}")
        return 0
    except Exception as exc:
        print(f"FFmpeg package config preparation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
