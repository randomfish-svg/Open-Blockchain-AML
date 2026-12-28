from math import ceil, sqrt

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QIcon,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPolygonF,
    QResizeEvent,
    QTransform,
)
from PySide6.QtWidgets import QApplication, QToolTip, QWidget

from .. import ASSETS
from ..exchanges import exchange_icon, exchange_name
from .fund_flows import RED, Share, short_address

ROW_HEIGHT = 56
ROOT = ("", -1)
NodeKey = tuple[str, int]


def arrange_peers(
    keys: list[NodeKey], peers: dict[NodeKey, Share], anchor: QPointF,
    direction: int, width: float = 210, compact: bool = True,
) -> dict[NodeKey, QRectF]:
    columns = max(1, round(sqrt(len(keys) / 8))) if compact else 1
    rows = ceil(len(keys) / columns)
    positions = {}
    for column in range(columns):
        group = keys[column * rows:(column + 1) * rows]
        left = anchor.x() - width / 2 + direction * column * (width + 60)
        heights = [36 if compact and not peers[key].sources else 48 for key in group]
        top = anchor.y() - (sum(heights) + 8 * (len(group) - 1)) / 2
        for key, height in zip(group, heights, strict=True):
            positions[key] = QRectF(left, top, width, height)
            top += height + 8
    return positions


class GraphCanvas(QWidget):
    transaction_requested = Signal(str, int, str)

    def __init__(self):
        super().__init__()
        self.setMinimumWidth(474)
        self.setMouseTracking(True)
        self.wallet = QIcon(str(ASSETS / "wallet-active.svg"))
        self.address = ""
        self.exchanges: dict[str, str] = {}
        self.sides = ([], [])
        self.targets = {}
        self.peers: dict[NodeKey, Share] = {}
        self.branch_flows: dict[NodeKey, dict[int, Share]] = {}
        self.branch_parents: dict[NodeKey, str] = {}
        self.links: dict[tuple[NodeKey, NodeKey], Share] = {}
        self.hubs: set[NodeKey] = {ROOT}
        self.center = QPointF()
        self.transform = QTransform()
        self.listed = False
        self.has_details = False
        self.participant_labels = {}

    def set_nodes(self, sides: list[list[Share]]) -> None:
        self.sides = sides
        self.setMinimumHeight(max(260, max(map(len, sides)) * ROW_HEIGHT))
        self.arrange(self.width(), self.height())

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.arrange(self.width(), self.height())

    def wallet_label_rect(self) -> QRectF:
        width = 140 if self.address in self.exchanges else 116
        return QRectF(self.center.x() - width / 2, self.center.y() + 40, width, 22)

    def node_rects(self) -> dict[NodeKey, QRectF]:
        return {ROOT: self.wallet_label_rect().adjusted(0, -76, 0, 0), **self.targets}

    def arrange(self, width: int, height: int, *, compact: bool = False) -> None:
        self.center = QPointF(width / 2, height / 2)
        self.targets.clear()
        self.peers.clear()
        self.links.clear()
        self.branch_flows.clear()
        self.branch_parents.clear()
        self.hubs = {ROOT}
        node_width = min(210, width * 0.35)
        for side, shares in enumerate(self.sides):
            direction = 1 if side else -1
            x = self.center.x() + direction * ((width - node_width) / 2 - 2)
            keys = []
            for share in shares:
                key = (share.address, side)
                keys.append(key)
                self.peers[key] = share
                self.links[(ROOT, key) if side else (key, ROOT)] = share
            self.targets.update(arrange_peers(
                keys, self.peers, QPointF(x, self.center.y()), direction, node_width, compact,
            ))
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor("#e6e9f4"), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for x in range(8, self.width(), 18):
                for y in range(8, self.height(), 18):
                    painter.drawPoint(x, y)

            font = self.font()
            font.setPixelSize(13)
            painter.setFont(font)
            painter.setTransform(self.transform)
            viewport = self.transform.inverted()[0].mapRect(QRectF(self.rect()))
            self.draw_scene(painter, viewport)

    def draw_scene(self, painter: QPainter, viewport: QRectF) -> None:
        if self.transform.m11() < 0.35:
            self.draw_overview(painter, viewport)
            self.draw_wallet(painter)
            return

        visible = {key for key, rect in self.targets.items() if viewport.intersects(rect)}
        if viewport.contains(self.center):
            visible.add(ROOT)
        leaves = visible - self.hubs
        distant = []
        detailed = []
        for (sender, recipient), share in self.links.items():
            if sender in leaves or recipient in leaves or (sender in visible and recipient in visible):
                detailed.append((sender, recipient, share))
            else:
                start = self.center if sender == ROOT else self.targets[sender].center()
                end = self.center if recipient == ROOT else self.targets[recipient].center()
                distant.append(QLineF(start, end))
        if distant:
            painter.setPen(QPen(QColor(160, 160, 200, 80), 1))
            painter.drawLines(distant)
        for sender, recipient, share in detailed:
            if ROOT in (sender, recipient):
                peer = recipient if sender == ROOT else sender
                self.draw_link(painter, self.targets[peer], share, sender == ROOT)
            else:
                self.draw_link(
                    painter, self.targets[recipient], share, True, self.targets[sender],
                    bidirectional=(recipient, sender) in self.links,
                )
        for key in visible:
            if key != ROOT:
                self.draw_peer(painter, key)
        self.draw_wallet(painter)

    def draw_overview(self, painter: QPainter, viewport: QRectF) -> None:
        centers = {key: rect.center() for key, rect in self.targets.items()}
        centers[ROOT] = self.center
        lines = [QLineF(centers[start], centers[end]) for start, end in self.links]
        painter.setPen(QPen(QColor(154, 156, 196, 90), 1.5))
        painter.drawLines(lines)
        groups = {}
        exchanges = []
        for key, rect in self.targets.items():
            if viewport.intersects(rect):
                groups.setdefault(self.peers[key].color, []).append(rect)
                entity = self.exchanges.get(key[0])
                if entity:
                    exchanges.append((rect, entity))
        for color, rects in groups.items():
            painter.setPen(QPen(QColor(color), 3))
            painter.setBrush(QColor(RED) if color == RED else QColor("#f6f7fc"))
            painter.drawRects(rects)
            painter.setBrush(QColor(color))
            painter.drawRects([QRectF(rect.x(), rect.y(), 15, rect.height()) for rect in rects])
        for rect, entity in exchanges:
            size = round(rect.height()) - 4
            area = QRectF(rect.left() + 20, rect.top() + 2, size, size)
            painter.fillRect(area, Qt.GlobalColor.white)
            exchange_icon(entity).paint(painter, area.toRect())

    def draw_link(
        self, painter: QPainter, rect: QRectF, share: Share, outgoing: bool,
        origin: QRectF | None = None, *, bidirectional: bool = False,
    ) -> None:
        center = origin.center() if origin is not None else self.center
        delta = rect.center() - center
        half_width = origin.width() / 2 if origin is not None else 36
        half_height = origin.height() / 2 if origin is not None else (64 if delta.y() > 0 else 36)
        same_column = origin is not None and abs(delta.x()) < half_width
        if same_column:
            direction = QPointF(1 if center.x() < self.center.x() else -1, 0)
            start = center - direction * half_width
            end = rect.center() - direction * (rect.width() / 2)
            bend = min(115, 36 + abs(delta.y()) / 5)
        elif abs(delta.x()) > rect.width() / 2 + half_width:
            direction = QPointF(1 if delta.x() > 0 else -1, 0)
            start = center + direction * half_width
            end = rect.center() - direction * (rect.width() / 2)
            bend = abs(end.x() - start.x()) / 2
        else:
            direction = QPointF(0, 1 if delta.y() > 0 else -1)
            start = center + direction * half_height
            end = rect.center() - direction * (rect.height() / 2)
            bend = abs(end.y() - start.y()) / 2
        if bidirectional:
            shift = QPointF(-direction.y(), direction.x()) * 5
            start += shift
            end += shift
        path = QPainterPath(start)
        control = direction * bend
        path.cubicTo(start - control if same_column else start + control, end - control, end)
        color = QColor(share.color)
        stroke = QColor(color)
        stroke.setAlpha(155)
        if share.amount:
            painter.setPen(QPen(stroke, 1.5 + 2 * share.amount / share.total))
        else:
            painter.setPen(QPen(stroke, 1.5, Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        tip = end if outgoing else start
        base = tip + direction * (-8 if outgoing else 8)
        offset = QPointF(-direction.y(), direction.x()) * 4
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(QPolygonF([tip, base - offset, base + offset]))

    def draw_peer(self, painter: QPainter, key: NodeKey) -> None:
        rect = self.targets[key]
        share = self.peers[key]
        color = QColor(share.color)
        painter.setPen(QPen(color if share.sources else QColor("#dee2ef"), 1))
        painter.setBrush(QColor("#fff4f6" if share.sources else "#ffffff"))
        painter.drawRoundedRect(rect, 11, 11)
        entity = self.exchanges.get(share.address)
        if entity:
            icon = exchange_icon(entity)
            icon.paint(painter, round(rect.left() + 9), round(rect.center().y() - 10), 20, 20)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawEllipse(QPointF(rect.left() + 15, rect.center().y()), 5, 5)
        painter.setPen(QColor("#242a40"))
        text = rect.adjusted(36 if entity else 28, 0, -10, 0)
        address = short_address(share.address)
        flows = self.branch_flows.get(key)
        if not flows and share.possible_count and not share.amount:
            width = int(text.width() - 54)
            address = painter.fontMetrics().elidedText(address, Qt.TextElideMode.ElideMiddle, width)
            if rect.height() >= 48:
                painter.drawText(text.adjusted(0, 1, -54, -20), Qt.AlignmentFlag.AlignVCenter, address)
                painter.setPen(QColor("#846027"))
                label = self.participant_labels.get(share.address)
                name = exchange_name(label.entity) if label else "Unlabeled"
                if share.sources and share.linked_txid:
                    name = share.sources
                    painter.setPen(QColor("#c52e49"))
                elif share.sources:
                    name = f"Review · {share.sources}"
                name = painter.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, width)
                painter.drawText(text.adjusted(0, 20, -54, -2), Qt.AlignmentFlag.AlignVCenter, name)
            else:
                painter.drawText(text.adjusted(0, 0, -54, 0), Qt.AlignmentFlag.AlignVCenter, address)
            badge = QRectF(rect.right() - 60, rect.center().y() - 13, 54, 26)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#fff2da"))
            painter.drawRoundedRect(badge, 7, 7)
            painter.setPen(QColor("#915300"))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, share.graph_label + " ›")
            return
        if rect.width() < 196 or share.sources:
            painter.drawText(text.adjusted(0, 3, 0, -23), Qt.AlignmentFlag.AlignVCenter, address)
            text.adjust(0, 21, 0, -3)
            painter.setPen(QColor("#c52e49" if share.sources else "#535b71"))
            width = int(text.width()) - painter.fontMetrics().horizontalAdvance(share.graph_label) - 6
            source = painter.fontMetrics().elidedText(share.sources, Qt.TextElideMode.ElideRight, max(0, width))
            painter.drawText(text, Qt.AlignmentFlag.AlignVCenter, source)
        else:
            painter.drawText(text, Qt.AlignmentFlag.AlignVCenter, address)
        if not flows:
            painter.drawText(text, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, share.graph_label)
            return

        painter.save()
        font = painter.font()
        font.setPixelSize(12)
        font.setBold(True)
        painter.setFont(font)
        for index, (side, flow) in enumerate(flows.items()):
            offset = (index - (len(flows) - 1) / 2) * 15
            line = rect.adjusted(0, 0, -9, 0).translated(0, offset)
            painter.setPen(QColor("#6844dc" if side else "#048778"))
            direction = "OUT" if side else "IN"
            value = flow.graph_label
            if not flow.amount:
                painter.setPen(QColor("#915300"))
                value += " ›"
            painter.drawText(line, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{direction}  {value}")
        painter.restore()

    def draw_wallet(self, painter: QPainter) -> None:
        center = self.center
        painter.setPen(QPen(QColor("#e34560" if self.listed else "#6745ed"), 2))
        painter.setBrush(QColor("#fff4f6" if self.listed else "#f2efff"))
        painter.drawEllipse(center, 35, 35)
        self.wallet.paint(painter, int(center.x()) - 14, int(center.y()) - 14, 28, 28)
        entity = self.exchanges.get(self.address)
        label = self.wallet_label_rect()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(Qt.GlobalColor.white)
        painter.drawRoundedRect(label, 6, 6)
        if entity:
            exchange_icon(entity).paint(painter, round(label.left() + 6), round(label.top() + 2), 18, 18)
            label.adjust(24, 0, 0, 0)
        painter.setPen(QColor("#c52e49" if self.listed else "#5535d7"))
        painter.drawText(label, Qt.AlignmentFlag.AlignCenter, short_address(self.address))

    def transaction_target(
        self, key: NodeKey, position: QPointF,
    ) -> tuple[str, int, str] | None:
        if key == ROOT or self.transform.m11() < 0.35:
            return None
        point = self.transform.inverted()[0].map(position)
        rect = self.targets[key]
        if not rect.contains(point) or point.x() < rect.right() - 64:
            return None
        peer, side = key
        if key in self.branch_flows:
            flows = self.branch_flows[key]
            row = int(len(flows) == 2 and point.y() >= rect.center().y())
            side = tuple(flows)[row]
            share = flows[side]
            parent = self.branch_parents[key]
        else:
            share = self.peers[key]
            parent = self.address
        if share.possible_count and not share.amount:
            return parent, side, peer
        return None

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        for key, rect in self.targets.items():
            if rect.contains(event.position()):
                address, side = key
                self.setCursor(Qt.CursorShape.PointingHandCursor)
                label = self.participant_labels.get(address)
                entity = label.entity if label else self.exchanges.get(address)
                tip = f"{exchange_name(entity)}\n{address}" if entity else address
                share = self.peers[key]
                if share.sources:
                    tip += f"\nRisk signal: {share.sources}"
                if share.linked_txid:
                    tip += f"\nDirect link: the other inputs cannot cover the output.\n{share.linked_txid}"
                if share.possible_count:
                    role = "input" if side == 0 else "output"
                    unit = "transaction" if share.possible_count == 1 else "transactions"
                    tip += f"\nAppears as an {role} in {share.possible_count} shared {unit}."
                    tip += "\nThe amount exchanged in these transactions is unknown."
                    if self.transaction_target(key, event.position()):
                        action = "Click for details" if self.has_details else "Click to run a new check"
                        QToolTip.showText(event.globalPosition().toPoint(), f"{tip}\n{action}", self)
                        return
                QToolTip.showText(event.globalPosition().toPoint(), tip + "\nClick to copy", self)
                return
        self.unsetCursor()
        QToolTip.hideText()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        for key, rect in self.targets.items():
            if event.button() == Qt.MouseButton.LeftButton and rect.contains(event.position()):
                target = self.transaction_target(key, event.position())
                if target:
                    QToolTip.hideText()
                    self.transaction_requested.emit(*target)
                    return
                QApplication.clipboard().setText(key[0])
                QToolTip.showText(event.globalPosition().toPoint(), "Address copied", self)
                return
