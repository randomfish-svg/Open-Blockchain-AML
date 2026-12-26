from ..blockchain.evm import EVM_NETWORKS
from ..core.first_hop import WalletLabel
from ..database.labels import load_labels


LABEL_CHAINS = {
    **{chain: network.label_chain for chain, network in EVM_NETWORKS.items()},
    "btc": "btc",
    "tron": "trx",
}


def find_labels(chain: str, addresses: set[str]) -> dict[str, WalletLabel]:
    network = LABEL_CHAINS.get(chain)
    if network is None:
        raise RuntimeError("Wallet labels unavailable for this network.")

    exact: dict[str, set[WalletLabel]] = {}
    shared: dict[str, set[WalletLabel]] = {}
    rows = load_labels(network, addresses, include_shared_evm=chain in EVM_NETWORKS)
    for address, source_chain, entity, category, role in rows:
        matches = exact if source_chain == network else shared
        matches.setdefault(address, set()).add(WalletLabel(entity, category, role))

    resolved = {}
    for address, labels in (shared | exact).items():
        if len(labels) == 1:
            resolved[address] = next(iter(labels))
            continue
        identities = {(label.entity, label.category) for label in labels}
        if len(identities) == 1:
            entity, category = next(iter(identities))
            resolved[address] = WalletLabel(entity, category, "unknown")
    return resolved


def find_exchanges(chain: str, addresses: set[str]) -> dict[str, str]:
    return {
        address: label.entity
        for address, label in find_labels(chain, addresses).items()
        if label.category == "exchange"
    }
