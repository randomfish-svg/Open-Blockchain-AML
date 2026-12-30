import hashlib

BTC_B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
XRP_B58_ALPHABET = "rpshnaf39wBUDNEGHJKLM4PQRST7VWXYZ2bcdeCg65jkm8oFqi1tuvAxyz"
BTC_B58_MAP = {ch: i for i, ch in enumerate(BTC_B58_ALPHABET)}
XRP_B58_MAP = {ch: i for i, ch in enumerate(XRP_B58_ALPHABET)}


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


def b58check_valid(value: str, alphabet: str, *, prefix: bytes = b"") -> bool:
    decoded = b58decode(value, alphabet)
    if decoded is None or len(decoded) < 5:
        return False
    payload, checksum = decoded[:-4], decoded[-4:]
    return payload.startswith(prefix) and checksum == _checksum(payload)


def b58check_encode(payload: bytes) -> str:
    number = int.from_bytes(payload + _checksum(payload), "big")
    digits = []
    while number:
        number, index = divmod(number, 58)
        digits.append(BTC_B58_ALPHABET[index])
    leading = len(payload) - len(payload.lstrip(b"\x00"))
    return "1" * leading + "".join(reversed(digits))


def _checksum(payload: bytes) -> bytes:
    return hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]
