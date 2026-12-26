from collections.abc import Callable

from ..blockchain.bitcoin.history import load_history as load_bitcoin_history
from ..blockchain.evm import EVM_NETWORKS
from ..blockchain.evm.history import load_history
from ..core.bitcoin import BitcoinAnalysis
from ..core.first_hop import WalletReport
from ..core.wallet import normalize_wallet
from ..sanctions.storage import load_sanctions
from .indexers import get_indexer
from .labels import find_exchanges, find_labels


FIRST_HOP_CHAINS = {
    **{chain: network.name for chain, network in EVM_NETWORKS.items()},
    "btc": "Bitcoin",
}
FIRST_HOP_NETWORKS = tuple(FIRST_HOP_CHAINS.values())


class IndexerUnavailable(RuntimeError):
    pass


def explore_wallet(address: str, network: str) -> WalletReport:
    address, chain = normalize_wallet(address, network)
    if chain not in FIRST_HOP_CHAINS:
        raise ValueError("Select a network with first-hop data.")
    report = WalletReport(address)
    try:
        sanctions = load_sanctions(chain)
    except RuntimeError as error:
        sanctions = {}
        report.limitations.append(f"Sanctions data unavailable. {error}")

    report.direct_sources = sanctions.get(address, set())
    try:
        load_first_hop(report, chain, sanctions)
    except IndexerUnavailable as error:
        report.limitations.append(f"Transfers unavailable. {error}")
    add_graph_exchanges(report, chain, include_wallet=True)
    return report


def add_graph_exchanges(report: WalletReport, chain: str, *, include_wallet: bool) -> None:
    wallets = {report.address} if include_wallet else set()
    for asset in report.assets.values():
        wallets.update(asset.incoming)
        wallets.update(asset.outgoing)
        wallets.update(asset.possible_senders)
        wallets.update(asset.possible_recipients)
    for tx in report.shared_transactions:
        wallets.update(tx.inputs)
        wallets.update(tx.outputs)
    wallets.discard(None)
    if not wallets or report.labels_error:
        return
    try:
        if report.shared_transactions:
            report.participant_labels = find_labels(chain, wallets)
            report.exchanges.update({
                address: label.entity for address, label in report.participant_labels.items()
                if label.category == "exchange"
            })
        else:
            report.exchanges.update(find_exchanges(chain, wallets))
    except RuntimeError as error:
        report.labels_error = str(error)


def load_first_hop(
    report: WalletReport, chain: str, sanctions: dict[str, set[str]],
    on_match: Callable[[], None] | None = None,
) -> None:
    if chain == "btc":
        report.history_checked = True
        analysis = BitcoinAnalysis()
        providers = []
        for provider, transactions, warning in load_bitcoin_history(report.address):
            if provider not in providers:
                providers.append(provider)
                report.history_provider = " + ".join(providers)
            if warning:
                report.limitations.append(warning)
            for transaction in transactions:
                analysis.add_transaction(transaction, report, sanctions)
                if report.matches and on_match:
                    on_match()
                    on_match = None
        analysis.summarize(report, sanctions)
        return

    try:
        client = get_indexer(EVM_NETWORKS[chain].chain_id)
    except RuntimeError as error:
        raise IndexerUnavailable(str(error)) from error
    report.history_checked = True
    report.history_provider = client.network.provider
    for transfers, warning in load_history(client, report.address):
        if warning:
            report.limitations.append(warning)
        for transfer in transfers:
            report.add_transfer(transfer, sanctions)
            if report.matches and on_match:
                on_match()
                on_match = None
