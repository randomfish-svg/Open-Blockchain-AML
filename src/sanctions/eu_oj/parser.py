from pathlib import Path

from ..common import ParseResult, SanctionAddress, stats_for_records
from ..opensanctions import read_entities, wallet_address

DATASET = "eu_journal_sanctions"


def parse_eu_journal(path: Path) -> ParseResult:
    records = {}
    for row in read_entities(path, DATASET):
        if row["schema"] != "CryptoWallet" or not row["target"]:
            continue
        properties = row["properties"]
        if "sanction" not in properties.get("topics", []):
            continue
        key = wallet_address(properties)
        if key:
            records[key] = SanctionAddress(
                *key, "EU_OJ", "SANCTION", 100, 100, row["id"],
                {"dataset": DATASET, "holders": properties.get("holder", [])},
            )
    result = list(records.values())
    return result, stats_for_records(result)
