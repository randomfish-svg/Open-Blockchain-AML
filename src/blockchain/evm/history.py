from collections.abc import Iterator

from ...core.first_hop import Transfer
from .alchemy_history import load_alchemy_history
from .etherscan_history import load_etherscan_history
from .indexers import Alchemy, Etherscan


def load_history(client: Etherscan | Alchemy, address: str) -> Iterator[tuple[list[Transfer], str]]:
    if isinstance(client, Alchemy):
        return load_alchemy_history(client, address)
    if isinstance(client, Etherscan):
        return load_etherscan_history(client, address)
    raise TypeError("Unsupported EVM history provider.")
