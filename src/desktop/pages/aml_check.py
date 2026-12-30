from PySide6.QtCore import QObject, QSize, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QIcon, QResizeEvent
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from ...core.first_hop import WalletLabel, WalletReport
from ...core.wallet import InvalidWalletError, matching_networks
from ...sanctions import SanctionsUnavailableError
from ...services.aml_check import analyze_wallet
from ...services.first_hop import IndexerUnavailableError
from ...services.history import CheckEntry
from ...services.sanctions_sync import SanctionsSync
from .. import ASSETS
from ..exchanges import exchange_icon, exchange_name
from ..widgets import styled_label
from .fund_flows import FundFlows
from .hop_graph import HopGraph
from .risk_score import RiskScoreCard, describe_risk
from .wallet_form import STYLE, NetworkPicker


class WalletCheck(QObject):
    match_found = Signal()
    finished = Signal(object)

    def __init__(self, address: str, network: str, limitations: tuple[str, ...] = ()):
        super().__init__()
        self.address = address
        self.network = network
        self.limitations = limitations

    def run(self) -> None:
        try:
            report = analyze_wallet(
                self.address, self.network, self.match_found.emit, sanctions_limitations=self.limitations,
            )
        except (InvalidWalletError, IndexerUnavailableError, SanctionsUnavailableError) as error:
            self.finished.emit("\n".join([str(error), *getattr(error, "__notes__", [])]))
        except Exception:
            self.finished.emit("Wallet check failed. Please retry.")
            raise
        else:
            self.finished.emit(report)


class AmlCheckPage(QScrollArea):
    check_finished = Signal()

    def __init__(self, sanctions: SanctionsSync | None = None):
        super().__init__()
        self.sanctions = sanctions
        self.setStyleSheet(STYLE)
        self.setWidgetResizable(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("content")
        self.content_layout = QVBoxLayout(content)
        self.content_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.content_layout.setContentsMargins(32, 28, 32, 32)
        self.content_layout.setSpacing(20)
        self.content_layout.addWidget(styled_label("title", "AML Check"))

        self.form_card = QFrame()
        self.form_card.setObjectName("card")
        self.content_layout.addWidget(self.form_card)
        self.results = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.results.setSpacing(20)
        self.content_layout.addLayout(self.results)
        self.risk_card = RiskScoreCard()
        self.risk_card.hide()
        self.results.addWidget(self.risk_card)
        self.flows = FundFlows()
        self.flows.hide()
        self.results.addWidget(self.flows, 1)
        self.graph = HopGraph(page_size=10)
        self.graph.hide()
        self.flows.asset_changed.connect(self.graph.set_flows)
        self.flows.asset_available.connect(self.graph.setVisible)
        self.flows.details_requested.connect(self.graph.open_transactions)
        self.graph.recheck_requested.connect(self.recheck_transaction)
        self.requested_link = None
        self.content_layout.addWidget(self.graph)
        self.content_layout.addStretch(1)
        panel = QVBoxLayout(self.form_card)
        panel.setContentsMargins(22, 0, 22, 21)
        panel.setSpacing(0)

        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.tabs.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tabs.setIconSize(QSize(18, 18))
        self.inputs = QStackedWidget()
        self.inputs.setFixedHeight(46)
        self.message = styled_label("message")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.message.setWordWrap(True)
        self.message.setContentsMargins(0, 14, 0, 0)
        self.message.hide()

        self.wallet_address = QLineEdit()
        self.transaction_hash = QLineEdit()
        for title, icon_name, field_name, field in (
            ("Wallet Check", "wallet", "Wallet address", self.wallet_address),
            ("Transaction Check", "arrow-left-right", "Transaction hash", self.transaction_hash),
        ):
            icon = QIcon(str(ASSETS / f"{icon_name}.svg"))
            icon.addFile(str(ASSETS / f"{icon_name}-active.svg"), QSize(), QIcon.Mode.Normal, QIcon.State.On)
            self.tabs.addTab(icon, title)
            field.setAccessibleName(field_name)
            field.setPlaceholderText(f"Enter {field_name.lower()}")
            field.addAction(QIcon(str(ASSETS / "search.svg")), QLineEdit.ActionPosition.LeadingPosition)
            field.setClearButtonEnabled(True)
            field.textChanged.connect(self.clear_result)
            field.returnPressed.connect(self.submit)
            self.inputs.addWidget(field)

        self.tabs.currentChanged.connect(self.inputs.setCurrentIndex)
        self.tabs.currentChanged.connect(self.clear_result)
        panel.addWidget(self.tabs)
        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFixedHeight(1)
        panel.addWidget(divider)
        panel.addSpacing(19)

        self.network_picker = NetworkPicker(include_local=True)
        self.network_picker.currentIndexChanged.connect(self.clear_result)
        self.wallet_address.textChanged.connect(self.update_networks)
        self.tabs.currentChanged.connect(self.update_networks)

        self.check = QPushButton(QIcon(str(ASSETS / "scan-line.svg")), "Check")
        self.check.setIconSize(QSize(20, 20))
        self.check.setFixedSize(144, 46)
        self.check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.check.clicked.connect(self.submit)

        actions = QHBoxLayout()
        actions.setSpacing(12)
        actions.addWidget(self.network_picker)
        actions.addWidget(self.check)
        self.form = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.form.setSpacing(12)
        self.form.addWidget(self.inputs, 1)
        self.form.addLayout(actions)
        panel.addLayout(self.form)

        self.identity = QWidget()
        identity = QHBoxLayout(self.identity)
        identity.setContentsMargins(0, 14, 0, 0)
        identity.setSpacing(9)
        self.entity_icon = QLabel()
        self.entity_name = QLabel()
        self.entity_name.setTextFormat(Qt.TextFormat.PlainText)
        self.entity_name.setStyleSheet("color: #242a40; font-size: 15px; font-weight: 600;")
        self.wallet_role = QLabel()
        self.wallet_role.setTextFormat(Qt.TextFormat.PlainText)
        self.wallet_role.setStyleSheet("""
            color: #5535d7; background: #f0edff; border-radius: 10px;
            font-size: 12px; font-weight: 600; padding: 4px 10px;
        """)
        identity.addWidget(self.entity_icon)
        identity.addWidget(self.entity_name)
        identity.addWidget(self.wallet_role)
        identity.addStretch()
        self.identity.setToolTip("Direct wallet match in the local labels database")
        self.identity.hide()
        panel.addWidget(self.identity)
        panel.addWidget(self.message)
        self.setWidget(content)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        direction = QBoxLayout.Direction.TopToBottom if event.size().width() < 700 else QBoxLayout.Direction.LeftToRight
        self.form.setDirection(direction)
        self.results.setDirection(
            QBoxLayout.Direction.TopToBottom if event.size().width() < 875 else QBoxLayout.Direction.LeftToRight
        )

    def update_networks(self) -> None:
        address = self.wallet_address.text() if self.tabs.currentIndex() == 0 else ""
        self.network_picker.set_available_networks(matching_networks(address))

    def clear_result(self) -> None:
        self.identity.hide()
        self.graph.canvas.exchanges = {}
        self.message.hide()
        self.risk_card.hide()
        self.risk_card.setToolTip("")
        self.flows.hide()
        self.graph.hide()

    def recheck_transaction(self, side: int, peer: str) -> None:
        self.requested_link = side, peer
        self.submit()

    def submit(self) -> None:
        if not self.form_card.isEnabled():
            return
        self.clear_result()
        field = self.wallet_address if self.tabs.currentIndex() == 0 else self.transaction_hash
        if not field.text().strip():
            self.message.setText(f"Enter a {field.accessibleName().lower()}.")
            field.setFocus()
        elif self.tabs.currentIndex() == 1:
            self.message.setText("AML screening is not available yet.")
        elif self.sanctions and not self.sanctions.ready:
            if self.sanctions.failed:
                self.message.setText("Could not load sanctions lists. Check your connection and the Sanctions tab.")
            else:
                self.message.setText("Downloading sanctions lists. Check progress in Sanctions and try again.")
        else:
            self.form_card.setEnabled(False)
            self.check.setText("Checking…")
            limitations = self.sanctions.limitations() if self.sanctions else ()
            task = WalletCheck(field.text(), self.network_picker.currentText(), limitations)
            task.match_found.connect(self.show_match)
            task.finished.connect(self.show_result)
            task.finished.connect(self.check_finished)
            QThreadPool.globalInstance().start(task.run)
            return
        self.message.show()

    @Slot()
    def show_match(self) -> None:
        self.risk_card.show_score(100, "First-hop risk")

    def show_saved_report(self, entry: CheckEntry, report: WalletReport) -> None:
        self.clear_result()
        self.tabs.setCurrentIndex(0)
        self.wallet_address.setText(entry.address)
        index = self.network_picker.findText(entry.network, Qt.MatchFlag.MatchFixedString)
        self.network_picker.setCurrentIndex(index)
        self.show_result(report, entry)
        self.verticalScrollBar().setValue(0)

    def show_wallet_label(self, label: WalletLabel | None) -> None:
        self.identity.setVisible(label is not None)
        if label is None:
            return
        self.entity_name.setText(exchange_name(label.entity))
        self.entity_icon.setVisible(label.category == "exchange")
        if label.category == "exchange":
            icon = exchange_icon(label.entity)
            self.entity_icon.setPixmap(icon.pixmap(QSize(22, 22), self.devicePixelRatioF()))
        role = label.role.replace("_", " ").strip().lower()
        if role and role != "unknown":
            if not role.endswith("wallet"):
                role += " wallet"
            self.wallet_role.setText(role.capitalize())
            self.wallet_role.show()
        else:
            self.wallet_role.hide()

    @Slot(object)
    def show_result(self, result: WalletReport | str, saved: CheckEntry | None = None) -> None:
        link = self.requested_link
        self.requested_link = None
        self.form_card.setEnabled(True)
        self.check.setText("Check")
        if isinstance(result, str):
            self.message.setText(result)
            self.message.show()
            return

        network = self.network_picker.currentText()
        native = result.assets.get("")
        compact = bool(native and native.utxo_network)
        scope, notes = describe_risk(result, compact=compact)
        details = [result.history_note, *result.limitations] if compact else []
        self.risk_card.setToolTip("\n".join(filter(None, details)))
        if saved:
            timestamp = saved.checked_at.astimezone().strftime("%Y-%m-%d %H:%M:%S")
            notes.insert(0, f"Saved check · {timestamp} (local time)")
        if result.save_error:
            notes.append(result.save_error)
        self.show_wallet_label(result.wallet_label)
        self.graph.set_report(result)
        if result.assets:
            self.flows.show_report(result, network)
        if link:
            side, peer = link
            if native and peer in (native.possible_senders, native.possible_recipients)[side]:
                self.graph.open_transactions(side, peer)
            else:
                notes.append("The new check did not find this link in the transactions it loaded.")
        self.message.setText("\n".join(notes))
        self.message.setVisible(bool(notes))
        self.risk_card.show_score(saved.score if saved else result.score, scope)
        self.content_layout.activate()
        self.ensureWidgetVisible(self.risk_card, 0, 16)
