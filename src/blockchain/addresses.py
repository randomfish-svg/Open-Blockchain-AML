import re

from .evm import EVM_NETWORKS

RE_EVM = re.compile(r"(?<![A-Za-z0-9])0[xX][a-fA-F0-9]{40}(?![A-Za-z0-9])")
RE_BTC_BECH32 = re.compile(r"(?<![A-Za-z0-9])(bc1|tb1|bcrt1)[0-9a-z]{20,}(?![A-Za-z0-9])", re.IGNORECASE)
RE_BTC_BASE58 = re.compile(r"(?<![A-Za-z0-9])[13][1-9A-HJ-NP-Za-km-z]{25,34}(?![A-Za-z0-9])")
RE_TRON = re.compile(r"(?<![A-Za-z0-9])T[1-9A-HJ-NP-Za-km-z]{33}(?![A-Za-z0-9])")


def bitcoin_address(address: str) -> str:
    if RE_BTC_BASE58.fullmatch(address):
        return address
    if (address.lower().startswith("bc1") and len(address) <= 90 and address.isascii()
            and (address.islower() or address.isupper()) and RE_BTC_BECH32.fullmatch(address)):
        return address.lower()
    raise ValueError("Enter a Bitcoin mainnet address. Use one case for bc1 addresses.")


def normalize_address(address: str, chain: str) -> str:
    clean = (address or "").strip()
    if chain in EVM_NETWORKS or chain in ("eth", "etc"):
        return clean.lower()
    if chain in ("btc", "ltc", "zec") and clean.lower().startswith(("bc1", "tb1", "bcrt1", "ltc1", "zs1")):
        return clean.lower()
    if chain == "bch":
        return clean.lower()
    return clean
