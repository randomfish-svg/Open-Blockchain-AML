import re

from .base58 import BTC_B58_ALPHABET, b58check_valid
from .evm import EVM_NETWORKS
from .ton.address import ton_address

RE_EVM = re.compile(r"(?<![A-Za-z0-9])0[xX][a-fA-F0-9]{40}(?![A-Za-z0-9])")
RE_BTC_BECH32 = re.compile(r"(?<![A-Za-z0-9])(bc1|tb1|bcrt1)[0-9a-z]{20,}(?![A-Za-z0-9])", re.IGNORECASE)
RE_BTC_BASE58 = re.compile(r"(?<![A-Za-z0-9])[13][1-9A-HJ-NP-Za-km-z]{25,34}(?![A-Za-z0-9])")
RE_LTC_BECH32 = re.compile(r"(?<![A-Za-z0-9])ltc1[0-9a-z]{20,}(?![A-Za-z0-9])", re.IGNORECASE)
RE_LTC_BASE58 = re.compile(r"(?<![A-Za-z0-9])[LM][1-9A-HJ-NP-Za-km-z]{25,34}(?![A-Za-z0-9])")
RE_TRON = re.compile(r"(?<![A-Za-z0-9])T[1-9A-HJ-NP-Za-km-z]{33}(?![A-Za-z0-9])")


def is_tron_address(address: str) -> bool:
    return RE_TRON.fullmatch(address) is not None and b58check_valid(address, BTC_B58_ALPHABET, prefix=b"\x41")


def is_segwit_address(address: str, pattern: re.Pattern[str]) -> bool:
    return (
        len(address) <= 90 and address.isascii() and (address.islower() or address.isupper())
        and pattern.fullmatch(address) is not None
    )


def bitcoin_address(address: str) -> str:
    if RE_BTC_BASE58.fullmatch(address):
        return address
    if address.lower().startswith("bc1") and is_segwit_address(address, RE_BTC_BECH32):
        return address.lower()
    raise ValueError("Enter a Bitcoin mainnet address. Use one case for bc1 addresses.")


def litecoin_address(address: str) -> str:
    if RE_LTC_BASE58.fullmatch(address):
        return address
    if is_segwit_address(address, RE_LTC_BECH32):
        return address.lower()
    if address.lower().startswith("ltcmweb1"):
        raise ValueError("Private MWEB history is unavailable. Enter a transparent Litecoin address.")
    raise ValueError("Enter a Litecoin mainnet address starting with L, M or ltc1. Use one case for ltc1.")


def normalize_address(address: str, chain: str) -> str:
    clean = (address or "").strip()
    if chain == "ton":
        return ton_address(clean)
    if chain in EVM_NETWORKS or chain in ("eth", "etc"):
        return clean.lower()
    if chain in ("btc", "ltc", "zec") and clean.lower().startswith(("bc1", "tb1", "bcrt1", "ltc1", "zs1")):
        return clean.lower()
    if chain == "bch":
        return clean.lower()
    return clean
