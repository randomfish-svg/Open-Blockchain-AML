import re
from collections.abc import Iterator

from ...core.first_hop import UtxoTransaction
from . import BITCOIN, UtxoNetwork
from .indexers import (
    BLOCKCHAIN_INFO,
    ESPLORA_PAGE_SIZE,
    IndexerError,
    blockchain_page,
    esplora_page,
)

MAX_REQUESTS = 3
TXID = re.compile(r"[0-9a-f]{64}")


def amounts_by_address(
    outputs: list[dict], address_key: str, network: UtxoNetwork,
) -> dict[str | None, int]:
    amounts = {}
    for output in outputs:
        if not isinstance(output, dict):
            raise TypeError("Expected a transaction output.")
        value = output.get("value")
        if type(value) is not int or not 0 <= value <= network.max_amount:
            raise ValueError
        if not value:
            continue
        address = output.get(address_key)
        if address is not None:
            if not isinstance(address, str):
                raise ValueError
            address = network.normalize_address(address)
        amounts[address] = amounts.get(address, 0) + value
    return amounts


def parse_transaction(
    row: dict, address: str, provider: str, network: UtxoNetwork,
) -> UtxoTransaction | None:
    if not isinstance(row, dict):
        raise TypeError("Expected a transaction.")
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
        inputs = amounts_by_address([item[previous_key] for item in vin], address_key, network)
        if not inputs:
            raise ValueError
    outputs = amounts_by_address(vout, address_key, network)
    if inputs:
        difference = sum(inputs.values()) - sum(outputs.values())
        if difference < 0 or (fee is not None and (type(fee) is not int or fee != difference)):
            raise ValueError
    if address not in inputs and address not in outputs:
        raise ValueError
    return UtxoTransaction(txid, inputs, outputs)


def parse_page(
    rows: list[dict], address: str, provider: str, network: UtxoNetwork, seen: set[str],
) -> tuple[list[UtxoTransaction], int, int]:
    transactions = []
    pending = invalid = 0
    for row in rows:
        try:
            tx = parse_transaction(row, address, provider, network)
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


def load_history(
    address: str, network: UtxoNetwork,
) -> Iterator[tuple[str, list[UtxoTransaction], str]]:
    provider = BLOCKCHAIN_INFO if network == BITCOIN else network.esplora_name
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
                rows = esplora_page(network, address, cursor)
            transactions, unconfirmed, invalid = parse_page(rows, address, provider, network, seen)
        except IndexerError as error:
            if provider == BLOCKCHAIN_INFO and attempt + 1 < MAX_REQUESTS:
                if warnings:
                    yield provider, [], " ".join(warnings)
                provider = network.esplora_name
                continue
            yield provider, [], str(error)
            return

        pending += unconfirmed
        if invalid:
            warnings.append(f"Skipped unreadable or repeated {network.name} transactions: {invalid}.")
        yield provider, transactions, " ".join(warnings)

        if transactions:
            cursor = transactions[-1].txid
        if provider == BLOCKCHAIN_INFO:
            offset += len(rows)
            if expected is not None and offset >= expected:
                return
        elif len(rows) < ESPLORA_PAGE_SIZE:
            if expected is not None and len(seen) + pending < expected:
                yield provider, [], "Blockstream could not recover all remaining Bitcoin transactions."
            return
    yield provider, [], f"Reached the three-request limit. Older {network.name} transactions may be missing."
