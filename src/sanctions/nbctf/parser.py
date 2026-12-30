from collections import defaultdict
from datetime import date
from pathlib import Path

from ..common import ParseResult, SanctionAddress, stats_for_records
from ..opensanctions import read_entities, wallet_address

DATASET = "il_mod_crypto"


def parse_nbctf(path: Path) -> ParseResult:
    wallets: dict[str, tuple[str, str]] = {}
    orders = defaultdict(list)
    for row in read_entities(path, DATASET):
        props = row["properties"]
        if row["schema"] == "CryptoWallet" and row["target"]:
            key = wallet_address(props)
            if key:
                wallets[row["id"]] = key
        elif row["schema"] == "Sanction":
            kind, = props.get("provisions", [])
            if kind not in ("FO (Forfeiture)", "ASO (Seizure)"):
                continue
            reference, = props.get("authorityId", [])
            start, = props.get("startDate", [])
            end, = props.get("endDate", [None])
            if not reference or not props.get("entity") or (kind == "ASO (Seizure)" and not end):
                raise ValueError("Incomplete NBCTF order.")
            start_date = date.fromisoformat(start)
            end_date = date.fromisoformat(end) if end else None
            if end_date and end_date < start_date:
                raise ValueError("Invalid NBCTF order dates.")
            for wallet in props["entity"]:
                orders[wallet].append({
                    "reference": reference, "start": start_date.isoformat(),
                    "end": end_date.isoformat() if end_date else None,
                    "urls": props.get("sourceUrl", []),
                })

    grouped = defaultdict(dict)
    for wallet, key in wallets.items():
        for order in orders[wallet]:
            grouped[key][order["reference"]] = order
    records = [
        SanctionAddress(
            chain, address, "NBCTF", "SEIZURE_OR_FORFEITURE", 0, 100, DATASET,
            {"orders": list(entries.values())},
        )
        for (chain, address), entries in grouped.items()
    ]
    return records, stats_for_records(records)
