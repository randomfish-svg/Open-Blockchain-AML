import base64
import binascii
import re

RE_TON = re.compile(
    r"(?<![A-Za-z0-9_:/+-])(?:(?:0|-1):[0-9a-fA-F]{64}|[EU][Qf][A-Za-z0-9_+/\-]{46})(?![A-Za-z0-9_/+-])"
)


def _account(address: str) -> bytes:
    if not isinstance(address, str) or not RE_TON.fullmatch(address):
        raise ValueError("Enter a TON mainnet address in friendly or raw format.")
    if ":" in address:
        workchain, account = address.split(":")
        return int(workchain).to_bytes(1, signed=True) + bytes.fromhex(account)

    data = base64.urlsafe_b64decode(address)
    if data[0] not in (0x11, 0x51) or data[1] not in (0, 255):
        raise ValueError("Enter a TON mainnet address.")
    if binascii.crc_hqx(data[:-2], 0) != int.from_bytes(data[-2:]):
        raise ValueError("Invalid TON address checksum. Check the address and try again.")
    return data[1:-2]


def _friendly(account: bytes, *, bounceable: bool) -> str:
    payload = (b"\x11" if bounceable else b"\x51") + account
    checksum = binascii.crc_hqx(payload, 0).to_bytes(2)
    return base64.urlsafe_b64encode(payload + checksum).decode("ascii")


def ton_address(address: str) -> str:
    return _friendly(_account(address), bounceable=False)


def is_ton_address(address: str) -> bool:
    try:
        _account(address)
    except ValueError:
        return False
    return True


def ton_aliases(address: str) -> set[str]:
    account = _account(address)
    raw = f"{int.from_bytes(account[:1], signed=True)}:{account[1:].hex()}"
    aliases = {raw, raw.upper()}
    for bounceable in (True, False):
        friendly = _friendly(account, bounceable=bounceable)
        aliases.update((friendly, friendly.replace("-", "+").replace("_", "/")))
    return aliases
