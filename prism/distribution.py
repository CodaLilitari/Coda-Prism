"""The portable release layout, shared by the builder and updater."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import posixpath
import re
import shutil
import stat
import sys
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

TARGETS = tuple(
    f"{system}-{arch}"
    for system in ("windows", "linux", "macos")
    for arch in ("x64", "arm64")
)
MAX_ARCHIVE = 512 * 1024**2
MAX_TREE = 2 * 1024**3
MAX_ENTRIES = 16000


def target_name():
    os_name = {"darwin": "macos", "win32": "windows", "linux": "linux"}.get(
        sys.platform
    )
    machine = platform.machine().lower()
    if sys.platform == "win32":
        # platform.machine() may describe an ARM host emulating an x64 binary.
        import sysconfig

        machine = sysconfig.get_platform().removeprefix("win-")
    arch = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(
        machine
    )
    target = f"{os_name}-{arch}"
    if target not in TARGETS or sys.maxsize <= 2**32:
        raise ValueError("This platform has no native Prism update package")
    return target


def version_tuple(version):
    if not isinstance(version, str) or not re.fullmatch(
        r"(?:0|[1-9][0-9]{0,6})(?:\.(?:0|[1-9][0-9]{0,6})){2}", version
    ):
        raise ValueError("Expected a stable three-part Prism version")
    return tuple(map(int, version.split(".")))


def asset_name(version, target):
    version_tuple(version)
    if target not in TARGETS:
        raise ValueError("Unknown Prism platform")
    suffix = "zip" if target.startswith("windows-") else "tar.gz"
    return f"Coda-Prism-{version}-{target}.{suffix}"


def executables(root, target):
    if target.startswith("macos-"):
        root = root / "Coda Prism.app/Contents/MacOS"
    ext = ".exe" if target.startswith("windows-") else ""
    return root / ("Coda Prism" + ext), root / ("prism" + ext)


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tree_digest(root):
    """Hash the relative path, kind, contents and executable bit of every installed file."""
    h = hashlib.sha256()
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Invalid Prism installation folder")
    for path in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
        name = path.relative_to(root).as_posix()
        if path.is_symlink():
            record = ["link", name, os.readlink(path).replace("\\", "/")]
        elif path.is_dir():
            continue
        elif path.is_file():
            if path.name == ".DS_Store":
                continue
            exe = os.name != "nt" and bool(path.stat().st_mode & 0o111)
            record = ["file", name, exe, file_digest(path)]
        else:
            raise ValueError(f"Unexpected special entry {name}")
        h.update(
            json.dumps(record, ensure_ascii=True, separators=(",", ":")).encode()
            + b"\n"
        )
    return h.hexdigest()


def _member(name):
    clean = name.rstrip("/")
    if not clean or not clean.startswith("CodaPrism/") and clean != "CodaPrism":
        raise ValueError("Unexpected release directory")
    parts = clean.split("/")
    if (
        "\\" in name
        or ":" in name
        or "\0" in name
        or any(
            x in ("", ".", "..")
            or x.endswith((" ", "."))
            or re.fullmatch(
                r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", x, re.IGNORECASE
            )
            for x in parts
        )
    ):
        raise ValueError("Invalid package path")
    return clean


def unpack_package(path: Path, parent: Path, target: str):
    """Extract under a fresh directory. No special files or links outside the package."""
    parent.mkdir(parents=True, exist_ok=False)
    names = set()
    links = []
    total = 0

    def entry(name, size, mode, kind, stream=None, link=None):
        nonlocal total
        name = _member(name)
        if name.casefold() in names or len(names) >= MAX_ENTRIES:
            raise ValueError("Duplicate package path or too many entries")
        names.add(name.casefold())
        total += size
        if size < 0 or total > MAX_TREE:
            raise ValueError("Update package exceeds its extraction budget")
        dest = parent.joinpath(*PurePosixPath(name).parts)
        if kind == "directory":
            dest.mkdir(exist_ok=True, parents=True)
            return
        dest.parent.mkdir(parents=True, exist_ok=True)
        if kind == "link":
            if not link or link.startswith("/") or "\\" in link or ":" in link:
                raise ValueError("Invalid package link")
            _member(posixpath.normpath(posixpath.join(posixpath.dirname(name), link)))
            links.append((dest, link))
            return
        with stream, dest.open("xb") as out:
            shutil.copyfileobj(stream, out, 1024**2)
            if out.tell() != size:
                raise ValueError("Incomplete file in update package")
        if os.name != "nt":
            dest.chmod(0o755 if mode & 0o111 else 0o644)

    if target.startswith("windows-"):
        with zipfile.ZipFile(path) as z:
            for item in z.infolist():
                mode = item.external_attr >> 16
                if stat.S_ISLNK(mode) or item.flag_bits & 1:
                    raise ValueError("Unsupported ZIP entry")
                if item.is_dir():
                    entry(item.filename, 0, mode, "directory")
                else:
                    entry(item.filename, item.file_size, mode, "file", z.open(item))
    else:
        with tarfile.open(path, "r:gz") as archive:
            for item in archive:
                if item.isdir():
                    entry(item.name, 0, item.mode, "directory")
                elif item.issym():
                    entry(item.name, 0, item.mode, "link", link=item.linkname)
                elif item.isfile():
                    entry(
                        item.name,
                        item.size,
                        item.mode,
                        "file",
                        archive.extractfile(item),
                    )
                else:
                    raise ValueError("Unsupported tar entry")
    root = parent / "CodaPrism"
    # Links are created only once all regular files have been written.
    for dest, link in links:
        dest.symlink_to(link)
    for dest, _ in links:
        if not dest.resolve(strict=True).is_relative_to(root.resolve()):
            raise ValueError("Invalid destination for a package link")
    return root


def validate_install(root, version, target, commit, expected):
    if tree_digest(root) != expected:
        raise ValueError("Installed files do not match the signed release")
    info = json.loads((root / "distribution.json").read_bytes())
    if info != {"version": version, "target": target, "commit": commit}:
        raise ValueError("Incompatible package identity")
    for path in executables(root, target):
        if path.is_symlink() or not path.is_file() or not os.access(path, os.X_OK):
            raise ValueError("Missing Prism executable")
