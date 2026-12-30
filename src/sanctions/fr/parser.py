import gzip
import json
import re
from pathlib import Path

from ..common import ParseResult, listed_addresses, stats_for_records

FRENCH_REGISTER = (
    "https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/"
    "registre-national-des-gels/exports/json"
)

# The register sometimes concatenates multiple Bitcoin addresses in one field.
BTC_SEQUENCE = re.compile(r"bc1q[ac-hj-np-z02-9]{38}(?=bc1|[13])")


def parse_france(path: Path) -> ParseResult:
    with path.open("rb") as stream:
        if stream.peek(2).startswith(b"\x1f\x8b"):
            with gzip.GzipFile(fileobj=stream) as archive:
                data = archive.read(64 * 1024 * 1024 + 1)
        else:
            data = stream.read(64 * 1024 * 1024 + 1)
    if len(data) > 64 * 1024 * 1024:
        raise ValueError("French register exceeds the expected size.")
    rows = json.loads(data)
    if not isinstance(rows, list) or not rows:
        raise ValueError("Unexpected French asset freeze register.")
    records = {}
    for row in rows:
        if not isinstance(row, dict) or not row.get("idregistre"):
            raise ValueError("Missing French register ID.")
        details = row.get("registredetail")
        if isinstance(details, str):
            details = json.loads(details)
        if not isinstance(details, list) or not details:
            raise ValueError("Missing French register details.")
        for field in details:
            if not isinstance(field, dict) or not field.get("TypeChamp"):
                raise ValueError("Unexpected French register field.")
            if field.get("TypeChamp") != "IDENTIFICATION":
                continue
            items = field.get("Valeur")
            if not isinstance(items, list) or not items:
                raise ValueError("Missing French register identification.")
            for item in items:
                if not isinstance(item, dict) or not item:
                    raise ValueError("Unexpected French register identification.")
                text = item.get("Identification") or ""
                comment = item.get("Commentaire") or ""
                if not all(isinstance(value, str) for value in (text, comment)):
                    raise ValueError("Invalid French register wallet fields.")
                if "portefeuille" not in (text + comment).lower():
                    continue
                text = BTC_SEQUENCE.sub(r"\g<0> ", text)
                for record in listed_addresses(text, "FR", f"fr:{row['idregistre']}"):
                    records[record.chain, record.address] = record
    result = list(records.values())
    return result, stats_for_records(result)
