from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QIconEngine, QPainter, QPainterPath, QPixmap
from PySide6.QtSvg import QSvgRenderer


class SvgIconEngine(QIconEngine):
    def __init__(self, renderer: QSvgRenderer, *, circular: bool = False):
        super().__init__()
        self.circular = circular
        self.renderer = renderer
        self.renderer.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)

    def clone(self) -> "SvgIconEngine":
        return SvgIconEngine(self.renderer, circular=self.circular)

    def paint(self, painter: QPainter, rect: QRect, mode: QIcon.Mode, state: QIcon.State) -> None:
        painter.save()
        if mode == QIcon.Mode.Disabled:
            painter.setOpacity(painter.opacity() * 0.35)
        if self.circular:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            mask = QPainterPath()
            mask.addEllipse(QRectF(rect))
            painter.setClipPath(mask, Qt.ClipOperation.IntersectClip)
        self.renderer.render(painter, QRectF(rect))
        painter.restore()

    def pixmap(self, size: QSize, mode: QIcon.Mode, state: QIcon.State) -> QPixmap:
        image = QPixmap(size)
        image.fill(Qt.GlobalColor.transparent)
        with QPainter(image) as painter:
            self.paint(painter, image.rect(), mode, state)
        return image
