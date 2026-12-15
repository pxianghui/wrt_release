#!/usr/bin/env python3
"""Disable an optional OpenWrt FFmpeg V4L2/DRM filter when its feed patch is present."""
from __future__ import annotations

import argparse
from pathlib import Path

PATCH_COMPONENT = "OBJS-$(CONFIG_DEINTERLACE_V4L2M2M_FILTER)"
CONFIGURE_OPTION = "--disable-filter=deinterlace_v4l2m2m"
CONFIGURE_MARKER = "define Build/Configure"


def ensure_filter_disabled(recipe_path: Path, patch_path: Path) -> bool:
    """Append the filter disable option to the FFmpeg feed recipe once.

    Returns True when the recipe was changed. A missing feed patch is a normal
    no-op. If the patch exists but its known component or the recipe insertion
    point changed, fail closed rather than building with an unexpected filter.
    """
    if not patch_path.is_file():
        return False

    patch_text = patch_path.read_text(encoding="utf-8", errors="replace")
    if PATCH_COMPONENT not in patch_text:
        raise RuntimeError(
            "The feed's V4L2 deinterlace patch was found, but its expected "
            "filter component marker is missing."
        )

    recipe = recipe_path.read_text(encoding="utf-8")
    if CONFIGURE_OPTION in recipe:
        return False
    if recipe.count(CONFIGURE_MARKER) != 1:
        raise RuntimeError(
            "Could not identify the unique FFmpeg Build/Configure insertion point."
        )

    addition = (
        "# RE-SS-01 is built without DRM/V4L2; this optional feed filter needs drm_fourcc.h.\n"
        f"FFMPEG_CONFIGURE += {CONFIGURE_OPTION}\n\n"
    )
    recipe_path.write_text(
        recipe.replace(CONFIGURE_MARKER, addition + CONFIGURE_MARKER, 1),
        encoding="utf-8",
    )
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("recipe", type=Path)
    parser.add_argument("patch", type=Path)
    args = parser.parse_args()
    changed = ensure_filter_disabled(args.recipe, args.patch)
    if args.patch.is_file():
        print(
            "Disabled optional deinterlace_v4l2m2m filter."
            if changed else
            "Optional deinterlace_v4l2m2m filter already disabled."
        )
    else:
        print("No V4L2 deinterlace feed patch found; no filter override needed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
