import json
from contextlib import closing
from dataclasses import dataclass, field
from http.client import HTTPException, HTTPSConnection
from threading import Lock
from time import monotonic, sleep
from urllib.parse import urlencode

PAGE_SIZE = 1000
_request_lock = Lock()
_next_request = 0.0


class IndexerError(RuntimeError):
    pass


@dataclass(frozen=True)
class TonCenter:
    api_key: str = field(default="", repr=False)

    def get_actions(self, address: str, offset: int, end_lt: int | None) -> list[dict]:
        params = {
            "account": address,
            "action_type": ["ton_transfer", "jetton_transfer"],
            "limit": PAGE_SIZE,
            "offset": offset,
            "sort": "desc",
        }
        if end_lt is not None:
            params["end_lt"] = end_lt
        data = self._request("/api/v3/actions?" + urlencode(params, doseq=True))
        actions = data.get("actions") if isinstance(data, dict) else None
        if not isinstance(actions, list) or len(actions) > PAGE_SIZE:
            raise IndexerError("Unexpected history format from TON Center. Retry later.")
        return actions

    def _request(self, path: str) -> dict:
        global _next_request
        headers = {
            "Accept": "application/json",
            "User-Agent": "Open-Blockchain-AML/1.0 (+https://github.com/randomfish-svg/Open-Blockchain-AML)",
        }
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        try:
            with closing(HTTPSConnection("toncenter.com", timeout=20)) as connection:
                # Space calls from the response headers so TLS latency cannot bunch requests together.
                with _request_lock:
                    delay = _next_request - monotonic()
                    if delay > 0:
                        sleep(delay)
                    connection.request("GET", path, headers=headers)
                    response = connection.getresponse()
                    _next_request = monotonic() + (0.11 if self.api_key else 1.05)
                with response:
                    if response.status == 429:
                        raise IndexerError("TON Center rate limit reached. Retry later or check your API quota.")
                    if response.status in (401, 403):
                        raise IndexerError("TON Center denied access. Check your API key and network settings.")
                    if response.status != 200:
                        raise IndexerError(f"TON Center returned HTTP {response.status}. Retry later.")
                    return json.load(response)
        except (HTTPException, OSError, ValueError):
            raise IndexerError("Could not read the TON Center response. Check your connection and retry.") from None
