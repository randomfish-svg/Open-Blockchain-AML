import hashlib
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..blockchain.addresses import (
    RE_BTC_BASE58,
    RE_BTC_BECH32,
    RE_EVM,
    RE_LTC_BASE58,
    RE_LTC_BECH32,
    RE_TRON,
    is_segwit_address,
    normalize_address,
)

BTC_B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
XRP_B58_ALPHABET = "rpshnaf39wBUDNEGHJKLM4PQRST7VWXYZ2bcdeCg65jkm8oFqi1tuvAxyz"
BTC_B58_MAP = {ch: i for i, ch in enumerate(BTC_B58_ALPHABET)}
XRP_B58_MAP = {ch: i for i, ch in enumerate(XRP_B58_ALPHABET)}

RE_XRP_CLASSIC = re.compile(r"(?<![A-Za-z0-9])r[" + re.escape(XRP_B58_ALPHABET[1:]) + r"]{24,34}(?![A-Za-z0-9])")
RE_XRP_XADDR = re.compile(r"(?<![A-Za-z0-9])X[" + re.escape(XRP_B58_ALPHABET[1:]) + r"]{40,}(?![A-Za-z0-9])")
RE_ZEC_TADDR = re.compile(r"(?<![A-Za-z0-9])t[13][1-9A-HJ-NP-Za-km-z]{33}(?![A-Za-z0-9])")
RE_ZEC_ZS = re.compile(r"(?<![A-Za-z0-9])zs1[0-9a-z]{20,}(?![A-Za-z0-9])", re.IGNORECASE)
RE_XMR = re.compile(r"(?<![A-Za-z0-9])[48][0-9A-Za-z]{94}(?![A-Za-z0-9])")
RE_BCH_CASH = re.compile(r"(?<![A-Za-z0-9])(?:bitcoincash:)?(q|p)[0-9a-z]{41}(?![A-Za-z0-9])", re.IGNORECASE)
RE_DASH = re.compile(r"(?<![A-Za-z0-9])X[1-9A-HJ-NP-Za-km-z]{33}(?![A-Za-z0-9])")
RE_DOGE = re.compile(r"(?<![A-Za-z0-9])D[1-9A-HJ-NP-Za-km-z]{33}(?![A-Za-z0-9])")


@dataclass(frozen=True)
class SanctionAddress:
    chain: str
    address: str
    source: str
    category: str
    severity: int
    confidence: int
    source_ref: str
    evidence: dict[str, Any]


type ParseResult = tuple[list[SanctionAddress], dict[str, object]]


def strip_ns(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def norm_ws(value: str) -> str:
    return " ".join((value or "").split()).strip()


def has_digit(value: str) -> bool:
    return any(ch.isdigit() for ch in value or "")


def b58decode(value: str, alphabet: str) -> bytes | None:
    value = (value or "").strip()
    if not value:
        return None

    amap = BTC_B58_MAP if alphabet == BTC_B58_ALPHABET else XRP_B58_MAP
    num = 0
    for ch in value:
        mapped = amap.get(ch)
        if mapped is None:
            return None
        num = num * 58 + mapped

    decoded = num.to_bytes((num.bit_length() + 7) // 8, "big") if num > 0 else b""
    leading = 0
    for ch in value:
        if ch == alphabet[0]:
            leading += 1
        else:
            break
    return (b"\x00" * leading) + decoded


def b58check_valid(value: str, alphabet: str) -> bool:
    decoded = b58decode(value, alphabet)
    if decoded is None or len(decoded) < 5:
        return False
    payload, checksum = decoded[:-4], decoded[-4:]
    expected = hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]
    return checksum == expected


ADDRESS_PATTERNS = (
    ("evm", RE_EVM, None),
    ("tron", RE_TRON, BTC_B58_ALPHABET),
    ("xrp", RE_XRP_XADDR, None),
    ("xrp", RE_XRP_CLASSIC, XRP_B58_ALPHABET),
    ("btc", RE_BTC_BECH32, None),
    ("btc", RE_BTC_BASE58, BTC_B58_ALPHABET),
    ("ltc", RE_LTC_BECH32, None),
    ("ltc", RE_LTC_BASE58, BTC_B58_ALPHABET),
    ("zec", RE_ZEC_ZS, None),
    ("zec", RE_ZEC_TADDR, BTC_B58_ALPHABET),
    ("xmr", RE_XMR, None),
    ("bch", RE_BCH_CASH, None),
    ("dash", RE_DASH, BTC_B58_ALPHABET),
    ("doge", RE_DOGE, BTC_B58_ALPHABET),
)


def find_addresses_in_text(
    text: str, strict: bool, *, use_network_labels: bool = False,
) -> list[tuple[str, str]]:
    if not text:
        return []

    addresses = []
    for chain, pattern, alphabet in ADDRESS_PATTERNS:
        for match in pattern.finditer(text):
            address = match.group()
            if (alphabet or chain == "xrp") and not has_digit(address):
                continue
            if strict and alphabet and not b58check_valid(address, alphabet):
                continue
            if strict and pattern in (RE_BTC_BECH32, RE_LTC_BECH32) and (
                not is_segwit_address(address, pattern) or not address.lower().startswith(("bc1", "ltc1"))
            ):
                continue
            network = chain
            if use_network_labels and chain == "evm":
                prefix = text[max(0, match.start() - 12):match.start()].rstrip().upper()
                if prefix.endswith("BSC:"):
                    network = "bsc"
                elif prefix.endswith("ETH:"):
                    network = "eth"
            addresses.append((network, address))
    return addresses


def stats_for_records(
    records: list[SanctionAddress], extra: Mapping[str, object] | None = None,
) -> dict[str, object]:
    stats = dict(extra or {})
    stats["written"] = len(records)
    stats["chain_counts"] = dict(Counter(record.chain for record in records))
    return stats


def listed_addresses(text: str, source: str, reference: str) -> list[SanctionAddress]:
    return [
        SanctionAddress(
            chain, normalize_address(address, chain), source, "SANCTION", 100, 100,
            reference, {"source": source},
        )
        for chain, address in find_addresses_in_text(text, strict=True, use_network_labels=True)
    ]
