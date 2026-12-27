"""Generate a per-user release key and sign a complete, reviewed set of Prism archives.

This utility runs on the publisher's Windows workstation. No private signing
material is written to the repository, passed on the command line or sent to CI.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def signing_key(create=False):
    import win32crypt

    key_path = (
        Path(os.environ["LOCALAPPDATA"]) / "Coda" / "Signing" / "Prism-ed25519.dpapi"
    )
    if create:
        key_path.parent.mkdir(parents=True, exist_ok=True)
        new_key = Ed25519PrivateKey.generate()
        encrypted = win32crypt.CryptProtectData(
            new_key.private_bytes_raw(),
            "Coda Prism release signing",
            None,
            None,
            None,
            1,
        )
        with key_path.open("xb") as f:
            f.write(encrypted)
    _, buf = win32crypt.CryptUnprotectData(key_path.read_bytes(), None, None, None, 1)
    return Ed25519PrivateKey.from_private_bytes(buf)


def sign(folder: Path, commit: str, *, omit=()):
    from prism import __version__, updates

    excluded = set(omit)
    included = [target for target in updates.TARGETS if target not in excluded]
    if (
        not included
        or len(excluded) != len(omit)
        or excluded.difference(updates.TARGETS)
    ):
        raise ValueError("Invalid or repeated exclusion, or no platforms left")
    key = signing_key()
    if key.public_key().public_bytes_raw() != updates.PUBLIC_KEY:
        raise ValueError("Local key does not match the compiled public key")
    files = {}
    for target in included:
        filename = updates.asset_name(__version__, target)
        archive = folder / filename
        report = json.loads((folder / (target + ".json")).read_bytes())
        if (report["version"], report["commit"], report["target"]) != (
            __version__,
            commit,
            target,
        ):
            raise ValueError(f"Wrong input identity for {target}")
        with archive.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        size = archive.stat().st_size
        if (
            report["sha256"] != digest
            or report["bytes"] != size
            or not report["tested"]
        ):
            raise ValueError(f"Unverified archive for {target}")
        files[target] = {
            "file": filename,
            "bytes": size,
            "sha256": digest,
            "tree": report["tree"],
        }
    body = {
        "schema": "coda-prism/1",
        "version": __version__,
        "commit": commit,
        "artifacts": files,
    }
    data = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("ascii")
    envelope = {
        "payload": base64.b64encode(data).decode(),
        "signature": base64.b64encode(key.sign(data)).decode(),
    }
    raw = (json.dumps(envelope, indent=2) + "\n").encode()
    for target in files:
        updates.parse_feed(raw, target)
    with (folder / "updates.json").open("xb") as f:
        f.write(raw)
    print(f"Signed {len(files)} checked packages for {__version__} at {commit}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True, dest="command")
    sub.add_parser("init")
    sub.add_parser("public")
    p = sub.add_parser("sign")
    p.add_argument("folder", type=Path)
    p.add_argument("commit")
    p.add_argument(
        "--omit",
        action="append",
        default=[],
        metavar="TARGET",
        help="Explicitly leave a platform out of this release. Repeat per platform.",
    )
    args = parser.parse_args()
    if args.command == "sign":
        sign(args.folder, args.commit, omit=args.omit)
    else:
        print(
            "Public update verification key",
            signing_key(args.command == "init").public_key().public_bytes_raw().hex(),
        )
