import re
from collections import deque
from collections.abc import Iterator
from time import monotonic, sleep

from ...core.first_hop import Transfer
from ..addresses import RE_EVM
from .indexers import Alchemy, IndexerError, transaction_hash

MAX_REQUESTS = 3
REQUEST_INTERVAL = 0.4


def parse_transfer(row: dict, address: str, incoming: bool, native: str) -> Transfer | None:
    sender = str(row.get("from") or "").lower()
    recipient = str(row.get("to") or "").lower()
    if not RE_EVM.fullmatch(sender) or not RE_EVM.fullmatch(recipient):
        raise ValueError
    if (recipient if incoming else sender) != address:
        raise ValueError
    if sender == recipient:
        return None

    raw = row.get("rawContract")
    if not isinstance(raw, dict):
        raise TypeError("Expected raw transfer data.")
    value = str(raw.get("value", ""))
    if not re.fullmatch(r"0x[0-9a-fA-F]{1,64}", value):
        raise ValueError
    amount = int(value, 16)
    if not amount:
        return None

    peer = sender if incoming else recipient
    txid = transaction_hash(row)
    category = row.get("category")
    if category in ("external", "internal"):
        return Transfer(peer, incoming, amount, native, 18, txid=txid)
    contract = str(raw.get("address") or "").lower()
    if category != "erc20" or not RE_EVM.fullmatch(contract):
        raise ValueError
    symbol = str(row.get("asset") or "").strip()
    if not symbol or not symbol.isprintable() or len(symbol) > 16:
        symbol = "Token"
    precision = str(raw.get("decimal", ""))
    decimals = int(precision, 16) if re.fullmatch(r"0x[0-9a-fA-F]{1,2}", precision) else None
    return Transfer(peer, incoming, amount, symbol, decimals, contract, txid)


def load_alchemy_history(client: Alchemy, address: str) -> Iterator[tuple[list[Transfer], str]]:
    pages: deque[tuple[str, str | None]] = deque([("incoming", None), ("outgoing", None)])
    seen = set()
    next_request = 0.0
    for _ in range(MAX_REQUESTS):
        if not pages:
            break
        direction, cursor = pages.popleft()
        delay = next_request - monotonic()
        if delay > 0:
            sleep(delay)
        next_request = monotonic() + REQUEST_INTERVAL
        try:
            result = client.get_transfers(address, direction, cursor)
        except IndexerError as error:
            yield [], f"{direction.capitalize()} transfers unavailable. {error}"
            continue

        transfers = []
        invalid = 0
        for row in result["transfers"]:
            if not isinstance(row, dict):
                invalid += 1
                continue
            try:
                transfer = parse_transfer(
                    row, address, direction == "incoming", client.network.native_symbol,
                )
            except (TypeError, ValueError):
                invalid += 1
                continue
            if transfer is None:
                continue
            event_id = row.get("uniqueId")
            if isinstance(event_id, str) and event_id:
                if event_id in seen:
                    continue
                seen.add(event_id)
            transfers.append(transfer)

        warning = ""
        if invalid:
            warning = f"Skipped {invalid} unreadable {direction} transfer{'s' if invalid != 1 else ''}."
        yield transfers, warning
        page_key = result.get("pageKey")
        if page_key is None:
            continue
        if not isinstance(page_key, str) or not page_key.strip():
            yield [], f"Alchemy could not load older {direction} transfers. Retry the check."
            continue
        pages.append((direction, page_key))

    if pages:
        directions = "incoming and outgoing" if len(pages) == 2 else pages[0][0]
        yield [], f"The three-request limit excluded older {directions} transfers."
