from dataclasses import replace

from ..blockchain.evm import EVM_NETWORKS
from ..blockchain.ton.address import ton_address, ton_aliases
from ..blockchain.utxo import UTXO_NETWORKS
from ..core.first_hop import WalletLabel
from ..database.labels import LabelsUnavailableError, load_labels

LABEL_CHAINS = {
    **{chain: network.label_chain for chain, network in EVM_NETWORKS.items()},
    **{chain: chain for chain in UTXO_NETWORKS},
    "tron": "trx",
    "ton": "ton",
}


def find_labels(chain: str, addresses: set[str]) -> dict[str, WalletLabel]:
    network = LABEL_CHAINS.get(chain)
    if network is None:
        raise LabelsUnavailableError("Wallet labels unavailable for this network.")

    exact: dict[str, set[WalletLabel]] = {}
    shared: dict[str, set[WalletLabel]] = {}
    if chain == "ton":
        addresses = {alias for address in addresses for alias in ton_aliases(address)}
    rows = load_labels(network, addresses, include_shared_evm=chain in EVM_NETWORKS)
    for row in rows:
        address, source_chain = row[:2]
        matches = exact if source_chain == network else shared
        if chain == "ton":
            address = ton_address(address)
        matches.setdefault(address, set()).add(WalletLabel(*row[2:]))

    resolved = {}
    for address, labels in (shared | exact).items():
        if len(labels) == 1:
            resolved[address] = next(iter(labels))
            continue
        identities = {replace(label, role="unknown") for label in labels}
        if len(identities) == 1:
            resolved[address] = identities.pop()
    return resolved


def find_exchanges(chain: str, addresses: set[str]) -> dict[str, str]:
    return {
        address: label.entity
        for address, label in find_labels(chain, addresses).items()
        if label.category == "exchange"
    }
