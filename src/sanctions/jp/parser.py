import csv
import re
from pathlib import Path
from urllib.parse import urljoin

from ..common import ParseResult, listed_addresses, stats_for_records

MOF_INDEX = "https://www.mof.go.jp/policy/international_policy/gaitame_kawase/gaitame/economic_sanctions/list.html"


def current_csv(index: Path) -> str:
    links = re.findall(
        r"""href=["'](?:\./)?(shisantouketsu[0-9]{8}\.csv)["']""",
        index.read_text(encoding="utf-8-sig"),
    )
    if not links:
        raise ValueError("Japan MOF did not publish a dated asset-freeze CSV.")
    return urljoin(MOF_INDEX, max(links))


def parse_japan(path: Path) -> ParseResult:
    records = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        fields = {"番号", "その他の情報", "外務省告示情報"}
        if not fields.issubset(reader.fieldnames or []):
            raise ValueError("Unexpected Japan MOF CSV headers.")
        for row in reader:
            if None in row or None in row.values() or not row["番号"]:
                raise ValueError("Incomplete Japan MOF CSV row.")
            text = row["その他の情報"] + "\n" + row["外務省告示情報"]
            if "暗号資産" not in text:
                continue
            for record in listed_addresses(text, "JP", "jp:" + row["番号"]):
                records[record.chain, record.address] = record
    result = list(records.values())
    return result, stats_for_records(result)
