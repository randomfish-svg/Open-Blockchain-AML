import json
from contextlib import closing
from dataclasses import dataclass, field
from http.client import HTTPException, HTTPSConnection
from threading import Lock
from time import monotonic, sleep
from urllib.parse import urlencode

from . import USDT_CONTRACT

PAGE_SIZE = 200
_request_lock = Lock()
_next_request = 0.0


class IndexerError(RuntimeError):
    pass


class RateLimitError(IndexerError):
    pass


@dataclass(frozen=True)
class HistoryPage:
    rows: list[dict]
    cursor: str = ""
    warning: str = ""


@dataclass(frozen=True)
class TronGrid:
    api_key: str = field(default="", repr=False)

    def get_history(self, address: str, symbol: str, cursor: str = "") -> HistoryPage:
        path = f"/v1/accounts/{address}/transactions"
        params = {"only_confirmed": "true", "limit": str(PAGE_SIZE)}
        if symbol == "USDT":
            path += "/trc20"
            params["contract_address"] = USDT_CONTRACT
        elif symbol != "TRX":
            raise ValueError("Select TRX or USDT.")
        if cursor:
            params["fingerprint"] = cursor
        data = self._request(f"{path}?{urlencode(params)}")
        if not isinstance(data, dict) or data.get("success") is not True:
            raise IndexerError("TronGrid rejected the request. Check your key or quota and retry.")
        rows = data.get("data")
        meta = data.get("meta")
        if not isinstance(rows, list) or len(rows) > PAGE_SIZE:
            raise IndexerError("Unexpected history format from TronGrid.")
        if not isinstance(meta, dict) or meta.get("page_size", len(rows)) != len(rows):
            return HistoryPage(rows, warning=f"TronGrid could not confirm the {symbol} page size.")
        next_cursor = meta.get("fingerprint", "")
        if not isinstance(next_cursor, str) or (cursor and next_cursor == cursor):
            return HistoryPage(rows, warning=f"TronGrid returned an invalid {symbol} history cursor.")
        links = meta.get("links")
        has_next = isinstance(links, dict) and links.get("next")
        if not next_cursor and (len(rows) == PAGE_SIZE or has_next):
            return HistoryPage(rows, warning=f"Older {symbol} records may be missing. TronGrid omitted the cursor.")
        return HistoryPage(rows, next_cursor)

    def _request(self, path: str) -> dict:
        global _next_request
        headers = {"TRON-PRO-API-KEY": self.api_key} if self.api_key else {}
        try:
            with closing(HTTPSConnection("api.trongrid.io", timeout=15)) as connection:
                # Space calls from the response headers so TLS latency cannot bunch requests together.
                with _request_lock:
                    delay = _next_request - monotonic()
                    if delay > 0:
                        sleep(delay)
                    connection.request("GET", path, headers=headers)
                    response = connection.getresponse()
                    _next_request = monotonic() + (0.5 if self.api_key else 1.1)
                with response:
                    if response.status == 429:
                        raise RateLimitError("TronGrid rate limit reached. Retry later or check your API quota.")
                    if response.status in (401, 403):
                        raise IndexerError("TronGrid denied access. Check your API key or quota.")
                    if response.status != 200:
                        raise IndexerError(f"TronGrid returned HTTP {response.status}. Retry later.")
                    return json.load(response)
        except (HTTPException, OSError, ValueError):
            raise IndexerError("Could not read the TronGrid response. Check your connection and retry.") from None
