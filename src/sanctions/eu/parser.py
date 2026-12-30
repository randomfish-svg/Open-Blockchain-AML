import re
import xml.etree.ElementTree as ET
from pathlib import Path

from ...blockchain.addresses import normalize_address
from ..common import (
    BTC_B58_ALPHABET,
    ParseResult,
    SanctionAddress,
    b58check_valid,
    find_addresses_in_text,
    norm_ws,
    stats_for_records,
    strip_ns,
)

EU_SANCTIONS_URL = "https://webgate.ec.europa.eu/fsd/fsf/public/files/xmlFullSanctionsList_1_1/content?token=dG9rZW4tMjAxNw"
ENTITY_TAGS = {"sanctionEntity", "SanctionEntity", "entity", "Entity"}
EU_REF_TAGS = {"euReferenceNumber", "EUReferenceNumber", "eu_reference_number", "euReferencenumber", "euReference", "EUReference"}
LOGICAL_ID_TAGS = {"logicalId", "LogicalId", "logicalID", "logical_id", "entityId", "EntityId", "sanctionEntityId"}
SUBJECT_TYPE_TAGS = {"subjectType", "SubjectType", "entityType", "EntityType", "type", "Type"}
NAME_TAGS = {"name", "Name", "wholeName", "WholeName", "fullName", "FullName", "alias", "Alias", "nameAlias", "NameAlias"}
WRAPPED_TRON = re.compile(r"\b(T[1-9A-HJ-NP-Za-km-z]{1,32})[ \t]*\r?\n[ \t]*([1-9A-HJ-NP-Za-km-z]{1,32})\b")


def restore_tron_address(match: re.Match[str]) -> str:
    address = match[1] + match[2]
    if len(address) == 34 and b58check_valid(address, BTC_B58_ALPHABET):
        return address
    return match[0]


def parse_eu_crypto_addresses(
    xml_path: str | Path, dedup: bool = True, strict: bool = False,
) -> ParseResult:
    seen: set[tuple[str, str]] = set()
    records: list[SanctionAddress] = []
    stats = {
        "entities_seen": 0,
        "entities_with_text": 0,
        "entities_with_addresses": 0,
        "raw_matches": 0,
        "dedup_dropped": 0,
    }

    in_entity = False
    entity_tag: str | None = None
    eu_ref: str | None = None
    logical_id: str | None = None
    subject_type: str | None = None
    names: set[str] = set()
    text_chunks: list[str] = []

    def reset_entity() -> None:
        nonlocal eu_ref, logical_id, subject_type, names, text_chunks
        eu_ref = None
        logical_id = None
        subject_type = None
        names = set()
        text_chunks = []

    context = ET.iterparse(xml_path, events=("start", "end"))
    for event, elem in context:
        tag = strip_ns(elem.tag)

        if event == "start":
            if not in_entity and tag in ENTITY_TAGS:
                in_entity = True
                entity_tag = tag
                reset_entity()

            if in_entity:
                for key, value in (elem.attrib or {}).items():
                    clean = norm_ws(value)
                    if clean:
                        text_chunks.append(f"{key}={clean}")
                    lower_key = key.lower()
                    if eu_ref is None and lower_key in ("eureferencenumber", "eu_reference_number", "eureference"):
                        eu_ref = clean or eu_ref
                    if (
                        logical_id is None and lower_key in ("logicalid", "logical_id", "entityid", "id")
                        and clean and len(clean) <= 64
                    ):
                        logical_id = clean

        elif event == "end":
            if in_entity:
                text = elem.text or ""
                if tag == "remark" and "\n" in text:
                    text = WRAPPED_TRON.sub(restore_tron_address, text)
                text = norm_ws(text)
                if text:
                    if tag in EU_REF_TAGS and eu_ref is None:
                        eu_ref = text
                    elif tag in LOGICAL_ID_TAGS and logical_id is None:
                        logical_id = text
                    elif tag in SUBJECT_TYPE_TAGS and subject_type is None:
                        subject_type = text
                    if tag in NAME_TAGS:
                        names.add(text)
                    text_chunks.append(text)

            if in_entity and tag == entity_tag:
                stats["entities_seen"] += 1
                blob = "\n".join(text_chunks)
                if blob.strip():
                    stats["entities_with_text"] += 1

                matches = find_addresses_in_text(blob, strict=strict, use_network_labels=True)
                stats["raw_matches"] += len(matches)
                if matches:
                    stats["entities_with_addresses"] += 1

                source_ref = f"eu:{eu_ref or 'n/a'}:{logical_id or 'n/a'}"
                for chain, address in matches:
                    normalized = normalize_address(address, chain)
                    key = (chain, normalized)
                    if dedup and key in seen:
                        stats["dedup_dropped"] += 1
                        continue
                    seen.add(key)

                    evidence = {
                        "source": "EU",
                        "eu_reference_number": eu_ref,
                        "logical_id": logical_id,
                        "subject_type": subject_type,
                        "names": sorted(names)[:20],
                    }
                    records.append(
                        SanctionAddress(
                            chain=chain,
                            address=normalized,
                            source="EU",
                            category="SANCTION",
                            severity=100,
                            confidence=80,
                            source_ref=source_ref,
                            evidence=evidence,
                        )
                    )

                in_entity = False
                entity_tag = None
                reset_entity()
            elem.clear()

    return records, stats_for_records(records, stats)
