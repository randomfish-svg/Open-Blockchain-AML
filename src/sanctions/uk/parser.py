import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Optional

from ...blockchain.addresses import normalize_address
from ..common import (
    SanctionAddress,
    find_addresses_in_text,
    norm_ws,
    stats_for_records,
    strip_ns,
)


UK_SANCTIONS_URL = "https://sanctionslist.fcdo.gov.uk/docs/UK-Sanctions-List.xml"


def parse_uk_crypto_addresses(
    xml_path: str | Path, dedup: bool = True, strict: bool = False,
) -> tuple[list[SanctionAddress], dict]:
    seen: set[tuple[str, str]] = set()
    records: list[SanctionAddress] = []
    stats = {
        "unique_ids_seen": 0,
        "text_nodes_scanned": 0,
        "attr_values_scanned": 0,
        "raw_matches": 0,
        "dedup_dropped": 0,
        "written_with_na_uid": 0,
    }

    stack: list[str] = []
    current_uid: Optional[str] = None
    uid_parent_depth: Optional[int] = None

    def add_match(chain: str, address: str, source_ref: str, context_tag: str) -> None:
        normalized = normalize_address(address, chain)
        key = (chain, normalized)
        if dedup and key in seen:
            stats["dedup_dropped"] += 1
            return
        seen.add(key)

        if source_ref == "uk:n/a":
            stats["written_with_na_uid"] += 1

        records.append(
            SanctionAddress(
                chain=chain,
                address=normalized,
                source="UK",
                category="SANCTION",
                severity=100,
                confidence=80,
                source_ref=source_ref,
                evidence={
                    "source": "UK",
                    "context_tag": context_tag,
                },
            )
        )

    context = ET.iterparse(xml_path, events=("start", "end"))
    for event, elem in context:
        tag = strip_ns(elem.tag)

        if event == "start":
            stack.append(tag)
            for value in (elem.attrib or {}).values():
                clean = norm_ws(value)
                if not clean:
                    continue
                stats["attr_values_scanned"] += 1
                matches = find_addresses_in_text(clean, strict=strict)
                stats["raw_matches"] += len(matches)
                uid = current_uid or "n/a"
                for chain, address in matches:
                    add_match(chain, address, f"uk:{uid}", tag)

        else:
            if tag == "UniqueID":
                uid_text = norm_ws(elem.text or "")
                if uid_text:
                    current_uid = uid_text
                    stats["unique_ids_seen"] += 1
                    uid_parent_depth = len(stack) - 2

            text = norm_ws(elem.text or "")
            if text:
                stats["text_nodes_scanned"] += 1
                matches = find_addresses_in_text(text, strict=strict)
                stats["raw_matches"] += len(matches)
                uid = current_uid or "n/a"
                for chain, address in matches:
                    add_match(chain, address, f"uk:{uid}", tag)

            if uid_parent_depth is not None:
                current_depth = len(stack) - 1
                if current_depth == uid_parent_depth:
                    current_uid = None
                    uid_parent_depth = None

            elem.clear()
            stack.pop()

    return records, stats_for_records(records, stats)
