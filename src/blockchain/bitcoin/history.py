import re
from collections.abc import Iterator

from ...core.bitcoin import BitcoinTransaction
from ..addresses import bitcoin_address
from .indexers import (
    BLOCKCHAIN_INFO,
    BLOCKSTREAM,
    BLOCKSTREAM_PAGE_SIZE,
    IndexerError,
    blockchain_page,
    blockstream_page,
)

MAX_REQUESTS = 3
TXID = re.compile(r"[0-9a-f]{64}")


def amounts_by_address(outputs: list[dict], address_key: str) -> dict[str | None, int]:
    amounts = {}
    for output in outputs:
        if not isinstance(output, dict):
            raise TypeError("Expected a Bitcoin transaction output.")
        value = output.get("value")
        if type(value) is not int or not 0 <= value <= 21_000_000 * 100_000_000:
            raise ValueError
        if not value:
            continue
        address = output.get(address_key)
        if address is not None:
            if not isinstance(address, str):
                raise ValueError
            address = bitcoin_address(address)
        amounts[address] = amounts.get(address, 0) + value
    return amounts


def parse_transaction(row: dict, address: str, provider: str) -> BitcoinTransaction | None:
    if not isinstance(row, dict):
        raise TypeError("Expected a Bitcoin transaction.")
    txid = row["hash" if provider == BLOCKCHAIN_INFO else "txid"]
    if not isinstance(txid, str) or not TXID.fullmatch(txid):
        raise ValueError
    if provider == BLOCKCHAIN_INFO:
        height = row["block_height"]
        if height is None:
            return None
        if type(height) is not int or height < 0:
            raise ValueError
        vin, vout = row["inputs"], row["out"]
        if (
            type(row["vin_sz"]) is not int or row["vin_sz"] != len(vin)
            or type(row["vout_sz"]) is not int or row["vout_sz"] != len(vout)
            or type(row["fee"]) is not int
        ):
            raise ValueError
        previous_key, address_key = "prev_out", "addr"
        fee = row["fee"]
    else:
        if row["status"]["confirmed"] is not True:
            raise ValueError
        vin, vout = row["vin"], row["vout"]
        previous_key, address_key = "prevout", "scriptpubkey_address"
        fee = row.get("fee")

    if not isinstance(vin, list) or not vin or not isinstance(vout, list) or not vout:
        raise ValueError
    if not all(isinstance(item, dict) for item in vin):
        raise ValueError

    previous = vin[0].get(previous_key)
    if provider == BLOCKCHAIN_INFO:
        coinbase = (
            isinstance(previous, dict) and previous.get("n") == 0xFFFFFFFF
            and previous.get("tx_index") == 0 and previous.get("value") == 0
        )
    else:
        coinbase = vin[0].get("is_coinbase") is True and previous is None
    if coinbase:
        if len(vin) != 1:
            raise ValueError
        inputs = {}
    else:
        inputs = amounts_by_address([item[previous_key] for item in vin], address_key)
        if not inputs:
            raise ValueError
    outputs = amounts_by_address(vout, address_key)
    if inputs:
        difference = sum(inputs.values()) - sum(outputs.values())
        if difference < 0 or (fee is not None and (type(fee) is not int or fee != difference)):
            raise ValueError
    if address not in inputs and address not in outputs:
        raise ValueError
    return BitcoinTransaction(txid, inputs, outputs)


def parse_page(
    rows: list[dict], address: str, provider: str, seen: set[str],
) -> tuple[list[BitcoinTransaction], int, int]:
    transactions = []
    pending = invalid = 0
    for row in rows:
        try:
            tx = parse_transaction(row, address, provider)
        except (KeyError, TypeError, ValueError):
            invalid += 1
            continue
        if tx is None:
            pending += 1
        elif tx.txid in seen:
            invalid += 1
        else:
            seen.add(tx.txid)
            transactions.append(tx)
    if rows and invalid == len(rows):
        raise IndexerError(f"{provider} returned only unreadable or repeated transactions.")
    return transactions, pending, invalid


def load_history(address: str) -> Iterator[tuple[str, list[BitcoinTransaction], str]]:
    provider = BLOCKCHAIN_INFO
    offset = 0
    cursor = ""
    seen = set()
    expected = None
    pending = 0
    for attempt in range(MAX_REQUESTS):
        warnings = []
        try:
            if provider == BLOCKCHAIN_INFO:
                rows, total = blockchain_page(address, offset)
                if expected is not None and expected != total:
                    warnings.append(
                        "Bitcoin history changed during the check. Retry for complete results."
                    )
                expected = total
                if not rows and offset < total:
                    raise IndexerError("Blockchain.info returned an empty page before the end of history.")
            else:
                rows = blockstream_page(address, cursor)
            transactions, unconfirmed, invalid = parse_page(rows, address, provider, seen)
        except IndexerError as error:
            if provider == BLOCKCHAIN_INFO and attempt + 1 < MAX_REQUESTS:
                if warnings:
                    yield provider, [], " ".join(warnings)
                provider = BLOCKSTREAM
                continue
            yield provider, [], str(error)
            return

        pending += unconfirmed
        if invalid:
            warnings.append(f"Skipped unreadable or repeated Bitcoin transactions: {invalid}.")
        yield provider, transactions, " ".join(warnings)

        if transactions:
            cursor = transactions[-1].txid
        if provider == BLOCKCHAIN_INFO:
            offset += len(rows)
            if offset >= expected:
                return
        elif len(rows) < BLOCKSTREAM_PAGE_SIZE:
            if expected is not None and len(seen) + pending < expected:
                yield provider, [], "Blockstream could not recover all remaining Bitcoin transactions."
            return
    yield provider, [], "Reached the three-request limit. Older Bitcoin transactions may be missing."
