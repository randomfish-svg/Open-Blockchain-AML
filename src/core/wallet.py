from collections.abc import Callable

from ..blockchain.addresses import RE_EVM, is_tron_address, normalize_address
from ..blockchain.evm import EVM_NETWORKS
from ..blockchain.utxo import UTXO_NETWORKS

WALLET_NETWORKS = {
    **{network.name: chain for chain, network in EVM_NETWORKS.items()},
    "TRON": "tron",
    "TON": "ton",
    **{network.name: chain for chain, network in UTXO_NETWORKS.items()},
}
NETWORK_BY_NAME = {name.lower(): chain for name, chain in WALLET_NETWORKS.items()}


class InvalidWalletError(ValueError):
    """The selected network or wallet address is invalid."""


def matching_networks(address: str) -> tuple[str, ...]:
    if not address.strip():
        return ()
    matches = []
    for network in WALLET_NETWORKS:
        try:
            normalize_wallet(address, network)
        except InvalidWalletError:
            continue
        matches.append(network)
    return tuple(matches)


def normalize_wallet(address: str, network: str) -> tuple[str, str]:
    chain = NETWORK_BY_NAME.get(network.strip().lower())
    if chain is None:
        raise InvalidWalletError("Select a supported network.")
    try:
        if chain in UTXO_NETWORKS:
            return UTXO_NETWORKS[chain].normalize_address(address.strip()), chain
        address = normalize_address(address, chain)
    except ValueError as error:
        raise InvalidWalletError(str(error)) from error

    if (
        (chain in EVM_NETWORKS and not RE_EVM.fullmatch(address))
        or (chain == "tron" and not is_tron_address(address))
    ):
        raise InvalidWalletError(f"Enter a valid {network} wallet address.")

    return address, chain


def check_wallet(address: str, network: str, is_sanctioned: Callable[[str, str], bool]) -> int:
    """Check only the supplied address against a local sanctions lookup."""
    address, chain = normalize_wallet(address, network)
    return 100 if is_sanctioned(address, chain) else 0
