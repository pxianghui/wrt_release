#!/usr/bin/env python3
"""Remove legacy virtual package aliases from the standalone FFmpeg recipe."""
from __future__ import annotations

import argparse
import re
from pathlib import Path

PACKAGE_BLOCK = re.compile(
    r"(?ms)^define Package/libffmpeg\\n(.*?)^endef\\s*$"
)
PROVIDES_LINE = re.compile(r"(?m)^[ \\t]*PROVIDES\\s*:?=.*(?:\\n|$)")
LEGACY_ALIASES = {"libffmpeg-mini", "libffmpeg-full", "libffmpeg-audio-dec"}


def remove_legacy_provides(recipe_path: Path) -> bool:
    text = recipe_path.read_text(encoding="utf-8")
    matches = list(PACKAGE_BLOCK.finditer(text))
    if len(matches) != 1:
        raise RuntimeError("Could not identify the unique Package/libffmpeg block")

    match = matches[0]
    block = match.group(1)
    provides = list(PROVIDES_LINE.finditer(block))
    if not provides:
        if re.search(r"(?m)^\\s*PROVIDES\\s*:?=", block):
            raise RuntimeError("Unrecognized libffmpeg PROVIDES declaration")
        return False
    if len(provides) != 1:
        raise RuntimeError("Expected exactly one libffmpeg PROVIDES declaration")

    aliases = set(provides[0].group(0).split(":=", 1)[-1].split())
    unexpected = aliases - LEGACY_ALIASES
    if unexpected:
        raise RuntimeError(
            "Unexpected libffmpeg virtual package aliases: " + ", ".join(sorted(unexpected))
        )

    updated_block = PROVIDES_LINE.sub("", block, count=1)
    updated = text[:match.start(1)] + updated_block + text[match.end(1):]
    recipe_path.write_text(updated, encoding="utf-8")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("makefile", type=Path)
    args = parser.parse_args()
    try:
        changed = remove_legacy_provides(args.makefile)
    except (OSError, RuntimeError) as exc:
        parser.exit(1, f"FFmpeg package metadata preparation failed: {exc}\\n")
    print("Removed conflicting legacy libffmpeg virtual aliases." if changed
          else "No conflicting libffmpeg virtual aliases found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
