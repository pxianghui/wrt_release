#!/usr/bin/env python3
"""Patch supported ImmortalWrt FFmpeg feed recipes with missing remux components."""
from __future__ import annotations
import argparse
import re
import tempfile
from pathlib import Path


def add_list_items(text: str, variable: str, items: tuple[str, ...]) -> str:
    lines = text.splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines)
              if re.match(rf"^{re.escape(variable)}:=\s*\\\s*$", line.rstrip("\n"))]
    if len(starts) != 1:
        raise RuntimeError(f"expected exactly one {variable}:= list, found {len(starts)}")
    start = starts[0]
    end = start + 1
    while end < len(lines) and lines[end].strip():
        end += 1
    section = "".join(lines[start + 1:end])
    missing = [item for item in items
               if not re.search(rf"(?m)^\s*{re.escape(item)}\s*\\?\s*$", section)]
    if missing:
        addition = "".join(f"\t{item} \\\n" for item in missing)
        lines.insert(start + 1, addition)
    return "".join(lines)


def add_config_entries(text: str, anchor: str, entries: tuple[tuple[str, str], ...]) -> str:
    missing = [(entry, label) for entry, label in entries
               if not re.search(rf"(?m)^config {re.escape(entry)}\s*$", text)]
    if not missing:
        return text
    marker = f"config {anchor}\n"
    if text.count(marker) != 1:
        raise RuntimeError(f"expected exactly one Config.in anchor {anchor!r}")
    block = "".join(f'config {entry}\n\tbool "{label}"\n\n' for entry, label in missing)
    return text.replace(marker, block + marker, 1)


def enable_remux_support(makefile: str, anchor: str, indent: str) -> str:
    # Append to the selected active FFMPEG_CONFIGURE expression. Looking at
    # the whole file is unsafe: the mini variant contains some of these flags
    # even though the default/custom variant is the one actually being built.
    options = (
        # The ffmpeg CLI requires avfilter. Enabling the library lets
        # configure select the filters required by the program; unselected
        # filters remain disabled by --disable-everything.
        "--enable-avfilter",
        "--enable-swresample",
        "--enable-ffmpeg",
        "--enable-ffprobe",
        "--disable-avdevice",
        "--disable-swscale",
        "--enable-bsf=aac_adtstoasc",
        "--enable-bsf=extract_extradata",
        "--enable-bsf=h264_mp4toannexb",
        "--enable-bsf=hevc_mp4toannexb",
    )
    if makefile.count(anchor) != 1:
        raise RuntimeError("could not uniquely locate manual-component protocol list")
    suffix = makefile.split(anchor, 1)[1]
    active_block = suffix.split("\n\n", 1)[0]
    missing = [option for option in options if option not in active_block]
    if not missing:
        return makefile
    addition = "".join(f"{indent}{option} \\\n" for option in missing)
    return makefile.replace(anchor, anchor + addition, 1)


def patch_legacy_install_rules(makefile: str) -> str:
    # FFmpeg 6.1.4's ffmpeg CLI links to libavfilter. Keep its headers,
    # pkg-config metadata and shared/static libraries in the custom package.
    # avdevice remains disabled for this file-based remux/audio profile.
    replacements = (
        (
            "$(PKG_INSTALL_DIR)/usr/include/lib{avcodec,avdevice,avformat,avutil}",
            "$(PKG_INSTALL_DIR)/usr/include/lib{avcodec,avfilter,avformat,avutil}",
        ),
        (
            "$(PKG_INSTALL_DIR)/usr/lib/lib{avcodec,avdevice,avformat,avutil}.{a,so*}",
            "$(PKG_INSTALL_DIR)/usr/lib/lib{avcodec,avfilter,avformat,avutil}.{a,so*}",
        ),
        (
            "$(PKG_INSTALL_DIR)/usr/lib/pkgconfig/lib{avcodec,avdevice,avformat,avutil}.pc",
            "$(PKG_INSTALL_DIR)/usr/lib/pkgconfig/lib{avcodec,avfilter,avformat,avutil}.pc",
        ),
        (
            "$(PKG_INSTALL_DIR)/usr/lib/lib{avcodec,avdevice,avformat,avutil}.so.*",
            "$(PKG_INSTALL_DIR)/usr/lib/lib{avcodec,avfilter,avformat,avutil}.so.*",
        ),
    )
    for old, new in replacements:
        if old in makefile:
            makefile = makefile.replace(old, new)
        elif new not in makefile:
            raise RuntimeError(f"legacy custom install rule not found: {old}")

    required = (
        "$(PKG_INSTALL_DIR)/usr/lib/lib{avfilter,swresample}.{a,so*}",
        "$(PKG_INSTALL_DIR)/usr/lib/lib{avfilter,swresample}.so.*",
        "$(PKG_INSTALL_DIR)/usr/lib/libavfilter.{a,so*}",
        "$(PKG_INSTALL_DIR)/usr/lib/libavfilter.so.*",
    )
    for token in required:
        if token not in makefile:
            raise RuntimeError(f"legacy FFmpeg CLI library install rule missing: {token}")
    return makefile

def patch_feed(feed_dir: Path) -> str:
    mk_path, ci_path = feed_dir / "Makefile", feed_dir / "Config.in"
    if not mk_path.is_file() or not ci_path.is_file():
        raise RuntimeError(f"missing Makefile or Config.in in {feed_dir}")
    mk, ci = mk_path.read_text(encoding="utf-8"), ci_path.read_text(encoding="utf-8")

    if "config FFMPEG_SELECT_COMPONENTS" in ci and "FFMPEG_ENCODERS:=" in mk:
        mode = "modern-master"
        mk = add_list_items(mk, "FFMPEG_ENCODERS", ("aac", "flac"))
        mk = add_list_items(mk, "FFMPEG_MUXERS", ("adts", "flac", "matroska", "wav", "webm"))
        ci = add_config_entries(ci, "FFMPEG_ENCODER_ac3",
                                (("FFMPEG_ENCODER_aac", "AAC (native)"),
                                 ("FFMPEG_ENCODER_flac", "FLAC (native)")))
        ci = add_config_entries(ci, "FFMPEG_MUXER_mp3",
                                (("FFMPEG_MUXER_adts", "AAC ADTS stream"),
                                 ("FFMPEG_MUXER_flac", "FLAC"),
                                 ("FFMPEG_MUXER_matroska", "Matroska (MKV)"),
                                 ("FFMPEG_MUXER_wav", "WAV"),
                                 ("FFMPEG_MUXER_webm", "WebM")))
        anchor = "$(call FFMPEG_ENABLE_IF,protocol,$(FFMPEG_PROTOCOLS),CONFIG_FFMPEG_PROTOCOL) \\\n"
        mk = enable_remux_support(mk, anchor, "\t\t")
    elif "config FFMPEG_CUSTOM_PROGRAMS" in ci and "FFMPEG_CUSTOM_ENCODERS:=" in mk:
        mode = "legacy-openwrt-25.12"
        mk = add_list_items(mk, "FFMPEG_CUSTOM_ENCODERS", ("aac", "flac"))
        mk = add_list_items(mk, "FFMPEG_CUSTOM_MUXERS", ("adts", "flac", "matroska", "wav", "webm"))
        mk = add_list_items(mk, "FFMPEG_CUSTOM_PARSERS", ("opus",))
        ci = add_config_entries(ci, "FFMPEG_CUSTOM_ENCODER_ac3",
                                (("FFMPEG_CUSTOM_ENCODER_aac", "AAC (native)"),
                                 ("FFMPEG_CUSTOM_ENCODER_flac", "FLAC (native)")))
        ci = add_config_entries(ci, "FFMPEG_CUSTOM_MUXER_mp3",
                                (("FFMPEG_CUSTOM_MUXER_adts", "AAC ADTS stream"),
                                 ("FFMPEG_CUSTOM_MUXER_flac", "FLAC"),
                                 ("FFMPEG_CUSTOM_MUXER_matroska", "Matroska (MKV)"),
                                 ("FFMPEG_CUSTOM_MUXER_wav", "WAV"),
                                 ("FFMPEG_CUSTOM_MUXER_webm", "WebM")))
        anchor = "$(call FFMPEG_ENABLE,protocol,$(FFMPEG_CUSTOM_PROTOCOLS),CONFIG_FFMPEG_CUSTOM_PROTOCOL) \\\n"
        mk = enable_remux_support(mk, anchor, "\t\t")
        mk = patch_legacy_install_rules(mk)
    else:
        raise RuntimeError("unsupported FFmpeg feed layout; expected modern component mode "
                           "or openwrt-25.12 custom mode")

    mk_path.write_text(mk, encoding="utf-8")
    ci_path.write_text(ci, encoding="utf-8")
    return mode


def self_test() -> None:
    fixtures = {
        "modern": (
            "FFMPEG_ENCODERS:= \\\n\tac3 \\\n\tpcm_s16le \\\n\n"
            "FFMPEG_MUXERS:= \\\n\tmp4 \\\n\tmp3 \\\n\n"
            "FFMPEG_CONFIGURE+= \\\n\t--enable-ffmpeg \\\n\t--enable-ffprobe \\\n\t--disable-everything \\\n"
            "$(call FFMPEG_ENABLE_IF,protocol,$(FFMPEG_PROTOCOLS),CONFIG_FFMPEG_PROTOCOL) \\\n"
            "\t$(if $(CONFIG_FFMPEG_TLS_NONE),,--enable-protocol=tls) \\\n",
            "config FFMPEG_SELECT_COMPONENTS\n\n"
            "config FFMPEG_ENCODER_ac3\n\tbool \"AC3\"\n\n"
            "config FFMPEG_MUXER_mp3\n\tbool \"MP3\"\n",
            ("adts", "flac", "matroska", "webm", "wav", "config FFMPEG_ENCODER_aac",
             "config FFMPEG_ENCODER_flac", "config FFMPEG_MUXER_adts",
             "config FFMPEG_MUXER_flac", "config FFMPEG_MUXER_wav",
             "config FFMPEG_MUXER_matroska", "config FFMPEG_MUXER_webm",
             "--enable-ffmpeg", "--enable-ffprobe",
             "--enable-ffmpeg", "--enable-ffprobe",
             "--enable-avfilter", "--enable-swresample", "--disable-avdevice", "--disable-swscale",
             "--enable-bsf=aac_adtstoasc", "--enable-bsf=extract_extradata",
             "--enable-bsf=h264_mp4toannexb", "--enable-bsf=hevc_mp4toannexb"),
        ),
        "legacy": (
            "FFMPEG_CUSTOM_ENCODERS:= \\\n\tac3 \\\n\tpcm_s16le \\\n\n"
            "FFMPEG_CUSTOM_MUXERS:= \\\n\tmp4 \\\n\tmp3 \\\n\n"
            "FFMPEG_CUSTOM_PARSERS:= \\\n\taac \\\n\tmpegaudio \\\n\n"
            "FFMPEG_CONFIGURE+= \\\n\t--enable-ffmpeg \\\n\t--enable-ffprobe \\\n\t--disable-everything \\\n"
            "$(call FFMPEG_ENABLE,protocol,$(FFMPEG_CUSTOM_PROTOCOLS),CONFIG_FFMPEG_CUSTOM_PROTOCOL) \\\n\n",
            "if PACKAGE_libffmpeg-custom\nconfig FFMPEG_CUSTOM_PROGRAMS\n\n"
            "config FFMPEG_CUSTOM_ENCODER_ac3\n\tbool \"AC3\"\n\n"
            "config FFMPEG_CUSTOM_MUXER_mp3\n\tbool \"MP3\"\n",
            ("aac", "flac", "matroska", "webm", "wav", "opus",
             "config FFMPEG_CUSTOM_ENCODER_aac", "config FFMPEG_CUSTOM_ENCODER_flac",
             "config FFMPEG_CUSTOM_MUXER_adts", "config FFMPEG_CUSTOM_MUXER_flac",
             "config FFMPEG_CUSTOM_MUXER_wav", "config FFMPEG_CUSTOM_MUXER_matroska",
             "config FFMPEG_CUSTOM_MUXER_webm",
             "--enable-avfilter", "--enable-swresample", "--disable-avdevice", "--disable-swscale",
             "--enable-bsf=aac_adtstoasc", "--enable-bsf=extract_extradata",
             "--enable-bsf=h264_mp4toannexb", "--enable-bsf=hevc_mp4toannexb",
             "lib{avcodec,avfilter,avformat,avutil}", "lib{avfilter,swresample}"),
        ),
    }
    with tempfile.TemporaryDirectory(prefix="ffmpeg-patch-test-") as temp:
        for name, (mk, ci, expected) in fixtures.items():
            folder = Path(temp) / name
            folder.mkdir()
            (folder / "Makefile").write_text(mk, encoding="utf-8")
            (folder / "Config.in").write_text(ci, encoding="utf-8")
            if name == "legacy":
                mk += (
                    "define Build/InstallDev/custom\n"
                    "\t$(CP) $(PKG_INSTALL_DIR)/usr/include/lib{avcodec,avdevice,avformat,avutil} $(1)/usr/include/\n"
                    "\t$(CP) $(PKG_INSTALL_DIR)/usr/lib/lib{avcodec,avdevice,avformat,avutil}.{a,so*} $(1)/usr/lib/\n"
                    "\t$(CP) $(PKG_INSTALL_DIR)/usr/lib/pkgconfig/lib{avcodec,avdevice,avformat,avutil}.pc $(1)/usr/lib/pkgconfig/\n"
                    "\t$(CP) $(PKG_INSTALL_DIR)/usr/lib/lib{avfilter,swresample}.{a,so*} $(1)/usr/lib/\n"
                    "\t$(CP) $(PKG_INSTALL_DIR)/usr/lib/libavfilter.{a,so*} $(1)/usr/lib/\n"
                    "endef\n"
                    "define Package/libffmpeg-custom/install\n"
                    "\t$(CP) $(PKG_INSTALL_DIR)/usr/lib/lib{avcodec,avdevice,avformat,avutil}.so.* $(1)/usr/lib/\n"
                    "\t$(CP) $(PKG_INSTALL_DIR)/usr/lib/lib{avfilter,swresample}.so.* $(1)/usr/lib/\n"
                    "\t$(CP) $(PKG_INSTALL_DIR)/usr/lib/libavfilter.so.* $(1)/usr/lib/\n"
                    "endef\n"
                )
                (folder / "Makefile").write_text(mk, encoding="utf-8")
            first_mode = patch_feed(folder)
            first_mk = (folder / "Makefile").read_text(encoding="utf-8")
            first_ci = (folder / "Config.in").read_text(encoding="utf-8")
            if patch_feed(folder) != first_mode:
                raise AssertionError(f"{name}: detected mode changed on second pass")
            if first_mk != (folder / "Makefile").read_text(encoding="utf-8"):
                raise AssertionError(f"{name}: Makefile patch is not idempotent")
            if first_ci != (folder / "Config.in").read_text(encoding="utf-8"):
                raise AssertionError(f"{name}: Config.in patch is not idempotent")
            combined = first_mk + first_ci
            disable_pos = first_mk.find("--disable-everything")
            if disable_pos < 0:
                raise AssertionError(f"{name}: fixture must disable unselected components")
            for program in ("--enable-ffmpeg", "--enable-ffprobe", "--enable-avfilter"):
                if first_mk.rfind(program) <= disable_pos:
                    raise AssertionError(f"{name}: {program} must follow --disable-everything")
            for forbidden in ("--disable-avdevice", "--disable-swscale"):
                if forbidden not in first_mk:
                    raise AssertionError(f"{name}: expected lean-profile exclusion {forbidden}")
            if "--disable-avfilter" in first_mk:
                raise AssertionError(f"{name}: avfilter is required by the ffmpeg CLI")
            if name == "legacy":
                if "lib{avcodec,avdevice,avformat,avutil}" in first_mk:
                    raise AssertionError("legacy: disabled avdevice must not be copied")
                for required in (
                    "lib{avcodec,avfilter,avformat,avutil}",
                    "lib{avfilter,swresample}",
                    "lib{avfilter,swresample}.so.*",
                    "libavfilter.so.*",
                ):
                    if required not in first_mk:
                        raise AssertionError(f"legacy: required CLI/audio library install rule missing: {required}")
            for token in expected:
                if token not in combined:
                    raise AssertionError(f"{name}: missing expected token {token!r}")
    print("PASS: modern and legacy FFmpeg feed patches are idempotent")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("feed_dir", nargs="?", type=Path)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    try:
        if args.self_test:
            self_test()
        elif args.feed_dir:
            print(f"FFmpeg feed prepared ({patch_feed(args.feed_dir)}): {args.feed_dir}")
        else:
            parser.error("provide a feed directory or --self-test")
    except Exception as exc:
        print(f"FFmpeg feed preparation failed: {exc}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
