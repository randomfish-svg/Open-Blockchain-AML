import json
from contextlib import closing
from http.client import HTTPException, HTTPSConnection

from ..addresses import bitcoin_address
from . import UtxoNetwork

BLOCKCHAIN_INFO = "Blockchain.info"
PAGE_SIZE = 500
ESPLORA_PAGE_SIZE = 25
MAX_BYTES = 32 * 1024 * 1024


class IndexerError(RuntimeError):
    pass


def fetch_json(host: str, path: str) -> dict | list:
    try:
        with closing(HTTPSConnection(host, timeout=15)) as connection:
            connection.request("GET", path)
            with connection.getresponse() as response:
                if response.status == 400:
                    raise IndexerError(f"{host} rejected the request. Check the address and network.")
                if response.status == 429:
                    raise IndexerError(f"{host} request limit reached. Retry later.")
                if response.status != 200:
                    raise IndexerError(f"{host} returned HTTP {response.status}. Retry later.")
                data = response.read(MAX_BYTES + 1)
                if len(data) > MAX_BYTES:
                    raise IndexerError(f"The history page from {host} is too large.")
                return json.loads(data)
    except (OSError, HTTPException, ValueError, RecursionError) as error:
        raise IndexerError(f"Could not read transaction history from {host}. Retry later.") from error


def blockchain_page(address: str, offset: int) -> tuple[list[dict], int]:
    data = fetch_json("blockchain.info", f"/rawaddr/{address}?limit={PAGE_SIZE}&offset={offset}")
    if not isinstance(data, dict) or not isinstance(data.get("address"), str):
        raise IndexerError("Unexpected Bitcoin history from Blockchain.info.")
    try:
        returned_address = bitcoin_address(data["address"])
    except ValueError as error:
        raise IndexerError("Invalid address in Blockchain.info history.") from error
    rows = data.get("txs")
    total = data.get("n_tx")
    if (
        returned_address != address or type(total) is not int or total < 0
        or not isinstance(rows, list) or len(rows) > PAGE_SIZE
        or offset + len(rows) > total
    ):
        raise IndexerError("Inconsistent Bitcoin history from Blockchain.info.")
    return rows, total


def esplora_page(network: UtxoNetwork, address: str, cursor: str) -> list[dict]:
    path = f"/api/address/{address}/txs/chain"
    if cursor:
        path += "/" + cursor
    rows = fetch_json(network.esplora_host, path)
    if not isinstance(rows, list) or len(rows) > ESPLORA_PAGE_SIZE:
        raise IndexerError(f"Unexpected {network.name} history from {network.esplora_name}.")
    return rows
