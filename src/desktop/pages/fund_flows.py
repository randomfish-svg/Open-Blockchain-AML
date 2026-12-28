from dataclasses import dataclass

from PySide6.QtCore import QRectF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from ...core.first_hop import AssetFlow, WalletReport
from ...services.tokens import LIST_NAME, get_flow_assets
from ..exchanges import exchange_name

TITLE = "color: #191c2d; font-size: 18px; font-weight: 600;"
COLORS = ("#6745ed", "#18b6a4", "#5389f7", "#f4ac45")
RED = "#e34560"
OTHER = "#c8cede"
UNASSIGNED = "#ce8727"
PAGE_SIZE = 4


def short_address(address: str) -> str:
    return f"{address[:6]}…{address[-4:]}"


@dataclass(frozen=True)
class Share:
    address: str
    amount: int
    total: int
    color: str
    sources: str = ""
    possible_count: int = 0
    linked_txid: str = ""

    @property
    def graph_label(self) -> str:
        if not self.amount:
            return f"{self.possible_count} tx"
        return self.percentage

    @property
    def percentage(self) -> str:
        value = self.amount * 100 / self.total
        if value < 0.01:
            return "<0.01%"
        if self.amount < self.total and value > 99.99:
            return ">99.99%"
        return f"{value:.2f}%"


def calculate_shares(
    amounts: dict[str, int], matches: dict[str, set[str]],
    possible: dict[str, int] | None = None, unassigned: int = 0,
    participant_sanctions: dict[str, list[str]] | None = None,
    linked: dict[str, str] | None = None,
) -> list[Share]:
    possible = possible or {}
    total = sum(amounts.values()) + unassigned
    peers = sorted(amounts, key=lambda a: (a not in matches, -amounts[a], a))
    shares = []
    for index, address in enumerate(peers):
        sources = ", ".join(sorted(matches.get(address, ())))
        color = RED if sources else COLORS[index % len(COLORS)]
        shares.append(Share(address, amounts[address], total, color, sources, possible.get(address, 0)))
    if possible:
        sanctions = participant_sanctions or {}
        linked = linked or {}
        candidates = sorted(possible.keys() - amounts.keys(), key=lambda a: (-possible[a], a))
        for address in candidates:
            txid = linked.get(address, "")
            sources = matches.get(address, ()) if txid else sanctions.get(address, ())
            color = RED if txid and sources else UNASSIGNED
            shares.append(Share(address, 0, total, color, ", ".join(sorted(sources)), possible[address], txid))
        shares.sort(key=lambda item: (not item.sources, not (item.amount or item.linked_txid)))
    return shares


def graph_flows(asset: AssetFlow, report: WalletReport) -> tuple[list[Share], list[Share]]:
    matches = report.matches.copy()
    for peer, match in report.counterparty_labels.items():
        matches.setdefault(peer, {exchange_name(match.entity)})
    incoming = calculate_shares(
        asset.incoming, matches, asset.possible_senders, asset.unassigned_incoming,
        report.participant_sanctions, asset.linked_senders,
    )
    outgoing = calculate_shares(
        asset.outgoing, matches, asset.possible_recipients, asset.unassigned_outgoing,
        report.participant_sanctions, asset.linked_recipients,
    )
    return incoming, outgoing


class AssetPicker(QComboBox):
    FLOW_ROLE = Qt.ItemDataRole.UserRole + 1

    def __init__(self):
        super().__init__()
        self.setAccessibleName("Asset and token contract")
        self.setFixedHeight(34)
        self.setMinimumWidth(178)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

        self.show_unlisted = QCheckBox()
        self.show_unlisted.setStyleSheet("color: #535b71; font-size: 13px;")
        self.show_unlisted.setToolTip(
            f"{LIST_NAME} matches tokens by network and contract. "
            "Listing does not guarantee safety. Risk matches are always shown."
        )
        self.show_unlisted.toggled.connect(self.toggle_unlisted)

    def set_report(self, report: WalletReport, network: str) -> None:
        self.report = report
        self.assets = get_flow_assets(report, network)
        count = len(self.assets.hidden)
        with QSignalBlocker(self.show_unlisted):
            self.show_unlisted.setChecked(False)
        if self.assets.symbols:
            self.show_unlisted.setText(f"Show unlisted tokens ({count})")
        else:
            self.show_unlisted.setText(f"Token list unavailable · Show other tokens ({count})")
        self.show_unlisted.setVisible(count > 0)
        self.setPlaceholderText("Tokens hidden")
        with QSignalBlocker(self):
            self.clear()
            for asset in self.assets.visible:
                self.add_asset(asset)
            self.setCurrentIndex(0 if self.count() else -1)
        self.setToolTip("")

    def add_asset(self, asset: AssetFlow) -> None:
        label = asset.symbol
        source = "Native asset"
        if asset.contract:
            listed = asset.contract.lower() in self.assets.symbols
            source = LIST_NAME
            label += " · " + short_address(asset.contract)
            if not listed:
                source = "Unlisted" if self.assets.symbols else "Unknown"
                label = source + " · " + label
        if asset.has_match(self.report.matches.keys()):
            label = "Sanctions match · " + label
        elif asset.has_match(self.report.category_matches) or asset.has_match(self.report.tag_matches):
            label = "Counterparty risk · " + label
        self.addItem(label, asset.contract)
        self.setItemData(self.count() - 1, asset, self.FLOW_ROLE)
        self.setItemData(self.count() - 1, (source + "\n" + asset.contract).strip(), Qt.ItemDataRole.ToolTipRole)

    def toggle_unlisted(self, show: bool) -> None:
        if show:
            for asset in self.assets.hidden:
                self.add_asset(asset)
            if self.currentIndex() < 0:
                self.setCurrentIndex(0)
        else:
            start = len(self.assets.visible)
            if start and self.currentIndex() >= start:
                self.setCurrentIndex(0)
            self.model().removeRows(start, len(self.assets.hidden))

    def selected_flows(self) -> tuple[AssetFlow, list[Share], list[Share]]:
        asset = self.currentData(self.FLOW_ROLE)
        self.setToolTip(self.currentData(Qt.ItemDataRole.ToolTipRole))
        incoming, outgoing = graph_flows(asset, self.report)
        return asset, incoming, outgoing


class Donut(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(168, 168)
        self.slices = []
        self.total = ""
        self.unit = ""

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            ring = QRectF(13, 13, 142, 142)
            painter.setPen(QPen(QColor("#eef0f6"), 21))
            painter.drawEllipse(ring)
            angle = 90 * 16
            for share in self.slices:
                span = round(360 * 16 * share.amount / share.total)
                gap = min(32, span // 5) if len(self.slices) > 1 else 0
                painter.setPen(QPen(QColor(share.color), 21, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
                painter.drawArc(ring, angle, gap - span)
                angle -= span

            font = self.font()
            font.setBold(True)
            font.setPixelSize(16 if len(self.total) > 9 else 18)
            painter.setFont(font)
            painter.setPen(QColor("#191c2d"))
            painter.drawText(24, 58, 120, 29, Qt.AlignmentFlag.AlignCenter, self.total)
            font.setBold(False)
            font.setPixelSize(13)
            painter.setFont(font)
            painter.setPen(QColor("#626a80"))
            text = painter.fontMetrics().elidedText(self.unit, Qt.TextElideMode.ElideRight, 108)
            painter.drawText(24, 88, 120, 22, Qt.AlignmentFlag.AlignCenter, text)


class FundFlows(QFrame):
    asset_changed = Signal(str, str, list, list)
    asset_available = Signal(bool)
    details_requested = Signal(int)

    def __init__(self):
        super().__init__()
        self.setObjectName("card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 18)
        header = QHBoxLayout()
        title = QLabel("Fund flows")
        title.setStyleSheet(TITLE)
        header.addWidget(title)
        header.addStretch()
        self.picker = AssetPicker()
        self.picker.currentIndexChanged.connect(self.select_asset)
        header.addWidget(self.picker, 1)
        layout.addLayout(header)
        layout.addWidget(self.picker.show_unlisted)

        self.direction = QTabBar()
        self.direction.setDrawBase(False)
        self.direction.setExpanding(False)
        self.direction.setStyleSheet("QTabBar::tab { height: 36px; }")
        self.direction.addTab("Incoming")
        self.direction.addTab("Outgoing")
        self.direction.currentChanged.connect(self.draw_chart)
        layout.addWidget(self.direction)

        self.chart = QWidget()
        body = QHBoxLayout(self.chart)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(22)
        self.donut = Donut()
        body.addWidget(self.donut)
        legend = QVBoxLayout()
        body.addLayout(legend, 1)
        self.rows = []
        self.details = QPushButton("Unassigned  ›")
        self.details.setCursor(Qt.CursorShape.PointingHandCursor)
        self.details.setStyleSheet("""
            QPushButton { color: #915300; background: #fff2da; font-size: 13px;
                          text-align: left; padding: 3px 6px; border-radius: 6px; }
            QPushButton:hover { background: #ffe4ae; }
        """)
        self.details.clicked.connect(lambda: self.details_requested.emit(self.direction.currentIndex()))
        self.details.hide()
        for _ in range(PAGE_SIZE + 1):
            row = QHBoxLayout()
            dot = QLabel("●")
            label = QLabel()
            label.setStyleSheet("color: #454d64; font-size: 13px;")
            percent = QLabel()
            percent.setStyleSheet("color: #191c2d; font-size: 13px; font-weight: 600;")
            row.addWidget(dot)
            row.addWidget(label, 1)
            if not self.rows:
                row.addWidget(self.details, 1)
            row.addWidget(percent)
            legend.addLayout(row)
            self.rows.append((dot, label, percent))
        layout.addWidget(self.chart, 1)
        self.caption = QLabel()
        self.caption.setWordWrap(True)
        self.caption.setStyleSheet("color: #626a80; font-size: 12px;")
        layout.addWidget(self.caption)

    def show_report(self, report: WalletReport, network: str) -> None:
        self.picker.set_report(report, network)
        self.select_asset()
        self.show()

    def select_asset(self) -> None:
        available = self.picker.currentIndex() >= 0
        self.direction.setVisible(available)
        self.chart.setVisible(available)
        self.asset_available.emit(available)
        if not available:
            self.caption.setText("Show hidden tokens to inspect their transfers.")
            self.picker.setToolTip("")
            return
        self.asset, incoming, outgoing = self.picker.selected_flows()
        self.flows = incoming, outgoing
        self.direction.setTabText(0, f"Incoming ({len(incoming)})")
        self.direction.setTabText(1, f"Outgoing ({len(outgoing)})")
        show_outgoing = not incoming and not self.asset.unassigned_incoming
        if outgoing and outgoing[0].sources and not (incoming and incoming[0].sources):
            show_outgoing = True
        self.direction.blockSignals(True)
        self.direction.setCurrentIndex(1 if show_outgoing else 0)
        self.direction.blockSignals(False)
        self.draw_chart()
        self.asset_changed.emit(self.picker.report.address, self.asset.symbol, incoming, outgoing)

    def draw_chart(self) -> None:
        side = self.direction.currentIndex()
        shares = [item for item in self.flows[side] if item.amount]
        unassigned = self.asset.unassigned_outgoing if side else self.asset.unassigned_incoming
        network = self.asset.utxo_network
        can_inspect = bool(unassigned and self.picker.report.shared_transactions)
        self.details.setVisible(can_inspect)
        total = sum(item.amount for item in shares) + unassigned
        if unassigned:
            shares.insert(0, Share("", unassigned, total, UNASSIGNED))
        slices = shares[:PAGE_SIZE]
        if len(shares) > PAGE_SIZE:
            remaining = total - sum(item.amount for item in slices)
            slices.append(Share("", remaining, total, OTHER))

        for index, (dot, label, percent) in enumerate(self.rows):
            visible = index < len(slices)
            for widget in (dot, label, percent):
                widget.setVisible(visible)
            if visible:
                item = slices[index]
                dot.setStyleSheet(f"color: {item.color}; font-size: 12px;")
                if network and unassigned and index == 0:
                    label.setVisible(not can_inspect)
                    label.setText("Unassigned")
                    amount = f"{unassigned:,} {network.atomic_unit}"
                    label.setToolTip(f"{amount} across transactions with multiple sources")
                    self.details.setToolTip(f"{amount} · Click to inspect transactions")
                else:
                    label.setText(short_address(item.address) if item.address else "Other addresses")
                    label.setToolTip(item.address + (" · " + item.sources if item.sources else ""))
                percent.setText(item.percentage)

        value = total / 10 ** (self.asset.decimals or 0)
        self.donut.slices = slices
        self.donut.total = f"{value:.5g}"
        self.donut.unit = self.asset.symbol if self.asset.decimals is not None else "Raw units"
        self.donut.update()
        caption = "Share of transferred volume" if shares else "No transfers in this direction."
        if shares and network:
            self.donut.total = f"{value:.8f}".rstrip("0").rstrip(".")
            caption = f"Share of attributed {self.asset.symbol} volume"
            if unassigned:
                caption = (
                    "Unassigned spend may include fees." if side
                    else "Unassigned receipts have multiple possible sources."
                )
            self.donut.setToolTip(f"{total:,} {network.atomic_unit}")
        else:
            self.donut.setToolTip("")
        if shares and self.picker.report.history_provider:
            caption += f" · {self.picker.report.history_provider}"
        self.caption.setText(caption)
