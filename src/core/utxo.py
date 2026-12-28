from dataclasses import dataclass, field

from ..blockchain.utxo import LITECOIN, UtxoNetwork
from .first_hop import AssetFlow, Transfer, UtxoTransaction, WalletReport


@dataclass
class UtxoAnalysis:
    network: UtxoNetwork
    confirmed: int = 0
    unidentified: int = 0
    rewards: int = 0
    review: dict[str, str] = field(default_factory=dict)

    def add_transaction(
        self, tx: UtxoTransaction, report: WalletReport, sanctions: dict[str, set[str]],
    ) -> None:
        self.confirmed += 1
        address = report.address
        if not tx.inputs:
            self.rewards += 1
            return

        if len(tx.inputs) > 1:
            self.add_shared_transaction(tx, report, sanctions)
            return

        sender = next(iter(tx.inputs))
        if sender is None:
            self.unidentified += 1
        elif sender == address:
            for peer, amount in tx.outputs.items():
                if peer is None:
                    self.unidentified += 1
                elif peer != address:
                    report.add_transfer(Transfer(peer, False, amount, self.network.symbol, 8), sanctions)
        elif address in tx.outputs:
            report.add_transfer(Transfer(sender, True, tx.outputs[address], self.network.symbol, 8), sanctions)

    def add_shared_transaction(
        self, tx: UtxoTransaction, report: WalletReport, sanctions: dict[str, set[str]],
    ) -> None:
        report.shared_transactions.append(tx)
        for participant in tx.participants & sanctions.keys():
            report.participant_sanctions[participant] = sorted(sanctions[participant])
        address = report.address
        net = tx.net_amount(address)
        asset = report.assets.setdefault("", AssetFlow(self.network.symbol, 8, ""))
        asset.unassigned_incoming += max(0, net)
        asset.unassigned_outgoing += max(0, -net)

        total_input = sum(tx.inputs.values())
        sides = []
        if address in tx.inputs:
            sides.append((tx.outputs, tx.inputs[address], asset.possible_recipients, asset.linked_recipients))
        if address in tx.outputs:
            sides.append((tx.inputs, tx.outputs[address], asset.possible_senders, asset.linked_senders))
        for candidates, wallet_amount, counts, linked in sides:
            for peer, amount in candidates.items():
                if peer is None:
                    self.unidentified += 1
                elif peer != address:
                    counts[peer] = counts.get(peer, 0) + 1
                    # The other inputs cannot fund this output alone, even before fees.
                    if wallet_amount + amount > total_input:
                        linked.setdefault(peer, tx.txid)
                        if peer in sanctions:
                            report.matches[peer] = sanctions[peer]
                    elif peer in sanctions:
                        self.review.setdefault(peer, tx.txid)

    def summarize(self, report: WalletReport, sanctions: dict[str, set[str]]) -> None:
        unit = "transaction" if self.confirmed == 1 else "transactions"
        report.history_note = f"Analyzed {self.confirmed} confirmed {self.network.name} {unit}."
        if self.network == LITECOIN:
            report.history_note += " Private MWEB transfers are outside this check."
        if report.assets and (report.assets[""].outgoing or report.assets[""].possible_recipients):
            report.history_note += f" Outgoing {self.network.symbol} may include change sent to a new address."
        elif self.confirmed and not report.assets:
            report.history_note += " No flows could be attributed to another address."
        if self.rewards:
            report.history_note += f" Mining rewards without a sender: {self.rewards}."
        if report.shared_transactions:
            report.history_note += f" {len(report.shared_transactions)} had multiple input addresses."
        if self.unidentified:
            report.limitations.append(f"Unidentified {self.network.name} scripts: {self.unidentified}.")
        for peer, txid in self.review.items():
            if peer in report.matches:
                continue
            sources = ", ".join(sorted(sanctions[peer]))
            report.limitations.append(
                f"Review possible link to {peer} ({sources}) in transaction {txid}. "
                "This possible link alone does not trigger a score of 100."
            )
