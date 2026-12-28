from collections.abc import Iterator
from time import monotonic, sleep

from ...core.first_hop import Transfer
from ..addresses import RE_EVM
from .indexers import Etherscan, IndexerError, transaction_hash

HISTORY = {
    "txlist": ("Native transfers", None),
    "tokentx": ("ERC-20 transfers", "logIndex"),
    "txlistinternal": ("Internal transfers", "traceId"),
}


def parse_transfer(row: dict, address: str, action: str, native: str) -> Transfer | None:
    if str(row.get("isError")) == "1" or str(row.get("txreceipt_status")) == "0":
        return None

    value = str(row.get("value", ""))
    if not value.isdecimal() or len(value) > 78:
        raise ValueError
    amount = int(value)
    if not amount:
        return None

    sender = str(row.get("from", "")).lower()
    recipient = str(row.get("to") or "").lower()
    if not recipient and action != "tokentx":
        recipient = str(row.get("contractAddress", "")).lower()
    if not RE_EVM.fullmatch(sender) or not RE_EVM.fullmatch(recipient):
        raise ValueError
    if sender == recipient or address not in (sender, recipient):
        return None

    incoming = recipient == address
    peer = sender if incoming else recipient
    txid = transaction_hash(row)
    if action != "tokentx":
        return Transfer(peer, incoming, amount, native, 18, txid=txid)

    contract = str(row.get("contractAddress", "")).lower()
    if not RE_EVM.fullmatch(contract):
        raise ValueError
    symbol = str(row.get("tokenSymbol") or "").strip()
    if not symbol.isprintable() or not symbol or len(symbol) > 16:
        symbol = "Token"
    precision = str(row.get("tokenDecimal", ""))
    decimals = int(precision) if precision.isdecimal() and len(precision) <= 3 else None
    if decimals is not None and decimals > 255:
        decimals = None
    return Transfer(peer, incoming, amount, symbol, decimals, contract, txid)


def load_etherscan_history(client: Etherscan, address: str) -> Iterator[tuple[list[Transfer], str]]:
    native = client.network.native_symbol
    failures: dict[str, list[str]] = {}
    next_request = 0.0
    for action, (label, position_field) in HISTORY.items():
        delay = next_request - monotonic()
        if delay > 0:
            sleep(delay)
        next_request = monotonic() + 0.35
        try:
            rows = client.get_history(address, action)
        except IndexerError as error:
            failures.setdefault(str(error), []).append(label)
            continue

        transfers = []
        seen = set()
        issues = []
        if len(rows) >= client.PAGE_SIZE:
            issues.append(f"latest {client.PAGE_SIZE:,} records")
        invalid = 0
        for row in rows:
            if not isinstance(row, dict):
                invalid += 1
                continue
            try:
                transfer = parse_transfer(row, address, action, native)
            except ValueError:
                invalid += 1
                continue
            if transfer is None:
                continue

            # ERC-20 events without log indices can legitimately look identical.
            position = row.get(position_field) if position_field else 0
            if row.get("hash") and position is not None:
                key = (str(row["hash"]).lower(), str(position))
                if key in seen:
                    continue
                seen.add(key)
            transfers.append(transfer)

        if invalid:
            issues.append(f"skipped {invalid} unreadable record{'s' if invalid != 1 else ''}")
        warning = f"{label} · {', '.join(issues)}." if issues else ""
        yield transfers, warning

    for reason, labels in failures.items():
        missing = "All transfers" if len(labels) == len(HISTORY) else ", ".join(labels)
        yield [], f"{missing} unavailable. {reason}"
