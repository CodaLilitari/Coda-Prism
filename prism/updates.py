"""Offline by default. Verify a publisher-signed manifest before staging an update."""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import __version__
from .distribution import (
    MAX_ARCHIVE,
    TARGETS,
    asset_name,
    executables,
    file_digest,
    target_name,
    unpack_package,
    validate_install,
    version_tuple,
)

REPOSITORY = "https://github.com/CodaLilitari/Coda-Prism"
FEED = REPOSITORY + "/releases/latest/download/updates.json"
PUBLIC_KEY = bytes.fromhex(
    "dd5a23239b3fc87c92a3be7bebbdcfc3e447f81a66edf3369f9b77ce8c7a6ec3"
)
MAX_FEED = 65536
POLICIES = ("off", "notify", "automatic")
FAILURES = (
    ValueError,
    OSError,
    RuntimeError,
    EOFError,
    HTTPException,
    zipfile.BadZipFile,
    tarfile.TarError,
)


def home():
    if os.environ.get("PRISM_UPDATE_HOME"):
        return Path(os.environ["PRISM_UPDATE_HOME"]).expanduser().resolve()
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Coda/Prism/updates"
    if sys.platform == "win32":
        return (
            Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
            / "Coda/Prism/updates"
        )
    return (
        Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
        / "coda-prism/updates"
    )


def disabled():
    return os.environ.get("PRISM_NO_UPDATE") == "1"


def _root():
    return home() / target_name()


def _validate_url(url):
    u = urlsplit(url)
    if u.scheme != "https" or u.netloc not in (
        "github.com",
        "release-assets.githubusercontent.com",
        "objects.githubusercontent.com",
        "github-releases.githubusercontent.com",
    ):
        raise ValueError("Unexpected update download host")


class _Releases(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download(url, out, limit):
    if disabled():
        raise ValueError("Updates are disabled by PRISM_NO_UPDATE")
    _validate_url(url)
    request = Request(
        url,
        headers={
            "User-Agent": "Coda-Prism/" + __version__,
            "Accept-Encoding": "identity",
        },
    )
    h = hashlib.sha256()
    size = 0
    start = time.monotonic()
    with build_opener(_Releases).open(request, timeout=20) as response:
        _validate_url(response.geturl())
        if (
            response.status != 200
            or int(response.headers.get("Content-Length", "0")) > limit
        ):
            raise ValueError("Unexpected response size or status")
        while True:
            chunk = response.read(min(1024**2, limit - size + 1))
            if not chunk:
                break
            size += len(chunk)
            if size > limit or time.monotonic() - start > 600:
                raise ValueError("Exceeded update download limit")
            h.update(chunk)
            out.write(chunk)
    return size, h.hexdigest()


def parse_feed(raw, target):
    """Verify bytes before interpreting any actionable data, including asset names."""
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as exc:
        raise RuntimeError(
            "Install coda-prism[updates] for signature verification"
        ) from exc
    if len(raw) > MAX_FEED or target not in TARGETS:
        raise ValueError("Invalid update catalog or platform")
    try:
        envelope = json.loads(raw)
        payload = base64.b64decode(envelope["payload"], validate=True)
        signature = base64.b64decode(envelope["signature"], validate=True)
        Ed25519PublicKey.from_public_bytes(PUBLIC_KEY).verify(signature, payload)
        doc = json.loads(payload)
        version = doc["version"]
        version_tuple(version)
        info = doc["artifacts"][target]
        if (
            doc["schema"] != "coda-prism/1"
            or not re.fullmatch("[0-9a-f]{40}", doc["commit"])
            or info["file"] != asset_name(version, target)
            or type(info["bytes"]) is not int
            or not 1 <= info["bytes"] <= MAX_ARCHIVE
            or any(
                not re.fullmatch("[0-9a-f]{64}", info[k]) for k in ("sha256", "tree")
            )
        ):
            raise ValueError("Invalid release metadata")
    except InvalidSignature as exc:
        raise ValueError("Invalid Prism release signature") from exc
    except (KeyError, TypeError, ValueError, binascii.Error, RecursionError) as exc:
        raise ValueError("Malformed release manifest") from exc
    return {
        "version": version,
        "target": target,
        "commit": doc["commit"],
        **{key: info[key] for key in ("file", "bytes", "sha256", "tree")},
    }


def _read(path):
    with path.open("rb") as f:
        data = f.read(MAX_FEED + 1)
    if len(data) > MAX_FEED:
        raise ValueError("Update metadata exceeds size limit")
    return data


def _state():
    state = {"policy": "off", "active": None, "previous": None, "checked": 0}
    try:
        data = json.loads(_read(_root() / "settings.json"))
        if (
            not isinstance(data, dict)
            or data.get("policy") not in POLICIES
            or type(data.get("checked")) is not int
        ):
            return state
        for key in ("active", "previous"):
            if data.get(key) is not None:
                version_tuple(data[key])
        return {k: data.get(k) for k in state}
    except (OSError, ValueError, RecursionError):
        return state


def _save(state):
    root = _root()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as f:
        temp = Path(f.name)
        f.write(json.dumps(state, sort_keys=True).encode())
    try:
        temp.replace(root / "settings.json")
    finally:
        temp.unlink(missing_ok=True)


def update_status() -> dict:
    """Report the current version, opt-in policy and staged versions locally. No network or writes."""
    return {
        "current": __version__,
        "target": target_name(),
        "portable": bool(getattr(sys, "frozen", False)),
        "disabled": disabled(),
        **_state(),
    }


def set_policy(value):
    if value not in POLICIES:
        raise ValueError("Choose off, notify or automatic")
    _save(_state() | {"policy": value, "checked": 0})
    return update_status()


def due():
    if disabled():
        return False
    s = _state()
    return s["policy"] != "off" and not 0 <= time.time() - s["checked"] < 86400


def _feed():
    with io.BytesIO() as out:
        _download(FEED, out, MAX_FEED)
        return out.getvalue()


def _current(artifact):
    state = _state()
    return version_tuple(artifact["version"]) > max(
        version_tuple(__version__), version_tuple(state["active"] or "0.0.0")
    )


def _verified_slot(slot, version):
    if slot.is_symlink():
        raise ValueError("Unexpected update directory link")
    info = parse_feed(_read(slot / "updates.json"), target_name())
    if info["version"] != version:
        raise ValueError("Wrong software version in slot")
    folder = slot / "CodaPrism"
    validate_install(folder, version, info["target"], info["commit"], info["tree"])
    return info, folder


def _fetch(info, folder):
    name = info["file"]
    src = REPOSITORY + "/releases/download/v" + info["version"] + "/" + name
    file = folder / name
    with file.open("xb") as f:
        size, checksum = _download(src, f, info["bytes"])
    if size != info["bytes"] or checksum != info["sha256"]:
        raise ValueError("Downloaded archive did not match the signed manifest")
    return file


def _activate(raw, info, archive):
    v = info["version"]
    root = _root()
    dest = root / v
    if (
        archive.name != info["file"]
        or archive.stat().st_size != info["bytes"]
        or file_digest(archive) != info["sha256"]
    ):
        raise ValueError("Release file differs from the signed manifest")
    if not _current(info):
        raise ValueError("Install requires a newer release")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not dest.exists():
        with tempfile.TemporaryDirectory(dir=root) as temporary:
            slot = Path(temporary) / "slot"
            unpack_package(archive, slot, info["target"])
            (slot / "updates.json").write_bytes(raw)
            _verified_slot(slot, v)
            slot.rename(dest)
    existing, folder = _verified_slot(dest, v)
    if existing != info:
        raise ValueError("Version already staged with different signed content")
    if not _current(info):
        raise ValueError("A newer release is already selected")
    state = _state()
    _save(state | {"previous": state["active"], "active": v})
    return {"installed": str(folder), "next_launch": v, "restart_required": True}


def verify(manifest, archive):
    info = parse_feed(_read(Path(manifest)), target_name())
    path = Path(archive)
    if (
        path.name != info["file"]
        or path.stat().st_size != info["bytes"]
        or file_digest(path) != info["sha256"]
    ):
        raise ValueError("Package differs from the signed manifest")
    return info | {"verified": True}


def rollback():
    s = _state()
    if not s["active"]:
        raise ValueError("No staged update to roll back")
    previous = s["previous"]
    if previous:
        _verified_slot(_root() / previous, previous)
    _save(s | {"active": previous, "previous": None, "policy": "off"})
    return update_status() | {
        "next_launch": previous or "original",
        "restart_required": True,
    }


def check(install=False, download=None, background=False):
    if background and not due():
        return {"skipped": True}
    if disabled():
        raise ValueError("Updates are disabled by PRISM_NO_UPDATE")
    if background:
        _save(_state() | {"checked": int(time.time())})
    raw = _feed()
    info = parse_feed(raw, target_name())
    result = info | {
        "current": __version__,
        "available": _current(info),
        "verified": True,
    }
    if download:
        from .core import new_directory

        with new_directory(download) as dest:
            _fetch(info, dest)
            (dest / "updates.json").write_bytes(raw)
        return result | {"download": str(Path(download) / info["file"])}
    if install and result["available"]:
        if background and _state()["policy"] != "automatic":
            return result
        with tempfile.TemporaryDirectory() as temporary:
            archive = _fetch(info, Path(temporary))
            if background and _state()["policy"] != "automatic":
                return result
            result.update(_activate(raw, info, archive))
    return result


def launch_if_updated():
    """Switch only frozen entrypoints. Each start rechecks the complete signed tree."""
    if not getattr(sys, "frozen", False) or disabled():
        return
    gui = Path(sys.executable).stem == "Coda Prism"
    try:
        v = _state()["active"]
        if not v or version_tuple(v) <= version_tuple(__version__):
            return
        _, folder = _verified_slot(_root() / v, v)
        exe = executables(folder, target_name())[0 if gui else 1]
        env = os.environ.copy()
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        for var in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
            if var + "_ORIG" in env:
                env[var] = env.pop(var + "_ORIG")
            else:
                env.pop(var, None)
        args = [str(exe), *sys.argv[1:]]
        if os.name != "nt":
            os.execve(exe, args, env)
        if gui:
            subprocess.Popen(args, env=env)
            raise SystemExit(0)
        raise SystemExit(subprocess.call(args, env=env))
    except FAILURES as exc:
        if sys.stderr:
            print(
                f"Prism could not load a staged release. Using bundled version. {exc}",
                file=sys.stderr,
            )


def setup_parser(sub):
    upd = sub.add_parser("update", help="Manage optional signed portable updates")
    actions = upd.add_subparsers(dest="action", required=True)
    for action in ("status", "check", "install", "rollback"):
        actions.add_parser(action)
    actions.add_parser("policy").add_argument("policy", choices=POLICIES)
    actions.add_parser("download").add_argument("destination")
    v = actions.add_parser("verify")
    v.add_argument("manifest")
    v.add_argument("archive")


def operate(action, **kwargs):
    if action == "status":
        return update_status()
    if action == "policy":
        return set_policy(kwargs["policy"])
    if action == "rollback":
        return rollback()
    if action == "verify":
        return verify(kwargs["manifest"], kwargs["archive"])
    if action == "install" and not getattr(sys, "frozen", False):
        raise ValueError(
            "Source installations use update download or their Python package manager. Install from the portable launcher."
        )
    return check(install=action == "install", download=kwargs.get("destination"))
