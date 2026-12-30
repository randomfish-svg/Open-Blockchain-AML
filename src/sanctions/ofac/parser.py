import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

from ...blockchain.addresses import (
    RE_BTC_BASE58,
    RE_BTC_BECH32,
    RE_EVM,
    RE_TRON,
    normalize_address,
)
from ...blockchain.ton.address import is_ton_address
from ..common import ParseResult, SanctionAddress, stats_for_records, strip_ns

OFAC_SDN_ADVANCED_URL = "https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/SDN_ADVANCED.XML"
MARKER_PREFIXES = ("Digital Currency Address", "Virtual Currency Address")
SYMBOL_RE = re.compile(r"(?:Digital|Virtual)\s+Currency\s+Address\s*-\s*([A-Z0-9]+)\b")

XRP_CLASSIC_RE = re.compile(r"^r[1-9A-HJ-NP-Za-km-z]{24,34}$")
XRP_XADDR_RE = re.compile(r"^X[1-9A-HJ-NP-Za-km-z]{40,}$")


def extract_symbol(feature_type_name: str) -> str | None:
    match = SYMBOL_RE.search(feature_type_name or "")
    return match.group(1) if match else None


def infer_chain(address: str, symbol: str | None, evm_mode: str) -> str:
    if RE_EVM.fullmatch(address):
        return "evm" if evm_mode == "evm" else "eth"
    if RE_TRON.fullmatch(address):
        return "tron"
    if is_ton_address(address):
        return "ton"
    if XRP_CLASSIC_RE.fullmatch(address) or XRP_XADDR_RE.fullmatch(address):
        return "xrp"
    if RE_BTC_BASE58.fullmatch(address) or RE_BTC_BECH32.fullmatch(address):
        return "btc"

    symbol = (symbol or "").upper().strip()
    if symbol in ("XBT", "BTC"):
        return "btc"
    if symbol == "TRX":
        return "tron"
    if symbol in {"XRP", "XMR", "LTC", "ZEC", "DASH", "BCH", "BSV", "BTG"}:
        return symbol.lower()
    return "unknown"


def parse_ofac_crypto_addresses(
    xml_path: str | Path,
    evm_mode: str = "evm",
    dedup: bool = True,
    keep_unknown: bool = True,
) -> ParseResult:
    feature_type_by_id: dict[str, str] = {}
    pending_features: dict[str, list[tuple[str | None, str | None, list[str]]]] = defaultdict(list)
    seen: set[tuple[str, str]] = set()
    records: list[SanctionAddress] = []
    stats = {
        "crypto_features": 0,
        "raw_crypto_addresses": 0,
        "dedup_dropped": 0,
        "unknown_seen": 0,
        "unknown_dropped": 0,
    }

    def process_feature(
        feature_id: str | None,
        feature_type_id: str | None,
        raw_addresses: list[str],
        feature_type_name: str,
    ) -> None:
        if not feature_type_name.startswith(MARKER_PREFIXES):
            return

        stats["crypto_features"] += 1
        stats["raw_crypto_addresses"] += len(raw_addresses)
        symbol = extract_symbol(feature_type_name)

        for raw_address in raw_addresses:
            address = raw_address.strip()
            if not address:
                continue

            chain = infer_chain(address, symbol, evm_mode)
            address = normalize_address(address, chain)
            if chain == "unknown":
                stats["unknown_seen"] += 1
                if not keep_unknown:
                    stats["unknown_dropped"] += 1
                    continue

            key = (chain, address)
            if dedup and key in seen:
                stats["dedup_dropped"] += 1
                continue
            seen.add(key)

            records.append(
                SanctionAddress(
                    chain=chain,
                    address=address,
                    source="OFAC",
                    category="SANCTION",
                    severity=100,
                    confidence=100,
                    source_ref=f"ofac:feature:{feature_id}:type:{feature_type_id}",
                    evidence={"ofac_symbol": symbol, "feature_type_name": feature_type_name},
                )
            )

    context = ET.iterparse(xml_path, events=("start", "end"))
    in_feature_type = False
    feature_type_id: str | None = None
    in_feature = False
    feature_id: str | None = None
    current_feature_type_id: str | None = None
    raw_addresses: list[str] = []

    for event, elem in context:
        tag = strip_ns(elem.tag)

        if event == "start" and tag == "FeatureType":
            in_feature_type = True
            feature_type_id = elem.attrib.get("ID")
            continue

        if event == "end" and tag == "FeatureType" and in_feature_type:
            name = ("".join(elem.itertext()) or "").strip()
            if feature_type_id and name:
                feature_type_by_id[feature_type_id] = name
                for pending in pending_features.pop(feature_type_id, []):
                    process_feature(*pending, name)
            in_feature_type = False
            feature_type_id = None
            elem.clear()
            continue

        if event == "start" and tag == "Feature":
            in_feature = True
            feature_id = elem.attrib.get("ID")
            current_feature_type_id = elem.attrib.get("FeatureTypeID")
            raw_addresses = []
            continue

        if event == "end" and in_feature and tag == "VersionDetail":
            if elem.attrib.get("DetailTypeID") == "1432":
                value = (elem.text or "").strip()
                if value:
                    raw_addresses.append(value)
            elem.clear()
            continue

        if event == "end" and tag == "Feature" and in_feature:
            feature_type_name = feature_type_by_id.get(current_feature_type_id or "", "")
            if feature_type_name:
                process_feature(feature_id, current_feature_type_id, raw_addresses, feature_type_name)
            else:
                pending_features[current_feature_type_id or ""].append(
                    (feature_id, current_feature_type_id, raw_addresses)
                )

            in_feature = False
            feature_id = None
            current_feature_type_id = None
            raw_addresses = []
            elem.clear()
            continue

        if event == "end" and not in_feature and not in_feature_type:
            elem.clear()

    symbol_counts = dict(
        Counter(record.evidence["ofac_symbol"] or "unknown" for record in records)
    )
    return records, stats_for_records(records, {**stats, "symbol_counts": symbol_counts})
