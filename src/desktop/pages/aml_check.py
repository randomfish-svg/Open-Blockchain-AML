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
from ...core.wallet import matching_networks
from ...services.aml_check import analyze_wallet
from ...services.history import CheckEntry
from .. import ASSETS
from ..exchanges import exchange_icon, exchange_name
from .fund_flows import FundFlows
from .hop_graph import HopGraph
from .risk_score import RiskScoreCard
from .wallet_form import STYLE, NetworkPicker


class WalletCheck(QObject):
    match_found = Signal()
    finished = Signal(object)

    def __init__(self, address: str, network: str):
        super().__init__()
        self.address = address
        self.network = network

    def run(self) -> None:
        try:
            report = analyze_wallet(self.address, self.network, self.match_found.emit)
        except (ValueError, RuntimeError) as error:
            self.finished.emit("\n".join([str(error), *getattr(error, "__notes__", [])]))
        except Exception:
            self.finished.emit("Wallet check failed. Please retry.")
            raise
        else:
            self.finished.emit(report)


class AmlCheckPage(QScrollArea):
    check_finished = Signal()

    def __init__(self):
        super().__init__()
        self.setStyleSheet(STYLE)
        self.setWidgetResizable(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget(objectName="content")
        layout = QVBoxLayout(content)
        layout.setSizeConstraint(QLayout.SetMinimumSize)
        layout.setContentsMargins(32, 28, 32, 32)
        layout.setSpacing(20)
        layout.addWidget(QLabel("AML Check", objectName="title"))

        self.form_card = QFrame(objectName="card")
        layout.addWidget(self.form_card)
        self.results = QBoxLayout(QBoxLayout.LeftToRight)
        self.results.setSpacing(20)
        layout.addLayout(self.results)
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
        layout.addWidget(self.graph)
        layout.addStretch(1)
        panel = QVBoxLayout(self.form_card)
        panel.setContentsMargins(22, 0, 22, 21)
        panel.setSpacing(0)

        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.tabs.setCursor(Qt.PointingHandCursor)
        self.tabs.setIconSize(QSize(18, 18))
        self.inputs = QStackedWidget()
        self.inputs.setFixedHeight(46)
        self.message = QLabel(objectName="message")
        self.message.setTextFormat(Qt.PlainText)
        self.message.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.message.setWordWrap(True)
        self.message.setContentsMargins(0, 14, 0, 0)
        self.message.hide()

        for title, icon_name, field_name in (
            ("Wallet Check", "wallet", "Wallet address"),
            ("Transaction Check", "arrow-left-right", "Transaction hash"),
        ):
            icon = QIcon(str(ASSETS / f"{icon_name}.svg"))
            icon.addFile(str(ASSETS / f"{icon_name}-active.svg"), QSize(), QIcon.Normal, QIcon.On)
            self.tabs.addTab(icon, title)
            field = QLineEdit()
            field.setAccessibleName(field_name)
            field.setPlaceholderText(f"Enter {field_name.lower()}")
            field.addAction(QIcon(str(ASSETS / "search.svg")), QLineEdit.LeadingPosition)
            field.setClearButtonEnabled(True)
            field.textChanged.connect(self.clear_result)
            field.returnPressed.connect(self.submit)
            self.inputs.addWidget(field)

        self.tabs.currentChanged.connect(self.inputs.setCurrentIndex)
        self.tabs.currentChanged.connect(self.clear_result)
        panel.addWidget(self.tabs)
        divider = QFrame(objectName="divider")
        divider.setFixedHeight(1)
        panel.addWidget(divider)
        panel.addSpacing(19)

        self.network_picker = NetworkPicker(include_local=True)
        self.network_picker.currentIndexChanged.connect(self.clear_result)
        self.inputs.widget(0).textChanged.connect(self.update_networks)
        self.tabs.currentChanged.connect(self.update_networks)

        self.check = QPushButton(QIcon(str(ASSETS / "scan-line.svg")), "Check")
        self.check.setIconSize(QSize(20, 20))
        self.check.setFixedSize(144, 46)
        self.check.setCursor(Qt.PointingHandCursor)
        self.check.clicked.connect(self.submit)

        actions = QHBoxLayout()
        actions.setSpacing(12)
        actions.addWidget(self.network_picker)
        actions.addWidget(self.check)
        self.form = QBoxLayout(QBoxLayout.LeftToRight)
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
        self.entity_name.setTextFormat(Qt.PlainText)
        self.entity_name.setStyleSheet("color: #242a40; font-size: 15px; font-weight: 600;")
        self.wallet_role = QLabel()
        self.wallet_role.setTextFormat(Qt.PlainText)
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
        direction = QBoxLayout.TopToBottom if event.size().width() < 700 else QBoxLayout.LeftToRight
        self.form.setDirection(direction)
        self.results.setDirection(
            QBoxLayout.TopToBottom if event.size().width() < 875 else QBoxLayout.LeftToRight
        )

    def update_networks(self) -> None:
        address = self.inputs.currentWidget().text() if self.tabs.currentIndex() == 0 else ""
        self.network_picker.set_available_networks(matching_networks(address))

    def clear_result(self) -> None:
        self.identity.hide()
        self.graph.canvas.exchanges = {}
        self.message.hide()
        self.risk_card.hide()
        self.flows.hide()
        self.graph.hide()

    def recheck_transaction(self, side: int, peer: str) -> None:
        self.requested_link = side, peer
        self.submit()

    def submit(self) -> None:
        if not self.form_card.isEnabled():
            return
        self.clear_result()
        field = self.inputs.currentWidget()
        if not field.text().strip():
            self.message.setText(f"Enter a {field.accessibleName().lower()}.")
            field.setFocus()
        elif self.tabs.currentIndex() == 1:
            self.message.setText("AML screening is not available yet.")
        else:
            self.form_card.setEnabled(False)
            self.check.setText("Checking…")
            task = WalletCheck(field.text(), self.network_picker.currentText())
            task.match_found.connect(self.show_match)
            task.finished.connect(self.show_result)
            task.finished.connect(self.check_finished)
            QThreadPool.globalInstance().start(task.run)
            return
        self.message.show()

    @Slot()
    def show_match(self) -> None:
        self.risk_card.show_score(100, "First-hop sanctions")

    def show_saved_report(self, entry: CheckEntry, report: WalletReport) -> None:
        self.clear_result()
        self.tabs.setCurrentIndex(0)
        self.inputs.currentWidget().setText(entry.address)
        index = self.network_picker.findText(entry.network, Qt.MatchFixedString)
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

        notes = []
        if saved:
            timestamp = saved.checked_at.astimezone().strftime("%Y-%m-%d %H:%M:%S")
            notes.append(f"Saved check · {timestamp} (local time)")
        if result.save_error:
            notes.append(result.save_error)
        if result.labels_error:
            notes.append(result.labels_error)
        self.show_wallet_label(result.wallet_label)
        self.graph.set_report(result)
        if result.direct_sources:
            scope = "Direct sanctions"
            names = ", ".join(sorted(result.direct_sources))
            notes.append(f"Wallet listed by {names}. No history requested.")
        elif not result.history_checked:
            scope = "Local sanctions lists"
            if result.limitations:
                notes.extend(result.limitations)
            else:
                notes.append("Direct address check only. First-hop data is unavailable for this network.")
        else:
            scope = "Sanctions · wallet + first hop"
            if result.history_note:
                notes.append(f"{result.history_provider} · {result.history_note}")
            if result.matches:
                scope = "First-hop sanctions"
                names = ", ".join(sorted(set().union(*result.matches.values())))
                notes.append(f"Sanctioned counterparties ({len(result.matches)}) · {names}")
            if result.assets:
                self.flows.show_report(result, self.network_picker.currentText())
            elif not result.limitations and not result.history_note:
                source = result.history_provider or "The indexer"
                notes.append(f"{source} returned no incoming or outgoing transfers with a positive value.")
            if result.limitations:
                notes.append("Partial history. " + " ".join(result.limitations))
        if link:
            side, peer = link
            btc = result.assets.get("")
            if btc and peer in (btc.possible_senders, btc.possible_recipients)[side]:
                self.graph.open_transactions(side, peer)
            else:
                notes.append("The new check did not find this link in the transactions it loaded.")
        self.message.setText("\n".join(notes))
        self.message.setVisible(bool(notes))
        self.risk_card.show_score(saved.score if saved else result.score, scope)
        self.widget().layout().activate()
        self.ensureWidgetVisible(self.risk_card, 0, 16)
