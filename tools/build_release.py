"""Package and launch the native distribution in an external, fresh work directory."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

from PIL import Image

from prism import __version__
from prism.distribution import (
    asset_name,
    executables,
    file_digest,
    target_name,
    tree_digest,
    unpack_package,
    validate_install,
)

ROOT = Path(__file__).resolve().parents[1]


def archive(root, path):
    if path.suffix == ".zip":
        with zipfile.ZipFile(
            path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6
        ) as out:
            for item in sorted(root.rglob("*")):
                if item.is_symlink():
                    raise ValueError(
                        "A portable Windows folder must not contain symbolic links"
                    )
                out.write(item, item.relative_to(root.parent).as_posix())
    else:
        with tarfile.open(path, "x:gz", compresslevel=6, dereference=False) as out:
            out.add(root, arcname=root.name)


def build(work, commit, target, offline):
    if work.is_relative_to(ROOT) or not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("Supply an external work directory and a full commit SHA")
    if target != target_name():
        raise ValueError(f"Expected {target}, running {target_name()}")
    work.mkdir(exist_ok=False, parents=True)
    env = os.environ | {
        "PYTHONPATH": str(ROOT),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYINSTALLER_CONFIG_DIR": str(work / "pyinstaller"),
        "PRISM_UPDATE_HOME": str(work / "update-home"),
    }
    env.pop("PRISM_NO_UPDATE", None)
    if sys.platform == "linux":
        env.setdefault("QT_QPA_PLATFORM", "offscreen")

    def run(*args, cwd=ROOT, timeout=240, read=False, extra=None):
        p = subprocess.run(
            args,
            cwd=cwd,
            env=env | (extra or {}),
            check=True,
            timeout=timeout,
            stdout=subprocess.PIPE if read else None,
        )
        if read:
            return p.stdout.decode().strip()
        return None

    py = sys.executable
    run(py, "-m", "pytest", "-q", "--tb=short", timeout=420)
    run(
        py,
        "-m",
        "PyInstaller",
        "--log-level",
        "WARN",
        "--distpath",
        work / "dist",
        "--workpath",
        work / "build",
        "windows.spec",
        timeout=900,
    )
    folder = work / "stage/CodaPrism"
    if sys.platform == "darwin":
        folder.mkdir(parents=True)
        shutil.copytree(
            work / "dist/Coda Prism.app", folder / "Coda Prism.app", symlinks=True
        )
        launcher = folder / "prism"
        launcher.write_text(
            '#!/bin/sh\nexec "$(dirname "$0")/Coda Prism.app/Contents/MacOS/prism" "$@"\n',
            encoding="utf8",
        )
        launcher.chmod(0o755)
    else:
        shutil.copytree(work / "dist/CodaPrism", folder, symlinks=True)
    args = ["--license-dir", offline] if offline else []
    run(py, "tools/bundle_notices.py", folder / "THIRD-PARTY", *args)
    for name in (
        "LICENSE",
        "LICENSE-ADDENDUM.md",
        "NOTICE",
        "README.md",
        "mcp-example.toml",
    ):
        shutil.copyfile(ROOT / name, folder / name)
    for name in ("docs", "skills"):
        shutil.copytree(
            ROOT / name,
            folder / name,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    identity = {"version": __version__, "target": target, "commit": commit}
    (folder / "distribution.json").write_text(
        json.dumps(identity, indent=2) + "\n", encoding="utf8"
    )
    tree = tree_digest(folder)
    out = work / "out"
    out.mkdir()
    package = out / asset_name(__version__, target)
    archive(folder, package)
    test = unpack_package(package, work / "verify", target)
    validate_install(test, __version__, target, commit, tree)
    gui, cli = executables(test, target)
    if sys.platform == "darwin":
        run(
            "codesign",
            "--verify",
            "--deep",
            "--strict",
            "--verbose=2",
            test / "Coda Prism.app",
        )
        cli = test / "prism"
    clean = {"PYTHONPATH": "", "PYTHONNOUSERSITE": "1"}

    def frozen(*args):
        return run(cli, *args, cwd=work, extra=clean, read=True, timeout=60)

    if frozen("--version") != __version__:
        raise RuntimeError("Incorrect frozen version")
    status = json.loads(frozen("update", "status"))
    if (
        not status["portable"]
        or status["target"] != target
        or status["policy"] != "off"
    ):
        raise RuntimeError("Portable installer identity mismatch")
    proof = work / "studio.png"
    run(gui, "--studio-proof", proof, cwd=work, extra=clean, timeout=100)
    with Image.open(proof) as image:
        if (
            image.width != 1360
            or len(set(image.resize((64, 48)).get_flattened_data())) < 40
        ):
            raise RuntimeError("Unexpected or empty studio frame")
    encoded = json.loads(
        frozen(
            "convert",
            proof,
            work / "proof.mat",
            "--profile",
            "fork",
            "--resize",
            "down",
            "--format",
            "rgba5551",
        )
    )
    if (
        encoded["material"]["format"] != "rgba1555"
        or not encoded["material"]["textures"][0]["transparent"]
    ):
        raise RuntimeError("Incorrect alpha encoding")
    if not json.loads(frozen("inspect", work / "proof.mat", "--profile", "fork"))[
        "lossless"
    ]:
        raise RuntimeError("Frozen round trip failed")
    run(
        py,
        "-m",
        "pytest",
        "-q",
        "-s",
        "tests/test_mcp.py",
        extra={"PRISM_TEST_EXE": str(cli)},
    )
    validate_install(test, __version__, target, commit, tree)
    receipt = identity | {
        "tested": True,
        "bytes": package.stat().st_size,
        "sha256": file_digest(package),
        "tree": tree,
        "studio_sha256": file_digest(proof),
    }
    (out / (target + ".json")).write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf8"
    )
    print(json.dumps(receipt), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("commit")
    parser.add_argument("target")
    parser.add_argument("--license-dir", type=Path)
    settings = parser.parse_args()
    build(
        settings.work.resolve(), settings.commit, settings.target, settings.license_dir
    )
