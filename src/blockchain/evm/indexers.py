import json
import re
from contextlib import closing
from dataclasses import dataclass, field
from http.client import HTTPException, HTTPSConnection
from urllib.parse import quote, urlencode

from .network import Network


class IndexerError(RuntimeError):
    pass


def transaction_hash(row: dict) -> str | None:
    value = row.get("hash")
    if isinstance(value, str) and re.fullmatch(r"0x[0-9a-fA-F]{64}", value):
        return value.lower()
    return None


@dataclass(frozen=True)
class Indexer:
    network: Network
    api_key: str = field(repr=False)

    def _request(self, path: str, payload: dict | None = None) -> dict:
        provider = self.network.provider
        try:
            with closing(HTTPSConnection(self.network.host, timeout=15)) as connection:
                if payload is None:
                    connection.request("GET", path)
                else:
                    connection.request(
                        "POST", path, json.dumps(payload), {"Content-Type": "application/json"}
                    )
                with connection.getresponse() as response:
                    if response.status == 403:
                        raise IndexerError(
                            f"{provider} denied access to {self.network.name}. "
                            "Check the API key and network permissions."
                        )
                    if response.status == 429:
                        raise IndexerError(f"{provider} request limit reached. Retry later.")
                    if response.status != 200:
                        raise IndexerError(f"{provider} returned HTTP {response.status}.")
                    data = json.load(response)
        except (HTTPException, OSError, ValueError):
            raise IndexerError(f"Could not read the {provider} response. Retry later.") from None
        if not isinstance(data, dict):
            raise IndexerError(f"Unexpected response from {provider}.")
        return data


class Etherscan(Indexer):
    PAGE_SIZE = 1000

    def get_history(self, address: str, action: str = "txlist", page: int = 1) -> list[dict]:
        if action not in ("txlist", "tokentx", "txlistinternal") or page < 1:
            raise ValueError("Select a supported Etherscan action and a positive page number.")
        query = urlencode({
            "chainid": self.network.chain_id,
            "module": "account",
            "action": action,
            "address": address,
            "page": page,
            "offset": self.PAGE_SIZE,
            "sort": "desc",
            "apikey": self.api_key,
        })
        data = self._request(f"/v2/api?{query}")
        if data.get("message") == "No transactions found" and data.get("result") == []:
            return []
        if data.get("status") != "1" or not isinstance(data.get("result"), list):
            raise IndexerError("Etherscan rejected the request. Check the API key and quota.")
        return data["result"]


class Alchemy(Indexer):
    def get_transfers(self, address: str, direction: str, page_key: str | None = None) -> dict:
        if direction not in ("incoming", "outgoing"):
            raise ValueError("Select incoming or outgoing transfers.")
        address_field = "toAddress" if direction == "incoming" else "fromAddress"
        params = {
            address_field: address,
            "fromBlock": "0x0",
            "toBlock": "latest",
            "category": ["external", "internal", "erc20"],
            "order": "desc",
            "excludeZeroValue": True,
        }
        if page_key:
            params["pageKey"] = page_key
        data = self._request(
            "/v2/" + quote(self.api_key, safe=""),
            {"id": 1, "jsonrpc": "2.0", "method": "alchemy_getAssetTransfers", "params": [params]},
        )
        result = data.get("result")
        if data.get("error") or not isinstance(result, dict):
            raise IndexerError("Alchemy rejected the request. Check the API key and quota.")
        if not isinstance(result.get("transfers"), list):
            raise IndexerError("Unexpected response from Alchemy.")
        return result
