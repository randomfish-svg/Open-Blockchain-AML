from collections.abc import Callable
from dataclasses import dataclass

from ..addresses import bitcoin_address, litecoin_address


@dataclass(frozen=True)
class UtxoNetwork:
    name: str
    symbol: str
    atomic_unit: str
    normalize_address: Callable[[str], str]
    max_amount: int
    esplora_name: str
    esplora_host: str


BITCOIN = UtxoNetwork(
    name="Bitcoin",
    symbol="BTC",
    atomic_unit="sat",
    normalize_address=bitcoin_address,
    max_amount=21_000_000 * 100_000_000,
    esplora_name="Blockstream Esplora",
    esplora_host="blockstream.info",
)
LITECOIN = UtxoNetwork(
    name="Litecoin",
    symbol="LTC",
    atomic_unit="litoshi",
    normalize_address=litecoin_address,
    max_amount=84_000_000 * 100_000_000,
    esplora_name="Litecoin Space",
    esplora_host="litecoinspace.org",
)
UTXO_NETWORKS = {"btc": BITCOIN, "ltc": LITECOIN}
