from collections.abc import Callable

from ..blockchain.addresses import RE_EVM, is_tron_address, normalize_address
from ..blockchain.evm import EVM_NETWORKS
from ..blockchain.utxo import UTXO_NETWORKS

WALLET_NETWORKS = {
    **{network.name: (chain, RE_EVM.fullmatch) for chain, network in EVM_NETWORKS.items()},
    "TRON": ("tron", is_tron_address),
    **{network.name: (chain, None) for chain, network in UTXO_NETWORKS.items()},
}
NETWORK_BY_NAME = {name.lower(): rules for name, rules in WALLET_NETWORKS.items()}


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
    rules = NETWORK_BY_NAME.get(network.strip().lower())
    if rules is None:
        raise InvalidWalletError("Select a supported network.")
    chain, validate = rules
    if validate is None:
        try:
            return UTXO_NETWORKS[chain].normalize_address(address.strip()), chain
        except ValueError as error:
            raise InvalidWalletError(str(error)) from error

    address = normalize_address(address, chain)
    if not validate(address):
        raise InvalidWalletError(f"Enter a valid {network} wallet address.")

    return address, chain


def check_wallet(address: str, network: str, is_sanctioned: Callable[[str, str], bool]) -> int:
    """Check only the supplied address against a local sanctions lookup."""
    address, chain = normalize_wallet(address, network)
    return 100 if is_sanctioned(address, chain) else 0
