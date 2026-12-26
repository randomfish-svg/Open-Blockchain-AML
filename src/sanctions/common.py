import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from typing import Optional

from ..blockchain.addresses import RE_BTC_BASE58, RE_BTC_BECH32, RE_EVM, RE_TRON


BTC_B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
XRP_B58_ALPHABET = "rpshnaf39wBUDNEGHJKLM4PQRST7VWXYZ2bcdeCg65jkm8oFqi1tuvAxyz"
BTC_B58_MAP = {ch: i for i, ch in enumerate(BTC_B58_ALPHABET)}
XRP_B58_MAP = {ch: i for i, ch in enumerate(XRP_B58_ALPHABET)}

RE_XRP_CLASSIC = re.compile(r"(?<![A-Za-z0-9])r[" + re.escape(XRP_B58_ALPHABET[1:]) + r"]{24,34}(?![A-Za-z0-9])")
RE_XRP_XADDR = re.compile(r"(?<![A-Za-z0-9])X[" + re.escape(XRP_B58_ALPHABET[1:]) + r"]{40,}(?![A-Za-z0-9])")
RE_LTC_BECH32 = re.compile(r"(?<![A-Za-z0-9])ltc1[0-9a-z]{20,}(?![A-Za-z0-9])", re.IGNORECASE)
RE_LTC_BASE58 = re.compile(r"(?<![A-Za-z0-9])[LM][1-9A-HJ-NP-Za-km-z]{25,34}(?![A-Za-z0-9])")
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
    evidence: dict


def strip_ns(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def norm_ws(value: str) -> str:
    return " ".join((value or "").split()).strip()


def has_digit(value: str) -> bool:
    return any(ch.isdigit() for ch in value or "")


def b58decode(value: str, alphabet: str) -> Optional[bytes]:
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


def find_addresses_in_text(text: str, strict: bool) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if not text:
        return out

    for match in RE_EVM.finditer(text):
        out.append(("evm", match.group(0)))

    for match in RE_TRON.finditer(text):
        address = match.group(0)
        if has_digit(address) and (not strict or b58check_valid(address, BTC_B58_ALPHABET)):
            out.append(("tron", address))

    for match in RE_XRP_XADDR.finditer(text):
        address = match.group(0)
        if has_digit(address):
            out.append(("xrp", address))

    for match in RE_XRP_CLASSIC.finditer(text):
        address = match.group(0)
        if has_digit(address) and (not strict or b58check_valid(address, XRP_B58_ALPHABET)):
            out.append(("xrp", address))

    for match in RE_BTC_BECH32.finditer(text):
        out.append(("btc", match.group(0)))
    for match in RE_BTC_BASE58.finditer(text):
        address = match.group(0)
        if has_digit(address) and (not strict or b58check_valid(address, BTC_B58_ALPHABET)):
            out.append(("btc", address))

    for match in RE_LTC_BECH32.finditer(text):
        out.append(("ltc", match.group(0)))
    for match in RE_LTC_BASE58.finditer(text):
        address = match.group(0)
        if has_digit(address) and (not strict or b58check_valid(address, BTC_B58_ALPHABET)):
            out.append(("ltc", address))

    for match in RE_ZEC_ZS.finditer(text):
        out.append(("zec", match.group(0)))
    for match in RE_ZEC_TADDR.finditer(text):
        address = match.group(0)
        if has_digit(address) and (not strict or b58check_valid(address, BTC_B58_ALPHABET)):
            out.append(("zec", address))

    for match in RE_XMR.finditer(text):
        out.append(("xmr", match.group(0)))

    for match in RE_BCH_CASH.finditer(text):
        out.append(("bch", match.group(0)))

    for match in RE_DASH.finditer(text):
        address = match.group(0)
        if has_digit(address) and (not strict or b58check_valid(address, BTC_B58_ALPHABET)):
            out.append(("dash", address))

    for match in RE_DOGE.finditer(text):
        address = match.group(0)
        if has_digit(address) and (not strict or b58check_valid(address, BTC_B58_ALPHABET)):
            out.append(("doge", address))

    return out


def stats_for_records(records: list[SanctionAddress], extra: Optional[dict] = None) -> dict:
    stats = dict(extra or {})
    stats["written"] = len(records)
    stats["chain_counts"] = dict(Counter(record.chain for record in records))
    return stats
