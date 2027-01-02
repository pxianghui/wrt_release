#!/usr/bin/env python3
"""Audit the transitive runtime dependency closure of OpenWrt FFmpeg IPKs.

The audit is deliberately artifact-based: it distinguishes dependency packages
whose IPKs were actually produced from packages known only through package
indexes/pkginfo, and from dependency names that could not be resolved.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import re
import shutil
import tarfile
from pathlib import Path
from typing import Any


def parse_control(text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    current = None
    for line in text.splitlines():
        if not line:
            current = None
            continue
        if line[:1].isspace() and current:
            fields[current] = fields.get(current, "") + " " + line.strip()
            continue
        if ":" not in line:
            current = None
            continue
        key, value = line.split(":", 1)
        current = key.strip()
        fields[current] = value.strip()
    return fields


def parse_stanzas(text: str) -> list[dict[str, str]]:
    records = []
    current: list[str] = []
    for line in text.splitlines():
        if line.strip():
            current.append(line)
        elif current:
            records.append(parse_control("\n".join(current)))
            current = []
    if current:
        records.append(parse_control("\n".join(current)))
    return [item for item in records if item.get("Package")]


def split_top_level(value: str, delimiter: str) -> list[str]:
    result, start, depth = [], 0, 0
    for index, char in enumerate(value):
        if char == "(":
            depth += 1
        elif char == ")" and depth:
            depth -= 1
        elif char == delimiter and depth == 0:
            result.append(value[start:index].strip())
            start = index + 1
    result.append(value[start:].strip())
    return [item for item in result if item]


def package_token(value: str) -> str | None:
    match = re.match(r"^\s*([A-Za-z0-9][A-Za-z0-9+_.:-]*)", value)
    return match.group(1) if match else None


def dependency_groups(value: str) -> list[list[str]]:
    groups = []
    for clause in split_top_level(value, ","):
        alternatives = []
        for alternative in split_top_level(clause, "|"):
            token = package_token(alternative)
            if token and token not in alternatives:
                alternatives.append(token)
        if alternatives:
            groups.append(alternatives)
    return groups


def read_ar_members(data: bytes) -> dict[str, bytes]:
    members: dict[str, bytes] = {}
    if not data.startswith(b"!<arch>\n"):
        # Recent OpenWrt IPKs may be emitted as an outer tar.gz containing
        # debian-binary, control.tar.gz and data.tar.gz. Keep support for the
        # historical ar container below as well.
        try:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as outer:
                for item in outer.getmembers():
                    if not item.isfile():
                        continue
                    extracted = outer.extractfile(item)
                    if extracted is not None:
                        members[Path(item.name).name] = extracted.read()
        except tarfile.TarError as exc:
            raise ValueError("not a supported IPK archive (ar or tar.gz)") from exc
        if members:
            return members
        raise ValueError("IPK archive contains no regular members")

    long_names = b""
    offset = 8
    while offset + 60 <= len(data):
        header = data[offset:offset + 60]
        if header[58:60] != b"`\n":
            raise ValueError("invalid ar member header")
        raw_name = header[:16].decode("utf-8", "replace").strip()
        size = int(header[48:58].decode("ascii").strip() or "0")
        start = offset + 60
        payload = data[start:start + size]
        if len(payload) != size:
            raise ValueError("truncated ar member")
        offset = start + size + (size & 1)

        if raw_name == "//":
            long_names = payload
            continue
        if raw_name.startswith("#1/"):
            name_size = int(raw_name[3:])
            name = payload[:name_size].decode("utf-8", "replace")
            payload = payload[name_size:]
        elif raw_name.startswith("/") and raw_name[1:].isdigit() and long_names:
            name_offset = int(raw_name[1:])
            name = long_names[name_offset:].split(b"/\n", 1)[0].decode("utf-8", "replace")
        else:
            name = raw_name.rstrip("/")
        if name not in ("/", "//", "__.SYMDEF"):
            members[name] = payload
    return members


def ipk_control(path: Path) -> tuple[dict[str, str], str]:
    members = read_ar_members(path.read_bytes())
    control_blob = next((blob for name, blob in members.items()
                         if name.startswith("control.tar")), None)
    if control_blob is None:
        raise ValueError("IPK has no control.tar member")
    with tarfile.open(fileobj=io.BytesIO(control_blob), mode="r:*") as archive:
        member = next((item for item in archive.getmembers()
                       if Path(item.name).name == "control"), None)
        if member is None:
            raise ValueError("IPK control archive has no control file")
        extracted = archive.extractfile(member)
        if extracted is None:
            raise ValueError("cannot read IPK control file")
        raw_text = extracted.read().decode("utf-8", "replace")
    fields = parse_control(raw_text)
    if not fields.get("Package"):
        raise ValueError("IPK control file has no Package field")
    return fields, raw_text


def record_from_fields(fields: dict[str, str], source: str,
                       ipk_path: Path | None = None,
                       control_text: str = "") -> dict[str, Any]:
    return {
        "name": fields.get("Package", "").strip(),
        "version": fields.get("Version", "").strip(),
        "architecture": fields.get("Architecture", "").strip(),
        "depends": fields.get("Depends", "").strip(),
        "provides": fields.get("Provides", "").strip(),
        "source": source,
        "ipk_path": str(ipk_path) if ipk_path else None,
        "control_text": control_text or "\n".join(
            f"{key}: {value}" for key, value in fields.items()
        ) + "\n",
    }


def read_index(path: Path) -> str:
    if path.name.endswith(".gz"):
        with gzip.open(path, "rt", encoding="utf-8", errors="replace") as stream:
            return stream.read()
    return path.read_text(encoding="utf-8", errors="replace")


def scan_catalog(build_root: Path) -> tuple[dict[str, list[dict[str, Any]]],
                                              dict[str, list[dict[str, Any]]]]:
    ipks: dict[str, list[dict[str, Any]]] = {}
    metadata: dict[str, list[dict[str, Any]]] = {}

    for base_name in ("bin/packages", "bin/targets"):
        base = build_root / base_name
        if not base.exists():
            continue
        for path in base.rglob("*.ipk"):
            try:
                fields, raw = ipk_control(path)
                record = record_from_fields(fields, "ipk", path, raw)
                ipks.setdefault(record["name"], []).append(record)
            except Exception as exc:
                print(f"WARNING: skipping unreadable IPK {path}: {exc}")

        for path in base.rglob("Packages*"):
            if path.name not in ("Packages", "Packages.gz"):
                continue
            try:
                for fields in parse_stanzas(read_index(path)):
                    record = record_from_fields(fields, f"index:{path}")
                    metadata.setdefault(record["name"], []).append(record)
            except Exception as exc:
                print(f"WARNING: skipping package index {path}: {exc}")

    pkginfo = build_root / "staging_dir"
    if pkginfo.exists():
        for path in pkginfo.glob("target-*/pkginfo/*.packageinfo"):
            try:
                for fields in parse_stanzas(path.read_text(
                        encoding="utf-8", errors="replace")):
                    record = record_from_fields(fields, f"pkginfo:{path}")
                    metadata.setdefault(record["name"], []).append(record)
            except Exception as exc:
                print(f"WARNING: skipping pkginfo {path}: {exc}")
    return ipks, metadata


def choose_record(records: list[dict[str, Any]], preferred_arch: str = "") -> dict[str, Any]:
    def rank(record: dict[str, Any]) -> tuple[int, int, str]:
        arch = record.get("architecture", "")
        arch_rank = 0 if not preferred_arch or arch == preferred_arch else (
            1 if arch in ("all", "noarch") else 2
        )
        return (0 if record.get("ipk_path") else 1, arch_rank,
                str(record.get("version", "")))
    return sorted(records, key=rank, reverse=False)[0]


def resolve_dependency(alternatives: list[str],
                       catalog: dict[str, dict[str, Any]],
                       providers: dict[str, list[str]]) -> str | None:
    # Prefer a satisfiable choice that can be shipped as an IPK. Search exact
    # package names and virtual providers at each artifact/metadata priority.
    provider_names = []
    for name in alternatives:
        provider_names.extend(providers.get(name, []))
    candidate_groups = (alternatives, list(dict.fromkeys(provider_names)))
    for require_ipk in (True, False):
        for candidates in candidate_groups:
            for name in candidates:
                record = catalog.get(name)
                if record and bool(record.get("ipk_path")) == require_ipk:
                    return name
    return None


def control_text_from_record(record: dict[str, Any]) -> str:
    return record.get("control_text") or (
        f"Package: {record['name']}\n"
        f"Version: {record.get('version', '')}\n"
        f"Architecture: {record.get('architecture', '')}\n"
        f"Depends: {record.get('depends', '')}\n"
        f"Provides: {record.get('provides', '')}\n"
    )


def audit(build_root: Path, artifact_dir: Path, root_packages: list[str],
          required_packages: list[str]) -> dict[str, Any]:
    ipk_records, metadata_records = scan_catalog(build_root)
    roots = list(dict.fromkeys(root_packages + required_packages))
    missing_roots = [name for name in roots if not ipk_records.get(name)]
    if missing_roots:
        raise RuntimeError("required FFmpeg/support IPKs were not produced: "
                           + ", ".join(missing_roots))

    first_root = choose_record(ipk_records[roots[0]])
    preferred_arch = first_root.get("architecture", "")
    catalog: dict[str, dict[str, Any]] = {}
    for name in set(ipk_records) | set(metadata_records):
        if ipk_records.get(name):
            catalog[name] = choose_record(ipk_records[name], preferred_arch)
        elif metadata_records.get(name):
            catalog[name] = choose_record(metadata_records[name], preferred_arch)

    providers: dict[str, list[str]] = {}
    for name, record in catalog.items():
        for group in dependency_groups(record.get("provides", "")):
            for provided in group:
                providers.setdefault(provided, []).append(name)
    for provided in providers:
        providers[provided] = sorted(set(providers[provided]))

    queue = list(roots)
    visited: set[str] = set()
    edges: list[dict[str, str]] = []
    unresolved: set[str] = set()
    while queue:
        name = queue.pop(0)
        if name in visited:
            continue
        visited.add(name)
        record = catalog.get(name)
        if not record:
            unresolved.add(name)
            continue
        for alternatives in dependency_groups(record.get("depends", "")):
            selected = resolve_dependency(alternatives, catalog, providers)
            expression = " | ".join(alternatives)
            if selected is None:
                unresolved.add(expression)
                edges.append({
                    "from": name, "expression": expression,
                    "selected": "", "resolution": "unresolved",
                })
                continue
            target = catalog[selected]
            resolution = "ipk" if target.get("ipk_path") else "metadata-only"
            edges.append({
                "from": name, "expression": expression,
                "selected": selected, "resolution": resolution,
            })
            if selected not in visited:
                queue.append(selected)

    artifact_dir.mkdir(parents=True, exist_ok=True)
    ipk_dir = artifact_dir / "ipks"
    control_dir = artifact_dir / "control"
    ipk_dir.mkdir(parents=True, exist_ok=True)
    control_dir.mkdir(parents=True, exist_ok=True)

    package_rows = []
    included, metadata_only = [], []
    for name in sorted(visited):
        record = catalog.get(name)
        if not record:
            continue
        source_path = record.get("ipk_path")
        relpath, size, digest, status = "", 0, "", "metadata-only"
        if source_path:
            source = Path(source_path)
            destination = ipk_dir / source.name
            if source.resolve() != destination.resolve():
                shutil.copy2(source, destination)
            raw = destination.read_bytes()
            relpath = str(destination.relative_to(artifact_dir))
            size = len(raw)
            digest = hashlib.sha256(raw).hexdigest()
            status = "included-ipk"
            included.append(name)
        else:
            metadata_only.append(name)
        (control_dir / f"{name}.control.txt").write_text(
            control_text_from_record(record), encoding="utf-8")
        package_rows.append({
            "package": name,
            "status": status,
            "version": record.get("version", ""),
            "architecture": record.get("architecture", ""),
            "depends": record.get("depends", ""),
            "artifact": relpath,
            "size_bytes": size,
            "sha256": digest,
            "metadata_source": record.get("source", ""),
        })

    unresolved_list = sorted(unresolved)
    metadata_only = sorted(metadata_only)
    included = sorted(included)
    status = "COMPLETE" if not metadata_only and not unresolved_list else "PARTIAL"

    with (artifact_dir / "package-summary.tsv").open("w", encoding="utf-8") as stream:
        stream.write("Package\tStatus\tVersion\tArchitecture\tSizeBytes\tSHA256\tArtifact\tDepends\n")
        for row in package_rows:
            stream.write("\t".join(str(row[key]) for key in (
                "package", "status", "version", "architecture",
                "size_bytes", "sha256", "artifact", "depends"
            )) + "\n")

    with (artifact_dir / "dependency-graph.tsv").open("w", encoding="utf-8") as stream:
        stream.write("From\tDependencyExpression\tSelectedPackage\tResolution\n")
        for edge in sorted(edges, key=lambda item: (
                item["from"], item["expression"], item["selected"])):
            stream.write("\t".join(edge[key] for key in (
                "from", "expression", "selected", "resolution"
            )) + "\n")

    manifest = {
        "status": status,
        "root_packages": roots,
        "included_ipks": included,
        "metadata_only_packages": metadata_only,
        "unresolved_dependencies": unresolved_list,
        "packages": package_rows,
        "edges": edges,
        "preferred_architecture": preferred_arch,
    }
    (artifact_dir / "dependency-manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8")

    lines = [
        "# FFmpeg runtime dependency audit",
        "",
        f"- Result: **{status}**",
        f"- Root/support packages: {', '.join(roots)}",
        f"- IPKs included in this artifact: {len(included)}",
        f"- Metadata-only dependencies (IPK not present): {len(metadata_only)}",
        f"- Unresolved dependency expressions: {len(unresolved_list)}",
        "",
        "## Included IPKs",
        "",
    ]
    lines.extend(f"- {name}" for name in included)
    if not included:
        lines.append("- None")
    lines.extend(["", "## Metadata-only dependencies", ""])
    lines.extend(f"- {name}" for name in metadata_only)
    if not metadata_only:
        lines.append("- None")
    lines.extend(["", "## Unresolved dependencies", ""])
    lines.extend(f"- {name}" for name in unresolved_list)
    if not unresolved_list:
        lines.append("- None")
    if status == "PARTIAL":
        lines.extend([
            "",
            "> PARTIAL means at least one dependency is known only from metadata "
            "or could not be resolved. Do not treat this artifact as a complete "
            "standalone dependency bundle.",
        ])
    else:
        lines.extend([
            "",
            "> All dependencies reachable from the selected roots resolved to "
            "IPKs included in this artifact.",
        ])
    (artifact_dir / "dependency-audit.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")

    print((artifact_dir / "dependency-audit.md").read_text(encoding="utf-8"))
    print(f"Package summary: {artifact_dir / 'package-summary.tsv'}")
    print(f"Dependency graph: {artifact_dir / 'dependency-graph.tsv'}")
    print(f"Dependency manifest: {artifact_dir / 'dependency-manifest.json'}")
    return manifest


def make_test_ipk(path: Path, fields: dict[str, str],
                  archive_format: str = "tar") -> None:
    control_text = "".join(f"{key}: {value}\n" for key, value in fields.items())
    control_blob = io.BytesIO()
    with tarfile.open(fileobj=control_blob, mode="w:gz") as archive:
        data = control_text.encode()
        info = tarfile.TarInfo("control")
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
    members = [
        ("debian-binary", b"2.0\n"),
        ("control.tar.gz", control_blob.getvalue()),
        ("data.tar.gz", b""),
    ]
    if archive_format == "tar":
        outer_blob = io.BytesIO()
        with tarfile.open(fileobj=outer_blob, mode="w:gz") as outer:
            for name, payload in members:
                info = tarfile.TarInfo(f"./{name}")
                info.size = len(payload)
                outer.addfile(info, io.BytesIO(payload))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(outer_blob.getvalue())
        return
    if archive_format != "ar":
        raise ValueError(f"unsupported test IPK archive format: {archive_format}")

    result = bytearray(b"!<arch>\n")
    for name, payload in members:
        name_field = (name + "/").encode().ljust(16, b" ")
        header = (
            name_field + b"0".ljust(12) + b"0".ljust(6) + b"0".ljust(6)
            + b"100644".ljust(8) + str(len(payload)).encode().ljust(10)
            + b"`\n"
        )
        result.extend(header)
        result.extend(payload)
        if len(payload) & 1:
            result.extend(b"\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(result)


def self_test() -> None:
    import tempfile

    with tempfile.TemporaryDirectory(prefix="ffmpeg-dependency-audit-") as temp:
        root = Path(temp) / "build"
        feed = root / "bin/packages/test_arch/test"
        packages = [
            {"Package": "ffmpeg", "Version": "1", "Architecture": "test_arch",
             "Depends": "libffmpeg, libc (>= 1.0) | musl"},
            {"Package": "ffprobe", "Version": "1", "Architecture": "test_arch",
             "Depends": "libffmpeg, libc (>= 1.0)"},
            {"Package": "libffmpeg", "Version": "1", "Architecture": "test_arch",
             "Depends": "libopus, lame-lib, libbz2, virtual-crypto, unlisted-runtime"},
            {"Package": "libopus", "Version": "1", "Architecture": "test_arch",
             "Depends": "libogg"},
            {"Package": "lame-lib", "Version": "1", "Architecture": "test_arch",
             "Depends": "libpthread"},
            {"Package": "libbz2-1.0", "Version": "1", "Architecture": "test_arch",
             "Provides": "libbz2, libbz2-any, libbz2-any-1.0"},
            {"Package": "libcrypto", "Version": "1", "Architecture": "test_arch",
             "Provides": "virtual-crypto", "Depends": "libpthread"},
            {"Package": "musl-compat", "Version": "1", "Architecture": "test_arch",
             "Provides": "musl"},
        ]
        for fields in packages:
            name = fields["Package"]
            # Exercise both the current tar.gz IPK container and historical ar.
            archive_format = "ar" if name == "libopus" else "tar"
            make_test_ipk(feed / f"{name}_1_test_arch.ipk", fields, archive_format)
        (feed / "Packages").write_text(
            "Package: libc\nVersion: 1\nArchitecture: test_arch\n\n"
            "Package: libogg\nVersion: 1\nArchitecture: test_arch\n\n"
            "Package: libpthread\nVersion: 1\nArchitecture: test_arch\n",
            encoding="utf-8")
        manifest = audit(root, Path(temp) / "artifacts",
                         ["ffmpeg", "ffprobe"], ["libopus", "lame-lib"])
        assert "libcrypto" in manifest["included_ipks"], "Provides lookup failed"
        assert "musl-compat" in manifest["included_ipks"], "IPK virtual alternative was not preferred"
        assert "libopus" in manifest["included_ipks"], "direct/transitive IPK missing"
        assert "libbz2-1.0" in manifest["included_ipks"], "versioned bzip2 provider was not resolved"
        assert set(manifest["metadata_only_packages"]) == {"libc", "libogg", "libpthread"}
        assert manifest["unresolved_dependencies"] == ["unlisted-runtime"]
        assert manifest["status"] == "PARTIAL"
        try:
            require_complete(manifest)
        except RuntimeError:
            pass
        else:
            raise AssertionError("strict audit must reject PARTIAL dependency closures")
        assert (Path(temp) / "artifacts" / "dependency-graph.tsv").is_file()
    print("PASS: IPK dependency traversal, alternatives, Provides, metadata-only and unresolved cases")


def require_complete(manifest: dict[str, Any]) -> None:
    """Fail CI when any runtime dependency lacks an IPK in the artifact."""
    if manifest.get("status") != "COMPLETE":
        unresolved = manifest.get("unresolved_dependencies", [])
        metadata_only = manifest.get("metadata_only_packages", [])
        raise RuntimeError(
            "dependency closure is not complete; "
            f"unresolved={unresolved}, metadata_only={metadata_only}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-root", type=Path,
                        help="OpenWrt source/build root containing bin/ and staging_dir/")
    parser.add_argument("--artifact-dir", type=Path,
                        help="Directory where dependency IPKs and audit reports are written")
    parser.add_argument("--root-package", action="append",
                        help="FFmpeg package root; repeat for ffmpeg, ffprobe and shared library")
    parser.add_argument("--required-package", action="append", default=[],
                        help="Additional support IPK that must be included; repeatable")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--require-complete", action="store_true",
                        help="fail unless every transitive dependency resolves to an IPK in the artifact")
    args = parser.parse_args()
    try:
        if args.self_test:
            self_test()
        else:
            if not args.build_root or not args.artifact_dir or not args.root_package:
                parser.error("--build-root, --artifact-dir and at least one --root-package are required")
            manifest = audit(args.build_root, args.artifact_dir,
                             args.root_package, args.required_package)
            if args.require_complete:
                require_complete(manifest)
    except Exception as exc:
        print(f"FFmpeg dependency audit failed: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
