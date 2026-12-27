"""Publish signed wallet labels from the local Intelligence database."""

import argparse
import json
import math
import os
import shutil
import sqlite3
import subprocess
from collections.abc import Iterator
from contextlib import closing
from datetime import date
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import urlencode

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from src.database.label_snapshot import CHUNK_SIZE, archive_files, read_version, zstd
from src.services.label_updates import PUBLIC_KEY, verify_manifest

from .build_labels import RELEASES, SIGNING_KEY, build_release, describe_file

REPOSITORY = "randomfish-svg/Open-Blockchain-AML-Data"
SOURCE = RELEASES.parents[2] / "Open-Blockchain-AML-Intelligence/data/databases/labels.db"


def github_token() -> str:
    token = os.environ.get("OPEN_AML_RELEASE_TOKEN", "").strip()
    if not token and shutil.which("secret-tool"):
        result = subprocess.run(
            ["secret-tool", "lookup", "service", "github.com", "repository", REPOSITORY],
            capture_output=True, text=True, check=False,
        )
        if result.returncode == 0:
            token = result.stdout.strip()
    if not token or not token.isascii() or not token.isprintable() or " " in token:
        raise RuntimeError(
            f"Create a token with Contents read/write permission for {REPOSITORY}. "
            "Set OPEN_AML_RELEASE_TOKEN or run "
            f"secret-tool store --label='AML Releases' service github.com repository {REPOSITORY}"
        )
    return token


def upload_chunks(asset: Path) -> Iterator[bytes]:
    size = asset.stat().st_size
    milestone = 10
    with asset.open("rb") as stream:
        while chunk := stream.read(CHUNK_SIZE):
            yield chunk
            progress = stream.tell() * 100 // size
            if size > CHUNK_SIZE and (progress >= milestone or progress == 100):
                print(f"{asset.name} · {progress}% sent", flush=True)
                milestone = (progress // 10 + 1) * 10


class GitHub:
    def __init__(self, token: str):
        self.token = token

    def request(
        self, method: str, path: str, *, data: dict | None = None, asset: Path | None = None,
    ) -> list | dict:
        host = "uploads.github.com" if asset else "api.github.com"
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "Open-Blockchain-AML-Data",
        }
        endpoint = f"/repos/{REPOSITORY}/releases{path}"
        with closing(HTTPSConnection(host, timeout=300, blocksize=CHUNK_SIZE)) as connection:
            if asset:
                headers["Content-Type"] = "application/octet-stream"
                headers["Content-Length"] = str(asset.stat().st_size)
                endpoint += "?" + urlencode({"name": asset.name})
                with closing(upload_chunks(asset)) as chunks:
                    connection.request(method, endpoint, body=chunks, headers=headers)
            else:
                headers["Content-Type"] = "application/json"
                body = json.dumps(data).encode() if data is not None else None
                connection.request(method, endpoint, body=body, headers=headers)
            response = connection.getresponse()
            if not 200 <= response.status < 300:
                if response.status in (401, 403, 404):
                    raise RuntimeError(
                        f"GitHub HTTP {response.status}. Check the token, repository access and API limits."
                    )
                raise RuntimeError(f"GitHub returned HTTP {response.status} for {method} {path}.")
            return json.load(response)


def prepare_release(version: date) -> tuple[Path, dict, dict]:
    folder = RELEASES / version.strftime("v%Y.%m.%d")
    if not folder.exists():
        if not SOURCE.is_file() or read_version(SOURCE):
            raise RuntimeError(f"Expected a working Intelligence database at {SOURCE}.")
        key = Ed25519PrivateKey.from_private_bytes(SIGNING_KEY.read_bytes())
        if key.public_key() != PUBLIC_KEY:
            raise RuntimeError("The signing key does not match the app's public key.")
        print(f"Building {folder.name} from {SOURCE}…", flush=True)
        build_release(SOURCE, RELEASES, version, key)
    print(f"Verifying {folder}…", flush=True)
    metadata = folder / "manifest.json"
    signature = folder / "manifest.sig"
    manifest = verify_manifest(metadata.read_bytes(), signature.read_bytes())
    if manifest["version"] != version.isoformat():
        raise ValueError("The signed version does not match the release date.")
    files = archive_files(manifest["archive"])
    for name, info in files.items():
        if info["size"] >= 2**31 or describe_file(folder / name) != info:
            raise ValueError(f"Invalid release asset {name}. Check the signed release folder.")
    files[metadata.name] = describe_file(metadata)
    files[signature.name] = describe_file(signature)
    return folder, manifest, files


def release_notes(manifest: dict) -> str:
    counts = manifest["counts"]
    space = manifest["database"]["size"] + manifest["archive"]["size"] + 64 * CHUNK_SIZE
    return (
        f"**{counts['addresses']:,} address records** across **{counts['entities']:,} entities**.\n\n"
        "Cluster labels are estimates. They do not prove ownership or establish sanctions status.\n\n"
        f"Update Open Blockchain AML before installing this schema v{manifest['schema_version']} snapshot. "
        f"Allow {math.ceil(space / 1e9)} GB of free space. The app downloads all parts automatically "
        "and verifies the signature and checksums.\n\n"
        "### Sources and attribution\n\n"
        "Sources include [WalletExplorer](https://www.walletexplorer.com/), "
        "[BlockSec](https://blocksec.com/), [OrangeLens](https://orangelens.io/) and "
        "[DefiLlama Adapters](https://github.com/DefiLlama/DefiLlama-Adapters/tree/dd10cb4a63ccc60b02793715cf3a18d6efd77ebc/).\n\n"
        f"[Open-Blockchain-AML-Data](https://github.com/{REPOSITORY}) · "
        "[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) for original contributions. "
        f"[Third-party terms apply](https://github.com/{REPOSITORY}/blob/main/ATTRIBUTION.md)."
    )


def check_assets(release: dict, files: dict) -> set[str]:
    uploaded = set()
    for asset in release["assets"]:
        name = asset["name"]
        expected = files.get(name)
        if (
            not expected or asset["state"] != "uploaded" or asset["size"] != expected["size"]
            or asset.get("digest") != "sha256:" + expected["sha256"]
        ):
            raise RuntimeError(f"Check {name} in the GitHub draft. No assets were overwritten.")
        uploaded.add(name)
    return uploaded


def publish_release(api: GitHub, folder: Path, manifest: dict, files: dict, *, draft: bool) -> str:
    tag = folder.name
    releases = api.request("GET", "?per_page=100")
    release = next((item for item in releases if item["tag_name"] == tag), None)
    if release and not release["draft"]:
        raise RuntimeError(f"{tag} was already published. Use a new date.")
    if any(not item["draft"] and item["tag_name"] > tag for item in releases):
        raise RuntimeError("A newer version is already published. Use a new date.")
    title = f"Wallet labels · {manifest['version']}"
    if release and (release["name"] != title or release["prerelease"]):
        raise RuntimeError(f"An unrelated draft already uses {tag}. Check GitHub Releases.")
    if release is None:
        release = api.request("POST", "", data={
            "tag_name": tag, "name": title, "body": release_notes(manifest), "draft": True,
        })
    path = f"/{release['id']}"
    uploaded = check_assets(release, files)
    for name in files:
        if name not in uploaded:
            print(f"Uploading {name}…", flush=True)
            api.request("POST", f"{path}/assets", asset=folder / name)
    release = api.request("GET", path)
    if not release["draft"] or release["tag_name"] != tag or check_assets(release, files) != files.keys():
        raise RuntimeError("GitHub draft verification failed. Check the release before retrying.")
    if not draft:
        release = api.request("PATCH", path, data={"draft": False, "make_latest": "true"})
        if release["draft"] or release["tag_name"] != tag:
            raise RuntimeError(f"GitHub did not confirm publication of {tag}. Check GitHub Releases.")
    return release["html_url"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "version", nargs="?", type=date.fromisoformat, default=date.today(),
        help="Release date in YYYY-MM-DD format. Defaults to today. Reuses signed builds to resume.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--draft", action="store_true", help="Upload and verify assets without publishing.")
    mode.add_argument("--publish", action="store_true", help="Upload, verify and publish as Latest.")
    args = parser.parse_args()
    try:
        folder, manifest, files = prepare_release(args.version)
        if not (args.draft or args.publish):
            print(release_notes(manifest))
            print(f"Verified {len(files)} local files. Use --draft or --publish to upload.")
            return
        api = GitHub(github_token())
        print(publish_release(api, folder, manifest, files, draft=args.draft))
    except (OSError, HTTPException, EOFError, RuntimeError, ValueError, sqlite3.Error, zstd.ZstdError) as error:
        parser.exit(1, f"Label release failed. {error}\n")


if __name__ == "__main__":
    main()
