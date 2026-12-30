import hashlib
import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import TypedDict

from ..blockchain.addresses import normalize_address
from .common import find_addresses_in_text

OPENSANCTIONS_ENABLED = os.getenv("OPENAML_OPENSANCTIONS", "1") != "0"
BASE_URL = "https://data.opensanctions.org/datasets/latest"


class Entity(TypedDict):
    id: str
    schema: str
    target: bool
    properties: dict[str, list[str]]


def verify_export(path: Path, index: Path, dataset: str, filename: str) -> None:
    if index.stat().st_size > 1024 * 1024:
        raise ValueError("Unexpected OpenSanctions index size.")
    metadata = json.loads(index.read_bytes())
    if not isinstance(metadata, dict) or metadata.get("name") != dataset or metadata.get("result") != "success":
        raise ValueError("OpenSanctions did not publish a successful export.")
    resources = metadata.get("resources")
    if not isinstance(resources, list) or not resources:
        raise ValueError("Missing OpenSanctions resources.")
    for resource in resources:
        if isinstance(resource, dict) and resource.get("name") == filename:
            with path.open("rb") as stream:
                checksum = hashlib.file_digest(stream, "sha1").hexdigest()
            if path.stat().st_size != resource.get("size") or checksum != resource.get("checksum"):
                raise ValueError("The export does not match the OpenSanctions index.")
            return
    raise ValueError(f"OpenSanctions is missing {filename}.")


def read_entities(path: Path, dataset: str) -> Iterator[Entity]:
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            if (
                not isinstance(row, dict) or not isinstance(row.get("datasets"), list)
                or dataset not in row["datasets"] or not isinstance(row.get("schema"), str)
            ):
                raise ValueError(f"Invalid record in {dataset}.")
            if row["schema"] not in ("Sanction", "CryptoWallet"):
                continue
            props = row.get("properties")
            target = row.get("target", False) if row["schema"] == "Sanction" else row.get("target")
            if (
                not isinstance(row.get("id"), str) or not row["id"]
                or not isinstance(target, bool) or not isinstance(props, dict)
                or any(not isinstance(values, list) or not all(isinstance(v, str) for v in values)
                       for values in props.values())
            ):
                raise ValueError(f"Invalid {row['schema']} in {dataset}.")
            yield Entity(id=row["id"], schema=row["schema"], target=target, properties=props)


def wallet_address(properties: dict[str, list[str]]) -> tuple[str, str] | None:
    keys = properties.get("publicKey", [])
    assets = properties.get("blockchain") or properties.get("currency", [])
    if len(keys) != 1 or len(assets) != 1:
        return None
    address = keys[0].strip()
    asset = assets[0].upper()
    for chain, match in find_addresses_in_text(address, strict=True):
        if match != address:
            continue
        if chain == "evm" and asset in ("ETH", "BSC"):
            chain = asset.lower()
        elif chain == "tron":
            if asset not in ("TRON", "TRX", "USDT"):
                continue
        elif chain == "ton":
            if asset not in ("TON", "TONCOIN", "USDT"):
                continue
        elif chain.upper() != asset:
            continue
        return chain, normalize_address(address, chain)
    return None
