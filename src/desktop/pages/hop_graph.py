from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from ...core.first_hop import WalletReport
from .fund_flows import TITLE, Share
from .graph_canvas import GraphCanvas
from .utxo_transactions import UtxoTransactions


class HopGraph(QFrame):
    recheck_requested = Signal(int, str)

    def __init__(self, canvas: GraphCanvas | None = None, *, page_size: int | None = None):
        super().__init__()
        self.setObjectName("card")
        self.page_size = page_size
        self.content_layout = QVBoxLayout(self)
        self.content_layout.setContentsMargins(22, 18, 22, 16)
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setStyleSheet(TITLE)
        self.header = QHBoxLayout()
        self.header.addWidget(self.title)
        self.content_layout.addLayout(self.header)
        self.details = QPushButton(self)
        self.details.setStyleSheet("""
            QPushButton { background: #f0edff; color: #6745ed; padding: 5px 10px; font-size: 13px; }
            QPushButton:hover { background: #e6dfff; }
        """)
        self.details.hide()
        self.details.clicked.connect(lambda: self.open_transactions())
        self.filter = QComboBox(self)
        self.filter.addItems(["All addresses", "With amounts", "Without amounts"])
        self.filter.setAccessibleName("Connection type")
        self.filter.setFixedSize(180, 34)
        self.filter.hide()
        self.filter.currentIndexChanged.connect(self.filter_connections)
        if page_size is not None:
            self.header.addStretch()
            self.header.addWidget(self.filter)
            self.header.addWidget(self.details)
        self.legend = QLabel()
        self.legend.setWordWrap(True)
        self.legend.setStyleSheet(
            "color: #535b71; font-size: 13px; background: #f7f8fc; padding: 9px; border-radius: 8px;"
        )
        self.legend.hide()
        self.content_layout.addWidget(self.legend)
        controls = QHBoxLayout()
        self.content_layout.addLayout(controls)
        self.controls = []
        steps = ((-1, "‹"), (1, "›")) if page_size is not None else ()
        for side in range(2):
            if side:
                controls.addStretch()
            label = QLabel()
            label.setStyleSheet("color: #626a80; font-size: 13px; font-weight: 500;")
            controls.addWidget(label)
            buttons = []
            for step, text in steps:
                button = QPushButton(text)
                button.setAccessibleName(
                    ("Next" if step > 0 else "Previous") + (" recipients" if side else " senders")
                )
                button.setFixedSize(26, 26)
                button.setStyleSheet("""
                    QPushButton { background: #f0edff; color: #6745ed; font-size: 18px; }
                    QPushButton:disabled { background: #f7f8fc; color: #b6baca; }
                """)
                button.clicked.connect(lambda _, s=side, n=step: self.change_page(s, n))
                controls.addWidget(button)
                buttons.append(button)
            self.controls.append((label, *buttons))
        self.canvas = canvas if canvas is not None else GraphCanvas()
        if page_size is not None:
            self.canvas.transaction_requested.connect(
                lambda parent, side, peer: self.open_transactions(side, peer)
            )
        self.content_layout.addWidget(self.canvas, 1)

    def set_report(self, report: WalletReport) -> None:
        self.report = report
        self.canvas.exchanges = report.exchanges
        self.canvas.participant_labels = report.participant_labels
        self.canvas.has_details = bool(report.shared_transactions)
        self.details.setVisible(self.canvas.has_details)
        self.details.setText(f"Multi-input transactions ({len(report.shared_transactions)})")

    def open_transactions(self, side: int | None = None, peer: str = "") -> None:
        if not self.report.shared_transactions:
            prompt = QMessageBox(self)
            prompt.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            prompt.setWindowTitle("Transaction details")
            prompt.setText("This saved check contains transaction counts only.")
            prompt.setInformativeText(
                "Run a new check to load the latest transactions for this address. "
                "The original report will stay in History."
            )
            retry = prompt.addButton("Run a new check", QMessageBox.ButtonRole.AcceptRole)
            prompt.addButton(QMessageBox.StandardButton.Cancel)
            retry.clicked.connect(lambda: self.recheck_requested.emit(side, peer))
            prompt.open()
            return
        UtxoTransactions(self, self.report, side, peer).open()

    def set_flows(
        self, address: str, symbol: str, incoming: list[Share], outgoing: list[Share],
    ) -> None:
        self.title.setText(f"First hop · {symbol}" if symbol else "First hop")
        self.canvas.address = address
        self.side_titles = (
            "Input addresses" if any(item.possible_count for item in incoming) else "Senders",
            "Output addresses" if any(item.possible_count for item in outgoing) else "Recipients",
        )
        if self.page_size is None:
            for index, items in enumerate((incoming, outgoing)):
                self.controls[index][0].setText(f"{self.side_titles[index]} ({len(items):,})")
            self.canvas.set_nodes([incoming, outgoing])
            return
        self.all_flows = incoming, outgoing
        summary = []
        for title, items in zip(("Inputs", "Outputs"), self.all_flows, strict=True):
            possible = sum(not item.amount for item in items)
            if possible:
                summary.append(f"{title} · {len(items) - possible:,} with amounts · {possible:,} without")
        self.filter.setVisible(bool(summary))
        self.legend.setVisible(bool(summary))
        if summary:
            hint = "Dashed lines show shared transactions without an exact payment amount."
            if any(item.linked_txid and item.sources for items in self.all_flows for item in items):
                hint += " Red dashes mark risk matches where the other inputs cannot cover the output."
            if self.canvas.has_details:
                hint += " Click the tx count to see the inputs and outputs."
            else:
                hint += " Click a tx count and choose Run a new check to see transaction details."
            self.legend.setText("<b>" + " &nbsp; | &nbsp; ".join(summary) + "</b><br>" + hint)
        if self.filter.currentIndex():
            self.filter.setCurrentIndex(0)
        else:
            self.filter_connections(0)

    def filter_connections(self, mode: int) -> None:
        self.flows = [
            [item for item in items if not mode or bool(item.amount) == (mode == 1)]
            for items in self.all_flows
        ]
        self.starts = [0, 0]
        self.change_page(0, 0)

    def change_page(self, side: int, step: int) -> None:
        if self.page_size is None:
            return
        self.starts[side] += step * self.page_size
        visible = []
        for index, items in enumerate(self.flows):
            start = self.starts[index]
            stop = min(start + self.page_size, len(items))
            label, previous, following = self.controls[index]
            title = self.side_titles[index]
            if len(items) > self.page_size:
                title += f"  {start + 1}–{stop} of {len(items)}"
            else:
                title += f" ({len(items)})"
            label.setText(title)
            previous.setVisible(len(items) > self.page_size)
            following.setVisible(len(items) > self.page_size)
            previous.setEnabled(start > 0)
            following.setEnabled(stop < len(items))
            visible.append(items[start:stop])
        self.canvas.set_nodes(visible)
