#!/usr/bin/env python3
"""Validate architecture and runtime dependencies of the RE-SS-01 FFmpeg IPK bundle."""
import argparse
import io
import re
import subprocess
import tarfile
from pathlib import Path

REQUIRED = ("ffmpeg", "ffprobe", "libffmpeg", "libopus", "lame-lib")
FORBIDDEN = re.compile(r"^(?:kmod(?:-|$)|alsa-lib$|libasound(?:-|$))", re.I)
FORBIDDEN_VIRTUAL_PROVIDES = {"libffmpeg-mini", "libffmpeg-full", "libffmpeg-audio-dec"}


def read_control(ipk: Path) -> str:
    try:
        with tarfile.open(ipk, "r:*") as outer:
            member = next((m for m in outer.getmembers()
                           if Path(m.name).name in ("control.tar.gz", "control.tar")), None)
            if member is None:
                raise ValueError("no control archive in outer tar")
            payload = outer.extractfile(member).read()
        with tarfile.open(fileobj=io.BytesIO(payload), mode="r:*") as archive:
            member = next((m for m in archive.getmembers()
                           if Path(m.name).name == "control"), None)
            if member is None:
                raise ValueError("control file missing")
            return archive.extractfile(member).read().decode("utf-8", "replace")
    except (tarfile.TarError, OSError, ValueError, AttributeError):
        payload = subprocess.check_output(
            ["ar", "p", str(ipk), "control.tar.gz"], stderr=subprocess.DEVNULL)
        with tarfile.open(fileobj=io.BytesIO(payload), mode="r:*") as archive:
            member = next((m for m in archive.getmembers()
                           if Path(m.name).name == "control"), None)
            if member is None:
                raise ValueError("control file missing from ar IPK")
            return archive.extractfile(member).read().decode("utf-8", "replace")


def parse_control(text: str) -> dict:
    fields = {}
    current = None
    for line in text.splitlines():
        if line[:1] in (" ", "\t") and current:
            fields[current] += " " + line.strip()
        else:
            key, sep, value = line.partition(":")
            if sep:
                current = key.strip()
                fields[current] = value.strip()
    return fields


def dependencies(fields: dict) -> list:
    result = []
    for raw in fields.get("Depends", "").split(","):
        name = re.split(r"\s*[<(>=]", raw.strip(), maxsplit=1)[0].strip()
        if name:
            result.append(name)
    return result


def verify(directory: Path, expected_arch: str) -> list:
    records = {}
    for ipk in sorted(directory.glob("*.ipk")):
        fields = parse_control(read_control(ipk))
        name = fields.get("Package", "")
        if not name:
            raise ValueError(f"{ipk.name}: missing Package field")
        if name in records:
            raise ValueError(f"duplicate IPK for {name}")
        arch = fields.get("Architecture", "")
        if arch != expected_arch:
            raise ValueError(f"{ipk.name}: Architecture={arch!r}, expected {expected_arch!r}")
        if name == "libffmpeg":
            provides = fields.get("Provides", "").split()
            # The current OpenWrt packages feed emits libffmpeg-any as its
            # generic default-variant capability. It is not one of the
            # conflicting legacy aliases (mini/full/audio-dec) that this
            # standalone bundle removes. Reject every other virtual alias.
            unexpected = set(provides) - {"libffmpeg-any"}
            forbidden = set(provides) & FORBIDDEN_VIRTUAL_PROVIDES
            if unexpected or forbidden:
                aliases = sorted(unexpected | forbidden)
                raise ValueError(
                    "libffmpeg declares conflicting virtual Provides aliases: "
                    + ", ".join(aliases)
                )
        deps = dependencies(fields)
        forbidden = [dep for dep in deps if FORBIDDEN.match(dep)]
        if forbidden:
            raise ValueError(f"{ipk.name}: forbidden direct dependencies: {', '.join(forbidden)}")
        records[name] = {
            "file": ipk.name,
            "version": fields.get("Version", ""),
            "architecture": arch,
            "depends": deps,
            "provides": fields.get("Provides", "").split(),
        }

    missing = [name for name in REQUIRED if name not in records]
    if missing:
        raise ValueError("missing required IPKs: " + ", ".join(missing))

    for name in ("ffmpeg", "ffprobe"):
        if "libffmpeg" not in records[name]["depends"]:
            raise ValueError(f"{name} does not depend on libffmpeg")

    for name in ("libopus", "lame-lib"):
        if name not in records["libffmpeg"]["depends"]:
            raise ValueError(f"libffmpeg is missing dependency {name}")

    return [records[name] for name in REQUIRED]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", required=True, type=Path)
    parser.add_argument("--arch", required=True)
    args = parser.parse_args()
    if not args.dir.is_dir():
        parser.error(f"IPK directory does not exist: {args.dir}")
    try:
        rows = verify(args.dir, args.arch)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"FFmpeg IPK verification failed: {exc}\n")
    print("FFmpeg IPK dependency verification: PASS")
    for row in rows:
        print(f"{row['file']}: version={row['version']} arch={row['architecture']} "
              f"depends=[{', '.join(row['depends'])}]")
    print("No conflicting libffmpeg virtual Provides, direct ALSA, libasound or kmod dependencies were found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
