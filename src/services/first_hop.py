from collections.abc import Callable

from ..blockchain.evm.history import load_history
from ..blockchain.ton import TON_CENTER
from ..blockchain.ton.history import load_ton_history
from ..blockchain.ton.indexer import TonCenter
from ..blockchain.tron import TRONGRID
from ..blockchain.tron.history import load_tron_history
from ..blockchain.tron.indexer import TronGrid
from ..blockchain.utxo import UTXO_NETWORKS
from ..blockchain.utxo.history import load_history as load_utxo_history
from ..core.first_hop import WalletReport
from ..core.utxo import UtxoAnalysis
from ..core.wallet import normalize_wallet
from ..sanctions import SanctionsUnavailableError
from .indexers import get_indexer
from .labels import LabelsUnavailableError, find_labels
from .sanctions import load_sanctions


class IndexerUnavailableError(RuntimeError):
    pass


def explore_wallet(address: str, network: str) -> WalletReport:
    address, chain = normalize_wallet(address, network)
    report = WalletReport(address)
    try:
        sanctions = load_sanctions(chain)
        report.check_sanctions(chain, sanctions)
    except SanctionsUnavailableError as error:
        sanctions = {}
        report.limitations.append(f"Sanctions data unavailable. {error}")

    try:
        load_first_hop(report, chain, sanctions)
    except IndexerUnavailableError as error:
        report.limitations.append(f"Transfers unavailable. {error}")
    add_first_hop_labels(report, chain, include_wallet=True)
    return report


def add_first_hop_labels(report: WalletReport, chain: str, *, include_wallet: bool) -> None:
    if report.labels_error:
        return
    wallets = {report.address} if include_wallet else set()
    for asset in report.assets.values():
        wallets.update(asset.incoming)
        wallets.update(asset.outgoing)
    for tx in report.shared_transactions:
        wallets.update(tx.participants)
    if not include_wallet:
        wallets.discard(report.address)
    if not wallets:
        return
    try:
        labels = find_labels(chain, wallets)
    except LabelsUnavailableError as error:
        report.labels_error = str(error)
        return
    if include_wallet:
        report.wallet_label = labels.get(report.address)
    report.check_counterparty_labels(labels)
    report.exchanges.update({
        address: label.entity for address, label in labels.items() if label.category == "exchange"
    })
    if report.shared_transactions:
        report.participant_labels = labels
        if report.wallet_label:
            report.participant_labels[report.address] = report.wallet_label


def load_first_hop(
    report: WalletReport, chain: str, sanctions: dict[str, set[str]],
    on_match: Callable[[], None] | None = None,
) -> None:
    if chain in UTXO_NETWORKS:
        report.history_checked = True
        network = UTXO_NETWORKS[chain]
        analysis = UtxoAnalysis(network)
        providers = []
        for provider, transactions, warning in load_utxo_history(report.address, network):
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
            if transactions or not warning:
                report.transaction_count = analysis.confirmed
        analysis.summarize(report, sanctions)
        return

    try:
        client = get_indexer(chain)
    except RuntimeError as error:
        raise IndexerUnavailableError(str(error)) from error
    report.history_checked = True
    if isinstance(client, TonCenter):
        history = load_ton_history(client, report.address)
        report.history_provider = TON_CENTER
        report.history_note = (
            "Finalized TON and USDT transfers only. Transfers from the same trace count as one transaction."
        )
    elif isinstance(client, TronGrid):
        history = load_tron_history(client, report.address)
        report.history_provider = TRONGRID
        report.history_note = (
            "Confirmed direct TRX and USDT transfers only. Internal transfers and other tokens are excluded."
        )
    else:
        history = load_history(client, report.address)
        report.history_provider = client.network.provider
    txids: set[str | None] = set()
    history_loaded = False
    partial_history = False
    for transfers, warning in history:
        if warning:
            partial_history = True
            report.limitations.append(warning)
        if transfers or not warning:
            history_loaded = True
        for transfer in transfers:
            txids.add(transfer.txid)
            report.add_transfer(transfer, sanctions)
            if report.matches and on_match:
                on_match()
                on_match = None
    if isinstance(client, (TonCenter, TronGrid)) and not txids:
        if partial_history:
            return
        report.history_note = "No matching transfers found. " + report.history_note
    if history_loaded and None not in txids:
        report.transaction_count = len(txids)
