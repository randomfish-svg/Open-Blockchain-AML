import re
from collections.abc import Iterator

from ...core.first_hop import Transfer
from ..addresses import is_tron_address
from ..base58 import b58check_encode
from . import USDT_CONTRACT
from .indexer import IndexerError, RateLimitError, TronGrid

MAX_REQUESTS = 3


def tron_address(value: str) -> str:
    if re.fullmatch(r"41[0-9a-fA-F]{40}", value):
        return b58check_encode(bytes.fromhex(value))
    if is_tron_address(value):
        return value
    raise ValueError("Invalid TRON address.")


def parse_transfer(row: dict, address: str, symbol: str) -> Transfer | None:
    if symbol == "USDT":
        if row["type"] != "Transfer" or row["token_info"]["address"] != USDT_CONTRACT:
            return None
        sender = tron_address(row["from"])
        recipient = tron_address(row["to"])
        value = row["value"]
        txid = row.get("transaction_id")
        contract = USDT_CONTRACT
    else:
        action = row["raw_data"]["contract"][0]
        if action["type"] != "TransferContract" or row["ret"][0]["contractRet"] != "SUCCESS":
            return None
        params = action["parameter"]["value"]
        sender = tron_address(params["owner_address"])
        recipient = tron_address(params["to_address"])
        value = params["amount"]
        txid = row.get("txID")
        contract = ""

    if not re.fullmatch(r"[0-9]{1,78}", str(value)):
        raise ValueError("Invalid transfer amount.")
    amount = int(value)
    if not amount or sender == recipient or address not in (sender, recipient):
        return None
    incoming = recipient == address
    peer = sender if incoming else recipient
    if not isinstance(txid, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", txid):
        txid = None
    return Transfer(peer, incoming, amount, symbol, 6, contract, txid.lower() if txid else None)


def load_tron_history(client: TronGrid, address: str) -> Iterator[tuple[list[Transfer], str]]:
    # Read both assets before spending the last request on older transfers.
    pending = [("USDT", ""), ("TRX", "")]
    previous_pages = {}
    for _ in range(MAX_REQUESTS):
        if not pending:
            break
        symbol, cursor = pending.pop(0)
        try:
            page = client.get_history(address, symbol, cursor)
        except RateLimitError as error:
            yield [], f"TRON history incomplete. {error}"
            return
        except IndexerError as error:
            yield [], f"{symbol} history unavailable. {error}"
            continue

        # A transaction can emit several identical USDT transfers. Only skip a repeated page.
        if cursor and page.rows and page.rows == previous_pages[symbol]:
            yield [], f"TronGrid repeated a {symbol} page. Older records may be missing."
            continue
        transfers = []
        invalid = 0
        for row in page.rows:
            try:
                transfer = parse_transfer(row, address, symbol)
            except (KeyError, IndexError, TypeError, ValueError):
                invalid += 1
                continue
            if transfer:
                transfers.append(transfer)
        issues = []
        if invalid:
            issues.append(f"Skipped {invalid} invalid {symbol} records.")
        if any(transfer.txid is None for transfer in transfers):
            issues.append(f"Missing {symbol} transaction IDs.")
        if page.warning:
            issues.append(page.warning)
        if page.cursor:
            previous_pages[symbol] = page.rows
            pending.append((symbol, page.cursor))
        yield transfers, " ".join(issues)

    if pending:
        assets = " and ".join(symbol for symbol, _ in pending)
        yield [], f"Reached the three-request limit. Older {assets} records may be missing."
