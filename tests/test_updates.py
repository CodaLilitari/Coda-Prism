import base64
import hashlib
import io
import json
import tarfile
import zipfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from prism import __version__
from prism import distribution as dist
from prism import updates as up


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("PRISM_UPDATE_HOME", str(tmp_path / "profile"))
    monkeypatch.delenv("PRISM_NO_UPDATE", raising=False)
    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(up, "PUBLIC_KEY", key.public_key().public_bytes_raw())
    return key


def signed(key, version, archive, tree):
    target = dist.target_name()
    asset = {
        "file": dist.asset_name(version, target),
        "bytes": len(archive),
        "tree": tree,
        "sha256": hashlib.sha256(archive).hexdigest(),
    }
    payload = json.dumps(
        {
            "version": version,
            "commit": "1" * 40,
            "schema": "coda-prism/1",
            "artifacts": {target: asset},
        }
    ).encode()
    return json.dumps(
        {
            "payload": base64.b64encode(payload).decode(),
            "signature": base64.b64encode(key.sign(payload)).decode(),
        }
    ).encode()


def release(tmp_path, version, key, monkeypatch):
    target = dist.target_name()
    leaf = dist.asset_name(version, target)
    root = tmp_path / version / "CodaPrism"
    for exe in dist.executables(root, target):
        exe.parent.mkdir(exist_ok=True, parents=True)
        exe.write_bytes(b"synthetic test file, never executed")
        exe.chmod(0o755)
    (root / "distribution.json").write_text(
        json.dumps({"version": version, "commit": "1" * 40, "target": target})
    )
    buf = io.BytesIO()
    if leaf.endswith(".zip"):
        with zipfile.ZipFile(buf, "w") as z:
            for path in root.rglob("*"):
                z.write(path, path.relative_to(root.parent).as_posix())
    else:
        (root / "link").symlink_to("distribution.json")
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            tar.add(root, "CodaPrism")
    archive = buf.getvalue()
    raw = signed(key, version, archive, dist.tree_digest(root))

    def download(url, out, limit):
        assert url in (up.FEED, up.REPOSITORY + f"/releases/download/v{version}/{leaf}")
        data = raw if url == up.FEED else archive
        assert len(data) <= limit
        out.write(data)
        return len(data), hashlib.sha256(data).hexdigest()

    monkeypatch.setattr(up, "_download", download)
    return raw


def test_off_means_off(tmp_path, monkeypatch):
    assert not up.home().exists() and up.update_status()["policy"] == "off"
    monkeypatch.setattr(up, "_feed", lambda: pytest.fail("should stay offline"))
    assert up.check(background=True)["skipped"]
    assert not up.home().exists()
    up.set_policy("notify")
    assert up.due()
    monkeypatch.setenv("PRISM_NO_UPDATE", "1")
    assert not up.due()
    with pytest.raises(ValueError, match="disabled"):
        up.check()
    with pytest.raises(ValueError, match="host"):
        up._validate_url("https://github.com.example.net/update")


def test_signed_automatic_activation_and_rollback(tmp_path, isolated, monkeypatch):
    release(tmp_path, "8.0.0", isolated, monkeypatch)
    up.set_policy("notify")
    assert up.check(background=True, install=True)["available"]
    assert not up.due() and not up.update_status()["active"]
    up.set_policy("automatic")
    assert up.check(background=True, install=True)["next_launch"] == "8.0.0"
    assert not up.check(install=True)["available"]
    release(tmp_path, "8.1.0", isolated, monkeypatch)
    assert up.check(install=True)["next_launch"] == "8.1.0"
    assert up.rollback()["next_launch"] == "8.0.0"
    assert not up.due()
    assert up.rollback()["next_launch"] == "original"


def test_download_verify_modify_and_reject_replay(tmp_path, isolated, monkeypatch):
    raw = release(tmp_path, "8.2.0", isolated, monkeypatch)
    info = up.parse_feed(raw, dist.target_name())
    folder = tmp_path / "offline"
    path = Path(up.check(download=str(folder))["download"])
    assert up.verify(folder / "updates.json", path)["verified"]
    path.write_bytes(b"truncated")
    with pytest.raises(ValueError, match="signed"):
        up._activate(raw, info, path)
    assert up.update_status()["active"] is None
    up.check(install=True)
    slot = up._root() / "8.2.0"
    (slot / "CodaPrism/distribution.json").write_text("{}")
    with pytest.raises(ValueError, match="installed|Installed"):
        up._verified_slot(slot, "8.2.0")
    release(tmp_path, __version__, isolated, monkeypatch)
    assert not up.check(install=True)["available"]


def test_modified_feed_and_version(isolated):
    data = signed(isolated, "2.0.0", b"demo", "1" * 64)
    entry = json.loads(data)
    entry["signature"] = base64.b64encode(b"0" * 64).decode()
    with pytest.raises(ValueError, match="signature"):
        up.parse_feed(json.dumps(entry).encode(), dist.target_name())
    for v in ("01.2.3", "2.0", "../../../bad", "2.0.0-beta"):
        with pytest.raises(ValueError):
            dist.version_tuple(v)


def test_reject_packages_outside_slot(tmp_path):
    archive = tmp_path / "p.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("CodaPrism/../stray.txt", b"no")
    with pytest.raises(ValueError, match="path"):
        dist.unpack_package(archive, tmp_path / "zip", "windows-x64")
    with tarfile.open(archive, "w:gz") as tar:
        info = tarfile.TarInfo("CodaPrism/shortcut")
        info.type = tarfile.SYMTYPE
        info.linkname = "../../escape"
        tar.addfile(info)
    with pytest.raises(ValueError):
        dist.unpack_package(archive, tmp_path / "tar", "macos-arm64")


def test_publisher_requires_every_reviewed_platform(tmp_path, monkeypatch, isolated):
    from tools import sign_updates

    monkeypatch.setattr(sign_updates, "signing_key", lambda: isolated)
    commit = "a" * 40
    for target in dist.TARGETS:
        if target == "macos-arm64":
            continue
        archive = tmp_path / dist.asset_name(__version__, target)
        data = target.encode()
        archive.write_bytes(data)
        report = {
            "tested": True,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "tree": "b" * 64,
            "version": __version__,
            "commit": commit,
            "target": target,
        }
        (tmp_path / (target + ".json")).write_text(json.dumps(report))

    with pytest.raises(FileNotFoundError):
        sign_updates.sign(tmp_path, commit)
    for invalid in (["invalid"], ["linux-x64"] * 2, list(dist.TARGETS)):
        with pytest.raises(ValueError):
            sign_updates.sign(tmp_path, commit, omit=invalid)
    missing = ["macos-arm64"]
    archive.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Unverified"):
        sign_updates.sign(tmp_path, commit, omit=missing)
    archive.write_bytes(data)
    assert not (tmp_path / "updates.json").exists()
    sign_updates.sign(tmp_path, commit, omit=missing)
    raw = (tmp_path / "updates.json").read_bytes()
    for target in dist.TARGETS:
        if target in missing:
            with pytest.raises(ValueError, match="Malformed"):
                up.parse_feed(raw, target)
        else:
            assert up.parse_feed(raw, target)["commit"] == commit
