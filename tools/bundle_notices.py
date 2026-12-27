"""Collect versioned build notices for the native portable distribution."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import sysconfig
import tempfile
from importlib import metadata
from pathlib import Path
from time import sleep
from urllib.request import urlopen

# Unmodified GNU texts from Qt's qtbase v6.12.1 release.
TEXTS = {
    "GPL-3.0-only.txt": "8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903",
    "LGPL-3.0-only.txt": "da7eabb7bafdf7d3ae5e9f223aa5bdc1eece45ac569dc21b3b037520b4464768",
}
NOTICE = re.compile(
    r"(^|[-_])(licen[cs]e|copying|copyright|notice|authors)([-_.]|$)", re.IGNORECASE
)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def is_notice(file: metadata.PackagePath) -> bool:
    parts = file.parts
    if any(
        p.endswith(".dist-info") and parts[i + 1] == "licenses"
        for i, p in enumerate(parts[:-1])
    ):
        return True
    return bool(
        NOTICE.search(file.name)
        and file.suffix.lower()
        in {"", ".txt", ".md", ".rst", ".html", ".rtf", ".bsd", ".apache"}
    )


def python_license(version: str) -> bytes:
    """A few standalone Python layouts omit the interpreter's license."""
    url = f"https://raw.githubusercontent.com/python/cpython/v{version}/LICENSE"
    for delay in (0, 2, 6):
        if delay:
            sleep(delay)
        try:
            with urlopen(url, timeout=20) as response:
                data = response.read(256 * 1024)
        except OSError:
            if delay == 6:
                raise
        else:
            if b"PYTHON SOFTWARE FOUNDATION LICENSE" not in data:
                raise ValueError("Check Python license file")
            return data
    raise OSError("Unable to retrieve CPython license")


def build(stage: Path, local: Path | None) -> dict:
    from PySide6.QtCore import qVersion

    python = ".".join(str(n) for n in sys.version_info[:3])
    qt = qVersion()
    pyside = metadata.version("PySide6-Essentials")
    if pyside != metadata.version("shiboken6"):
        raise ValueError("Check the PySide6 and Shiboken versions before packaging")
    series = ".".join(qt.split(".")[:2])
    sources = {
        "CPython": f"https://www.python.org/ftp/python/{python}/Python-{python}.tar.xz",
        "Qt": f"https://download.qt.io/archive/qt/{series}/{qt}/single/qt-everywhere-src-{qt}.tar.xz",
        "Qt code": f"https://code.qt.io/cgit/qt/qt5.git/?h=v{qt}",
        "PySide6 and Shiboken": (
            "https://download.qt.io/official_releases/QtForPython/pyside6/"
            f"PySide6-{pyside}-src/pyside-setup-everywhere-src-{pyside}.tar.xz"
        ),
        "Qt for Python code": f"https://code.qt.io/cgit/pyside/pyside-setup.git/?h=v{pyside}",
        "Qt for Python license information": "https://doc.qt.io/qtforpython-6/licenses.html",
        "Qt third-party attributions": "https://doc.qt.io/qt-6/licenses-used-in-qt.html",
    }
    files, packages = [], []

    def store(relative: str, data: bytes, origin: str) -> None:
        if not data:
            raise ValueError(f"Empty notice at {origin}")
        path = stage / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(data)
        files.append(
            {
                "file": relative,
                "origin": origin,
                "bytes": len(data),
                "sha256": sha(data),
            }
        )

    for root in (Path(sys.base_prefix), Path(sysconfig.get_path("stdlib"))):
        if (root / "LICENSE.txt").is_file():
            license_text = (root / "LICENSE.txt").read_bytes()
            break
    else:
        license_text = python_license(python)
    store("Python/LICENSE.txt", license_text, f"CPython {python} LICENSE.txt")
    for filename, digest in TEXTS.items():
        url = "https://raw.githubusercontent.com/qt/qtbase/v6.12.1/LICENSES/" + filename
        directory = local or Path(__file__).parent / "licenses" / "qtbase-6.12.1"
        text = (directory / filename).read_bytes()
        if sha(text) != digest:
            raise ValueError(
                f"Unexpected bytes for {url}. Check the source and digest."
            )
        store("Qt/" + filename, text, url)

    for dist in sorted(metadata.distributions(), key=lambda d: d.name.casefold()):
        name, version = dist.name, dist.version
        if re.sub("[-_.]+", "-", name.lower()) == "coda-prism":
            continue
        slug = re.sub("[^a-zA-Z0-9_.-]", "-", f"{name}-{version}")
        paths = []
        for file in sorted(filter(is_notice, dist.files or ()), key=str):
            if ".." in file.parts or file.is_absolute():
                continue  # Only include notices installed inside the environment.
            leaf = re.sub("[^a-zA-Z0-9_.-]", "-", file.name)
            relative = f"packages/{slug}/{len(paths) + 1:03d}-{leaf}"
            store(relative, dist.locate_file(file).read_bytes(), str(file))
            paths.append(relative)
        packages.append(
            {
                "name": name,
                "version": version,
                "license_expression": dist.metadata.get("License-Expression"),
                "project": f"https://pypi.org/project/{name}/{version}/",
                "files": paths,
            }
        )

    report = {
        "scope": "Build environment, including testing and packaging tools",
        "python": python,
        "qt": qt,
        "pyside": pyside,
        "sources": sources,
        "packages": packages,
        "notices": files,
        "missing": [d["name"] for d in packages if not d["files"]],
    }
    (stage / "manifest.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    intro = f"""Coda Prism | Third-party notices

This build uses Python {python}, Qt {qt}, PySide6 {pyside} and Shiboken {pyside}.
The Qt folder includes the GNU Lesser General Public License version 3
and the GNU General Public License version 3. Prism loads Qt through
PySide6. The wheel notices include the vendor's commercial reference
as supplied. Its presence makes no statement about a commercial license.

The manifest records package metadata, relative source filenames and hashes.
The inventory includes tools installed for building and testing. Components
inside native libraries may have additional notices. The links below identify
upstream releases. The source archives themselves are separate downloads.

Upstream references
"""
    lines = [
        intro,
        *(f"{key}  {value}" for key, value in sources.items()),
        "",
        "Build packages",
        "",
    ]
    for item in packages:
        lines.append(
            f"{item['name']} {item['version']}  {item['project']}  "
            f"({len(item['files'])} notice files)"
        )
    (stage / "README.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for item in files:
        if sha((stage / item["file"]).read_bytes()) != item["sha256"]:
            raise OSError(f"Notice readback failed for {item['file']}")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New directory for notices")
    parser.add_argument(
        "--license-dir", type=Path, help="Offline folder of pinned GNU texts"
    )
    args = parser.parse_args()
    dest = args.destination.absolute()
    if dest.exists() or dest.is_symlink():
        parser.error("Choose a new destination directory")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temporary:
        stage = Path(temporary) / "notices"
        stage.mkdir()
        report = build(stage, args.license_dir)
        if dest.exists() or dest.is_symlink():
            raise FileExistsError(dest)
        stage.rename(dest)
    print(
        json.dumps(
            {
                "directory": str(dest),
                "packages": len(report["packages"]),
                "verified": len(report["notices"]),
                "missing": report["missing"],
            }
        )
    )


if __name__ == "__main__":
    main()
