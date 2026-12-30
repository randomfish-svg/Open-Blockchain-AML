from collections.abc import Callable

from ..core.first_hop import WalletReport
from ..core.wallet import normalize_wallet
from ..sanctions.storage import load_nbctf_orders, load_sanctions
from .first_hop import (
    FIRST_HOP_CHAINS,
    IndexerUnavailableError,
    add_first_hop_labels,
    load_first_hop,
)
from .history import save_check
from .labels import LabelsUnavailableError, find_labels


def analyze_wallet(
    address: str, network: str, on_match: Callable[[], None] | None = None,
    *, sanctions_limitations: tuple[str, ...] = (),
) -> WalletReport:
    address, chain = normalize_wallet(address, network)
    network = network.strip()
    try:
        report = _screen_wallet(address, chain, on_match)
        report.limitations.extend(sanctions_limitations)
    except Exception as error:
        try:
            save_check(address, network, None)
        except RuntimeError as save_error:
            error.add_note(f"Check not saved. {save_error}")
        raise

    try:
        save_check(address, network, report)
    except RuntimeError as error:
        report.save_error = f"Check not saved. {error}"
    return report


def _screen_wallet(address: str, chain: str, on_match: Callable[[], None] | None) -> WalletReport:
    sanctions = load_sanctions(chain)
    report = WalletReport(address, direct_sources=sanctions.get(address, set()))
    report.nbctf_orders = load_nbctf_orders(chain, address)
    try:
        report.wallet_label = find_labels(chain, {address}).get(address)
    except LabelsUnavailableError as error:
        report.labels_error = str(error)

    if report.wallet_label and report.wallet_label.category == "exchange":
        report.exchanges[address] = report.wallet_label.entity
    if report.direct_sources or chain not in FIRST_HOP_CHAINS:
        return report

    try:
        load_first_hop(report, chain, sanctions, on_match)
    except IndexerUnavailableError:
        if report.wallet_label is None:
            raise
        report.limitations.append("Transfers unavailable. Check your indexer settings and retry.")
        return report
    add_first_hop_labels(report, chain, include_wallet=False)
    if on_match and not report.matches and report.first_hop_risk_score == 100:
        on_match()
    return report


def check_wallet(address: str, network: str) -> int:
    report = analyze_wallet(address, network)
    if report.score is None:
        if report.labels_error:
            raise RuntimeError("Incomplete check. " + report.labels_error)
        raise RuntimeError("Incomplete history. " + " ".join(report.limitations))
    return report.score
