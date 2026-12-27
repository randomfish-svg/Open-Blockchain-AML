from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .bitcoin import BitcoinTransaction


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
class Transfer:
    peer: str
    incoming: bool
    amount: int
    symbol: str
    decimals: int | None
    contract: str = ""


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

    def has_match(self, matches: dict[str, set[str]]) -> bool:
        return any(peer in self.incoming or peer in self.outgoing for peer in matches)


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
    shared_transactions: list["BitcoinTransaction"] = field(default_factory=list)
    participant_labels: dict[str, WalletLabel] = field(default_factory=dict)
    participant_sanctions: dict[str, list[str]] = field(default_factory=dict)

    @property
    def score(self) -> int | None:
        if self.direct_sources or self.matches:
            return 100
        return None if self.limitations else 0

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
