from PySide6.QtCore import QObject, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QIcon, QResizeEvent
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...core.first_hop import WalletReport
from ...core.wallet import InvalidWalletError
from ...services.first_hop import explore_wallet
from .. import ASSETS
from ..exchanges import exchange_icon, exchange_name
from ..widgets import styled_label
from .fund_flows import AssetPicker, graph_flows, short_address
from .graph_branch import GraphBranch
from .graph_canvas import NodeKey
from .hop_graph import HopGraph
from .interactive_graph import InteractiveGraph
from .utxo_transactions import UtxoTransactions
from .wallet_form import STYLE, NetworkPicker

GUIDE = "Double-click to expand · Drag to move or pan · Scroll to zoom · Click to copy"


class GraphSearch(QObject):
    finished = Signal(object)

    def __init__(self, address: str, network: str):
        super().__init__()
        self.address = address
        self.network = network

    def run(self) -> None:
        try:
            report = explore_wallet(self.address, self.network)
        except InvalidWalletError as error:
            self.finished.emit(str(error))
        except Exception:
            self.finished.emit("Could not load the graph. Retry the search.")
            raise
        else:
            self.finished.emit(report)


class GraphIntelligencePage(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("content")
        self.setStyleSheet(STYLE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 24)
        layout.setSpacing(16)
        layout.addWidget(styled_label("title", "Graph Intelligence"))

        self.form = QFrame()
        self.form.setObjectName("card")
        panel = QVBoxLayout(self.form)
        panel.setContentsMargins(18, 16, 18, 16)
        self.search_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.search_row.setSpacing(12)
        self.address = QLineEdit()
        self.address.setAccessibleName("Wallet address")
        self.address.setPlaceholderText("Enter wallet address")
        self.address.setFixedHeight(46)
        self.address.setClearButtonEnabled(True)
        self.search_icon = QIcon(str(ASSETS / "search.svg"))
        self.address_icon = self.address.addAction(self.search_icon, QLineEdit.ActionPosition.LeadingPosition)
        self.address.returnPressed.connect(self.search)
        self.address.textChanged.connect(self.clear_graph)
        self.search_row.addWidget(self.address, 1)
        actions = QHBoxLayout()
        self.network_picker = NetworkPicker()
        self.network_picker.currentIndexChanged.connect(self.clear_graph)
        actions.addWidget(self.network_picker)
        self.submit = QPushButton("Search")
        self.submit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.submit.setFixedSize(126, 46)
        self.submit.clicked.connect(self.search)
        actions.addWidget(self.submit)
        self.search_row.addLayout(actions)
        panel.addLayout(self.search_row)
        self.message = styled_label("message")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.message.setWordWrap(True)
        self.message.hide()
        panel.addWidget(self.message)
        layout.addWidget(self.form)

        self.empty = QFrame()
        self.empty.setObjectName("card")
        empty_layout = QVBoxLayout(self.empty)
        empty_layout.addStretch()
        icon = QLabel()
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setPixmap(QIcon(str(ASSETS / "waypoints-active.svg")).pixmap(64, 46))
        empty_layout.addWidget(icon)
        self.hint = styled_label("message")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint.setWordWrap(True)
        empty_layout.addWidget(self.hint)
        empty_layout.addStretch()
        layout.addWidget(self.empty, 1)

        self.canvas = InteractiveGraph()
        self.canvas.expand_requested.connect(self.expand_wallet)
        self.canvas.transaction_requested.connect(self.open_transactions)
        self.pending = None
        self.graph = HopGraph(self.canvas)
        self.picker = AssetPicker()
        self.picker.setMaximumWidth(360)
        self.picker.currentIndexChanged.connect(self.select_asset)
        self.graph.header.addWidget(self.picker, 2)
        self.graph.content_layout.insertWidget(1, self.picker.show_unlisted)
        self.graph.header.addStretch(1)
        zoom = styled_label("message")
        zoom.setAlignment(Qt.AlignmentFlag.AlignCenter)
        zoom.setFixedWidth(54)
        self.canvas.zoom_changed.connect(lambda value: zoom.setText(f"{value}%"))
        for text, description, action in (
            ("−", "Zoom out", lambda: self.canvas.zoom(1 / 1.2)),
            ("+", "Zoom in", lambda: self.canvas.zoom(1.2)),
            ("Fit", "Show the full graph", self.canvas.fit),
            ("Reset", "Restore the initial layout", self.canvas.reset_layout),
        ):
            button = QPushButton(text)
            button.setFixedSize(34 if len(text) == 1 else 60, 34)
            button.setAccessibleName(description)
            button.setToolTip(description)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setStyleSheet("""
                QPushButton { background: #f0edff; color: #6745ed; font-size: 14px; }
                QPushButton:hover { background: #e4dcff; }
            """)
            button.clicked.connect(action)
            self.graph.header.addWidget(button)
            if text == "−":
                self.graph.header.addWidget(zoom)
        self.guide = QLabel(GUIDE)
        self.guide.setTextFormat(Qt.TextFormat.PlainText)
        self.guide.setWordWrap(True)
        self.guide.setStyleSheet("color: #626a80; font-size: 12px;")
        self.graph.content_layout.addWidget(self.guide)
        self.canvas.layout_changed.connect(self.show_graph_info)
        layout.addWidget(self.graph, 1)
        self.clear_graph()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        narrow = event.size().width() < 710
        self.search_row.setDirection(QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight)

    def clear_graph(self) -> None:
        self.canvas.clear_search()
        self.address_icon.setIcon(self.search_icon)
        self.address_icon.setToolTip("")
        self.reports: dict[str, WalletReport] = {}
        self.guide.setText(GUIDE)
        self.graph.hide()
        self.message.hide()
        self.hint.setText("Search for a wallet to explore its first-hop transfers.")
        self.empty.show()

    def search(self) -> None:
        if not self.form.isEnabled():
            return
        self.clear_graph()
        if not self.address.text().strip():
            self.message.setText("Enter a wallet address.")
            self.message.show()
            self.address.setFocus()
            return
        self.form.setEnabled(False)
        self.hint.setText("Loading first-hop transfers…")
        task = GraphSearch(self.address.text(), self.network_picker.currentText())
        task.finished.connect(self.show_graph)
        QThreadPool.globalInstance().start(task.run)

    @Slot(object)
    def show_graph(self, result: WalletReport | str) -> None:
        self.form.setEnabled(True)
        if isinstance(result, str):
            self.clear_graph()
            self.message.setText(result)
            self.message.show()
            return

        notes = []
        self.canvas.exchanges = result.exchanges.copy()
        self.canvas.participant_labels = result.participant_labels.copy()
        entity = result.exchanges.get(result.address)
        if entity:
            self.address_icon.setIcon(exchange_icon(entity))
            self.address_icon.setToolTip(exchange_name(entity))
        if result.labels_error:
            notes.append(result.labels_error)
        if result.sanctions_note:
            notes.append(result.sanctions_note)
        if result.direct_sources:
            notes.append("Wallet listed by " + ", ".join(sorted(result.direct_sources)) + ".")
        if result.history_note:
            notes.append(result.history_note)
        if result.shared_transactions:
            notes.append("Dashed links have no exact payment amount. Click the tx count for details.")
        if result.limitations:
            notes.append("Partial data. " + " ".join(result.limitations))
        elif not result.assets and not result.history_note:
            notes.append("No incoming or outgoing transfers with a positive value were found.")
        self.message.setText(" ".join(notes))
        self.message.setVisible(bool(notes))
        self.canvas.listed = bool(result.direct_sources)
        self.picker.set_report(result, self.network_picker.currentText())
        self.picker.setVisible(bool(result.assets))
        self.select_asset()
        self.empty.hide()
        self.graph.show()

    def select_asset(self) -> None:
        if self.picker.currentIndex() < 0:
            self.picker.setToolTip("")
            self.canvas.asset = None
            self.graph.set_flows(self.picker.report.address, "", [], [])
            if self.picker.report.assets:
                self.guide.setText("Show hidden tokens to inspect their transfers.")
            return
        asset, incoming, outgoing = self.picker.selected_flows()
        self.canvas.asset = asset.contract
        self.graph.set_flows(self.picker.report.address, "", incoming, outgoing)

    def show_graph_info(self) -> None:
        self.graph.title.setText("Connections" if self.canvas.branches else "First hop")
        provider = self.picker.report.history_provider
        self.guide.setText(f"{provider} · {GUIDE}" if provider else GUIDE)

    def open_transactions(self, parent: str, side: int, peer: str) -> None:
        report = self.picker.report if parent == self.canvas.address else self.reports[parent]
        UtxoTransactions(self, report, side, peer).open()

    @Slot(object)
    def expand_wallet(self, key: NodeKey) -> None:
        if self.pending is not None or self.picker.currentIndex() < 0:
            return
        address = key[0]
        self.pending = key, self.canvas.sides
        if address in self.reports:
            self.finish_expansion(self.reports[address])
            return

        self.form.setEnabled(False)
        self.picker.setEnabled(False)
        self.picker.show_unlisted.setEnabled(False)
        self.guide.setText(f"Loading transfers for {short_address(address)}…")
        task = GraphSearch(address, self.network_picker.currentText())
        task.finished.connect(self.finish_expansion)
        QThreadPool.globalInstance().start(task.run)

    @Slot(object)
    def finish_expansion(self, result: WalletReport | str) -> None:
        if self.pending is None:
            return
        key, sides = self.pending
        self.pending = None
        self.form.setEnabled(True)
        self.picker.setEnabled(True)
        self.picker.show_unlisted.setEnabled(True)
        if sides is not self.canvas.sides:
            self.guide.setText(GUIDE)
            return
        if isinstance(result, str):
            self.guide.setText(result)
            return

        address = key[0]
        self.canvas.exchanges.update(result.exchanges)
        self.canvas.participant_labels.update(result.participant_labels)
        if result.assets or not result.limitations:
            self.reports[address] = result
        asset = result.assets.get(self.picker.currentData())
        label = short_address(address)
        warning = " Partial data. " + " ".join(result.limitations) if result.limitations else ""
        if result.history_note:
            warning = " " + result.history_note + warning
        if result.sanctions_note:
            warning += " " + result.sanctions_note
        if result.labels_error:
            warning += " " + result.labels_error
        if asset is None:
            if result.limitations or result.history_note:
                self.guide.setText(f"{label} ·" + warning)
            else:
                self.guide.setText(f"{label} · No transfers found for the selected asset." + warning)
            return

        if any(branch.parent[0] == address for branch in self.canvas.branches):
            self.guide.setText(f"{label} · All loaded connections are already shown." + warning)
            return

        incoming, outgoing = graph_flows(asset, result)
        self.canvas.add_branch(GraphBranch(key, incoming, outgoing))
        note = f"{label} · {len(incoming):,} incoming links · {len(outgoing):,} outgoing links."
        if not self.canvas.auto_fit:
            note += " Use Fit to see the full graph."
        self.guide.setText(note + warning)
