from collections.abc import Collection
from dataclasses import dataclass, field

from ..blockchain.utxo import UTXO_NETWORKS, UtxoNetwork

SANCTION_TAGS = frozenset({
    "ofac_sdn",
    "uk_asset_freeze",
    "eu_transaction_ban",
    "un_sanctioned",
    "ch_transaction_ban",
    "ca_asset_freeze",
})


@dataclass(frozen=True)
class WalletLabel:
    entity: str
    category: str
    role: str
    category_risk_score: int | None = None
    tags: dict[str, int | None] = field(default_factory=dict, hash=False)

    @property
    def tag_risk_score(self) -> int:
        return max((score for score in self.tags.values() if score), default=0)

    @property
    def risk_score(self) -> int:
        return max(self.category_risk_score or 0, self.tag_risk_score)


@dataclass(frozen=True)
class CategoryMatch:
    entity: str
    category: str
    risk_score: int
    incoming: bool
    outgoing: bool


@dataclass(frozen=True)
class TagMatch:
    entity: str
    tags: dict[str, int]
    risk_score: int
    incoming: bool
    outgoing: bool


@dataclass(frozen=True)
class Transfer:
    peer: str
    incoming: bool
    amount: int
    symbol: str
    decimals: int | None
    contract: str = ""
    txid: str | None = None


@dataclass(frozen=True)
class UtxoTransaction:
    txid: str
    inputs: dict[str | None, int]
    outputs: dict[str | None, int]

    @property
    def participants(self) -> set[str]:
        return {peer for side in (self.inputs, self.outputs) for peer in side if peer is not None}

    def net_amount(self, address: str) -> int:
        return self.outputs.get(address, 0) - self.inputs.get(address, 0)


@dataclass
class AssetFlow:
    symbol: str
    decimals: int | None
    contract: str
    incoming: dict[str, int] = field(default_factory=dict)
    outgoing: dict[str, int] = field(default_factory=dict)
    possible_senders: dict[str, int] = field(default_factory=dict)
    possible_recipients: dict[str, int] = field(default_factory=dict)
    unassigned_incoming: int = 0
    unassigned_outgoing: int = 0
    linked_senders: dict[str, str] = field(default_factory=dict)
    linked_recipients: dict[str, str] = field(default_factory=dict)

    @property
    def utxo_network(self) -> UtxoNetwork | None:
        return None if self.contract else UTXO_NETWORKS.get(self.symbol.lower())

    def has_match(self, matches: Collection[str]) -> bool:
        return any(not peers.keys().isdisjoint(matches) for peers in (
            self.incoming, self.outgoing, self.linked_senders, self.linked_recipients,
        ))


@dataclass
class WalletReport:
    address: str
    direct_sources: set[str] = field(default_factory=set)
    history_checked: bool = False
    matches: dict[str, set[str]] = field(default_factory=dict)
    assets: dict[str, AssetFlow] = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)
    save_error: str = ""
    exchanges: dict[str, str] = field(default_factory=dict)
    labels_error: str = ""
    wallet_label: WalletLabel | None = None
    history_provider: str = ""
    history_note: str = ""
    shared_transactions: list[UtxoTransaction] = field(default_factory=list)
    participant_labels: dict[str, WalletLabel] = field(default_factory=dict)
    participant_sanctions: dict[str, list[str]] = field(default_factory=dict)
    category_matches: dict[str, CategoryMatch] = field(default_factory=dict)
    tag_matches: dict[str, TagMatch] = field(default_factory=dict)
    transaction_count: int | None = None
    nbctf_orders: list[str] = field(default_factory=list)
    sanctions_note: str = ""

    def check_sanctions(self, chain: str, sanctions: dict[str, set[str]]) -> None:
        self.direct_sources = sanctions.get(self.address, set())
        if not sanctions:
            self.sanctions_note = f"The loaded sanctions lists contain no {chain.upper()} addresses."

    @property
    def is_sanctioned(self) -> bool:
        return self.wallet_label is not None and not SANCTION_TAGS.isdisjoint(self.wallet_label.tags)

    @property
    def category_risk_score(self) -> int | None:
        return self.wallet_label.category_risk_score if self.wallet_label else None

    @property
    def direct_risk_score(self) -> int | None:
        if self.direct_sources:
            return 100
        if self.wallet_label:
            return self.wallet_label.risk_score
        return None if self.labels_error else 0

    @property
    def counterparty_labels(self) -> dict[str, CategoryMatch | TagMatch]:
        """Return the strongest label signal for each direct counterparty."""
        matches: dict[str, CategoryMatch | TagMatch] = dict(self.category_matches)
        for peer, tag in self.tag_matches.items():
            if peer not in matches or tag.risk_score > matches[peer].risk_score:
                matches[peer] = tag
        return matches

    @property
    def first_hop_risk_score(self) -> int | None:
        if self.matches:
            return 100
        if self.category_matches or self.tag_matches:
            return max(match.risk_score for match in self.counterparty_labels.values())
        if not self.history_checked or self.limitations or self.labels_error:
            return None
        return 0

    @property
    def status(self) -> str:
        if self.direct_sources:
            return "direct"
        first_hop = self.first_hop_risk_score
        if first_hop and first_hop >= (self.direct_risk_score or 0):
            return "first_hop"
        if self.wallet_label and self.wallet_label.tag_risk_score > (self.category_risk_score or 0):
            return "tag"
        if self.category_risk_score:
            return "category"
        if self.limitations or self.labels_error:
            return "incomplete"
        return "no_match"

    @property
    def score(self) -> int | None:
        score = max(self.direct_risk_score or 0, self.first_hop_risk_score or 0)
        if not score and (self.limitations or self.labels_error):
            return None
        return score

    def check_counterparty_labels(self, labels: dict[str, WalletLabel]) -> None:
        scored = {
            peer: label for peer, label in labels.items()
            if peer != self.address and label.risk_score
        }
        if not scored:
            return
        senders, recipients, possible = set(), set(), set()
        for asset in self.assets.values():
            senders.update(asset.incoming, asset.linked_senders)
            recipients.update(asset.outgoing, asset.linked_recipients)
            possible.update(asset.possible_senders, asset.possible_recipients)
        for peer, label in scored.items():
            incoming, outgoing = peer in senders, peer in recipients
            if not (incoming or outgoing):
                continue
            if label.category_risk_score:
                self.category_matches[peer] = CategoryMatch(
                    label.entity, label.category, label.category_risk_score, incoming, outgoing,
                )
            tags = {name: score for name, score in label.tags.items() if score}
            if tags:
                self.tag_matches[peer] = TagMatch(label.entity, tags, max(tags.values()), incoming, outgoing)
        review = possible.intersection(scored).difference(senders, recipients)
        if review:
            names = ", ".join(sorted({scored[peer].entity for peer in review}))
            self.limitations.append(
                f"Possible links to flagged addresses ({len(review)}): {names}. "
                "Review multi-input transactions. These links alone do not raise the score."
            )

    def add_transfer(self, transfer: Transfer, sanctions: dict[str, set[str]]) -> None:
        peer = transfer.peer
        if peer in sanctions:
            self.matches[peer] = sanctions[peer]

        if transfer.contract not in self.assets:
            self.assets[transfer.contract] = AssetFlow(
                transfer.symbol, transfer.decimals, transfer.contract
            )
        asset = self.assets[transfer.contract]
        if asset.decimals != transfer.decimals:
            asset.decimals = None
        amounts = asset.incoming if transfer.incoming else asset.outgoing
        amounts[peer] = amounts.get(peer, 0) + transfer.amount
