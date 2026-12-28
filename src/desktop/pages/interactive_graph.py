from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QMouseEvent, QResizeEvent, QTransform, QWheelEvent
from PySide6.QtWidgets import QApplication, QToolTip, QWidget

from ..exchanges import exchange_name
from .fund_flows import Share, short_address
from .graph_branch import GraphBranch
from .graph_canvas import ROOT, ROW_HEIGHT, GraphCanvas, NodeKey

MIN_ZOOM = 0.25
MAX_ZOOM = 3.0


class InteractiveGraph(GraphCanvas):
    zoom_changed = Signal(int)
    expand_requested = Signal(object)
    layout_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(300, 240)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.drag_start = None
        self.auto_fit = True
        self.min_zoom = MIN_ZOOM
        self.branches: list[GraphBranch] = []
        self.asset: str | None = ""
        self.layouts = {}
        self.layout_key = None
        self.copy_timer = QTimer(self)
        self.copy_timer.setSingleShot(True)
        self.copy_timer.timeout.connect(self.copy_address)
        self.setAccessibleName("Interactive wallet graph")

    def clear_search(self) -> None:
        self.copy_timer.stop()
        self.exchanges.clear()
        self.participant_labels.clear()
        self.layouts.clear()
        self.layout_key = None

    def set_nodes(self, sides: list[list[Share]]) -> None:
        if self.layout_key is not None:
            self.layouts[self.layout_key] = self.branches, self.center, self.targets.copy()
        self.layout_key = self.asset
        saved = self.layouts.pop(self.layout_key, None)
        self.sides = sides
        self.branches = saved[0] if saved else []
        self.reset_layout()
        if saved:
            _, self.center, self.targets = saved
            self.fit()
        self.layout_changed.emit()

    def reset_layout(self) -> None:
        self.copy_timer.stop()
        self.drag_start = None
        self.arrange(820, max(260, max(map(len, self.sides)) * ROW_HEIGHT), compact=True)
        for branch in self.branches:
            branch.attach(self)
        self.fit()

    def add_branch(self, branch: GraphBranch) -> None:
        branch.attach(self)
        self.branches.append(branch)
        if self.auto_fit:
            self.fit()
        else:
            self.update()
        self.layout_changed.emit()

    def resizeEvent(self, event: QResizeEvent) -> None:
        QWidget.resizeEvent(self, event)
        if self.auto_fit:
            self.fit()

    def fit(self) -> None:
        rects = self.node_rects()
        bounds = QRectF()
        for rect in rects.values():
            bounds = bounds.united(rect)
        if self.branches:
            bounds.adjust(-90, 0, 90, 0)
        width, height = self.width() - 24, self.height() - 24
        scale = min(1.0, width / bounds.width(), height / bounds.height())
        self.min_zoom = min(MIN_ZOOM, scale)
        self.auto_fit = True
        self.set_view(scale, QPointF(self.rect().center()) - bounds.center() * scale)

    def set_view(self, scale: float, offset: QPointF) -> None:
        self.transform = QTransform(scale, 0, 0, scale, offset.x(), offset.y())
        self.zoom_changed.emit(round(scale * 100))
        self.update()

    def zoom(self, factor: float, anchor: QPointF | None = None) -> None:
        if anchor is None:
            anchor = QPointF(self.rect().center())
        point = self.transform.inverted()[0].map(anchor)
        scale = min(MAX_ZOOM, max(self.min_zoom, self.transform.m11() * factor))
        self.auto_fit = False
        self.set_view(scale, anchor - point * scale)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if delta and self.drag_start is None:
            self.zoom(1.15 ** max(-4, min(4, delta / 120)), event.position())
        event.accept()

    def hit_test(self, position: QPointF) -> NodeKey | None:
        point = self.transform.inverted()[0].map(position)
        for key, rect in self.node_rects().items():
            if rect.contains(point):
                return key
        return None

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        QToolTip.hideText()
        self.drag_start = event.position()
        self.drag_node = self.hit_test(event.position())
        self.moved = False
        if self.drag_node is None:
            self.origin = QPointF(self.transform.dx(), self.transform.dy())
        else:
            self.origin = self.node_rects()[self.drag_node].topLeft()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.copy_timer.stop()
        self.drag_start = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        QToolTip.hideText()
        key = self.hit_test(event.position())
        if key is not None and key != ROOT and not self.transaction_target(key, event.position()):
            self.expand_requested.emit(key)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self.drag_start is None:
            key = self.hit_test(event.position())
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if key is None:
                QToolTip.hideText()
            elif self.transaction_target(key, event.position()):
                self.setCursor(Qt.CursorShape.PointingHandCursor)
                QToolTip.showText(event.globalPosition().toPoint(), "Click to view transactions", self)
            else:
                address = self.address if key == ROOT else key[0]
                label = self.participant_labels.get(address)
                entity = label.entity if label else self.exchanges.get(address)
                tip = f"{exchange_name(entity)}\n{address}" if entity else address
                if key != ROOT:
                    share = self.peers[key]
                    if key not in self.branch_flows:
                        tip += f" · {share.graph_label}"
                        if share.possible_count:
                            tip += f"\nShared transactions: {share.possible_count}"
                        if share.linked_txid:
                            tip += f"\nDirect link in {share.linked_txid}"
                    if share.sources:
                        tip += f" · {share.sources}"
                for branch in self.branches:
                    if key in branch.flows:
                        parent = short_address(branch.parent[0])
                        for side, share in branch.flows[key].items():
                            direction = "Outgoing from" if side else "Incoming to"
                            tip += f"\n{direction} {parent} · {share.graph_label}"
                if key != ROOT:
                    tip += "\nDouble-click to expand"
                tip += "\nDrag to move · Click to copy"
                QToolTip.showText(event.globalPosition().toPoint(), tip, self)
            return

        delta = event.position() - self.drag_start
        if not self.moved and delta.manhattanLength() < QApplication.startDragDistance():
            return
        self.moved = True
        self.auto_fit = False
        if self.drag_node is None:
            self.set_view(self.transform.m11(), self.origin + delta)
        else:
            self.move_node(self.drag_node, self.origin + delta / self.transform.m11())

    def move_node(self, key: tuple[str, int], target: QPointF) -> None:
        nodes = self.node_rects()
        rect = nodes.pop(key)
        for position in (target, QPointF(target.x(), rect.y()), QPointF(rect.x(), target.y())):
            candidate = rect.translated(position - rect.topLeft())
            padded = candidate.adjusted(-8, -8, 8, 8)
            if any(padded.intersects(other) for other in nodes.values()):
                continue
            if key == ROOT:
                self.center += position - rect.topLeft()
            else:
                self.targets[key] = candidate
            self.update()
            return

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self.drag_start is None or event.button() != Qt.MouseButton.LeftButton:
            return
        if not self.moved and self.drag_node is not None:
            target = self.transaction_target(self.drag_node, event.position())
            if target:
                self.copy_timer.stop()
                self.drag_start = None
                self.setCursor(Qt.CursorShape.OpenHandCursor)
                self.transaction_requested.emit(*target)
                return
            self.copy_target = self.address if self.drag_node == ROOT else self.drag_node[0]
            self.copy_position = event.globalPosition().toPoint()
            self.copy_timer.start(QApplication.doubleClickInterval())
        self.drag_start = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def copy_address(self) -> None:
        QApplication.clipboard().setText(self.copy_target)
        QToolTip.showText(self.copy_position, "Address copied", self)
