from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.first_hop import WalletReport
from ..exchanges import exchange_icon, exchange_name
from ..widgets import styled_label


class UtxoTransactions(QDialog):
    def __init__(
        self, parent: QWidget, report: WalletReport, side: int | None = None, peer: str = "",
    ):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        network = report.assets[""].utxo_network
        if network is None:
            raise ValueError("Transaction details require a Bitcoin or Litecoin report.")
        self.network = network
        self.setWindowTitle(f"{self.network.name} transaction details")
        self.resize(920, 680)
        self.setStyleSheet("""
            QDialog { background: white; }
            QLabel { color: #535b71; font-size: 13px; }
            QLabel#heading { color: #191c2d; font-size: 18px; font-weight: 600; }
            QLabel#section { color: #242a40; font-size: 14px; font-weight: 600; }
            QPushButton { background: #f0edff; color: #6745ed; padding: 6px 12px; }
            QPushButton:hover { background: #e6dfff; }
            QTreeWidget { border: 1px solid #e4e6ee; border-radius: 10px;
                          color: #242a40; background: white; font-size: 13px; }
            QTreeWidget::item { height: 32px; padding: 0 5px; }
            QTreeWidget::item:selected { background: #f0edff; color: #5535d7; }
            QHeaderView::section { background: #f7f8fc; color: #626a80;
                                   padding: 6px; border: none; font-size: 12px; }
        """)
        self.report = report
        self.peer = peer
        self.transactions = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        layout.addWidget(styled_label("heading", "Transactions with multiple input addresses"))
        hint = QLabel(
            "Each row totals one address within this transaction. "
            "A direct link is established when the other inputs cannot cover the output. "
            "The exact amount contributed may still be unknown."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.picker = QComboBox()
        self.picker.setFixedHeight(36)
        self.picker.setAccessibleName(f"{self.network.name} transaction")
        for tx in report.shared_transactions:
            net = tx.net_amount(report.address)
            if peer:
                peers, wallet_side = (tx.inputs, tx.outputs) if side == 0 else (tx.outputs, tx.inputs)
                if peer not in peers or report.address not in wallet_side:
                    continue
            elif (side == 0 and net <= 0) or (side == 1 and net >= 0):
                continue
            self.transactions.append(tx)
            sign = "+" if net > 0 else "−" if net < 0 else ""
            change = f"Checked address   {sign}{self.format_amount(net)}"
            self.picker.addItem(f"{len(self.transactions)}   ·   {tx.txid[:14]}…   ·   {change}")
        layout.addWidget(self.picker)
        row = QHBoxLayout()
        self.txid = QLabel()
        self.txid.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(self.txid, 1)
        copy = QPushButton("Copy transaction ID")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.txid.text()))
        row.addWidget(copy)
        layout.addLayout(row)
        self.tables = []
        for title in ("Inputs", "Outputs"):
            heading = styled_label("section")
            layout.addWidget(heading)
            table = QTreeWidget()
            table.setAccessibleName(title)
            table.setRootIsDecorated(False)
            table.setUniformRowHeights(True)
            table.setHeaderLabels(["Address", "Label", "Sanctions", "Amount"])
            table.header().setStretchLastSection(False)
            table.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            table.setColumnWidth(1, 150)
            table.setColumnWidth(2, 100)
            table.setColumnWidth(3, 150)
            table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
            table.itemClicked.connect(self.copy_address)
            self.tables.append((title, heading, table))
            layout.addWidget(table, 1)
        self.hint = QLabel()
        layout.addWidget(self.hint)
        self.picker.currentIndexChanged.connect(self.show_transaction)
        if self.transactions:
            self.show_transaction(0)
        else:
            copy.setEnabled(False)
            self.hint.setText("Transaction details are unavailable. Run a new check.")

    def format_amount(self, amount: int) -> str:
        whole, fraction = divmod(abs(amount), 100_000_000)
        value = f"{whole}.{fraction:08d}".rstrip("0").rstrip(".")
        return f"{value} {self.network.symbol}"

    def show_transaction(self, index: int) -> None:
        tx = self.transactions[index]
        self.txid.setText(tx.txid)
        self.hint.setText("Click a row to copy the full address.")
        for (title, heading, table), amounts in zip(self.tables, (tx.inputs, tx.outputs), strict=True):
            heading.setText(f"{title} ({len(amounts):,})   ·   {self.format_amount(sum(amounts.values()))}")
            table.clear()
            ordered = sorted(amounts, key=lambda a: (
                a != self.report.address, a != self.peer, a not in self.report.participant_sanctions,
                a not in self.report.participant_labels, -amounts[a],
            ))
            for address in ordered:
                label = self.report.participant_labels.get(address)
                name = exchange_name(label.entity) if label else "Unknown"
                sources = ", ".join(self.report.participant_sanctions.get(address, []))
                item = QTreeWidgetItem([
                    address or "Unidentified script", name, sources, self.format_amount(amounts[address]),
                ])
                item.setData(0, Qt.ItemDataRole.UserRole, address)
                item.setTextAlignment(3, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if label and label.category == "exchange":
                    item.setIcon(1, exchange_icon(label.entity))
                if sources:
                    item.setForeground(2, QColor("#c52e49"))
                if address == self.report.address:
                    item.setText(0, "Checked   ·   " + address)
                    item.setForeground(0, QColor("#6745ed"))
                    item.setBackground(0, QColor("#f4f1ff"))
                elif address == self.peer:
                    item.setText(0, "Selected   ·   " + address)
                    item.setBackground(0, QColor("#fff4dc"))
                for column in range(4):
                    item.setToolTip(column, item.text(column))
                table.addTopLevelItem(item)
            table.scrollToTop()

    def copy_address(self, item: QTreeWidgetItem) -> None:
        address = item.data(0, Qt.ItemDataRole.UserRole)
        if address:
            QApplication.clipboard().setText(address)
            self.hint.setText(f"Copied {address}")
