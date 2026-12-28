from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..services.label_sync import LabelStatus
from . import ASSETS
from .widgets import styled_label


class LabelSetup(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("labelSetup")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet("""
            #labelSetup { background: #f7f8fc; }
            #panel { background: white; border: 1px solid #e4e6ee; border-radius: 20px; }
            QLabel { color: #626a80; font-size: 15px; }
            #icon { background: #f0edff; border-radius: 16px; }
            #heading { color: #191c2d; font-size: 25px; font-weight: 700; }
            #stage { color: #535b71; font-size: 14px; font-weight: 500; }
            #percent { color: #6745ed; font-size: 14px; font-weight: 600; }
            QProgressBar { background: #efecff; border: none; border-radius: 4px; }
            QProgressBar::chunk { background: #6745ed; border-radius: 4px; }
            QPushButton { background: #6745ed; color: white; padding: 11px 22px;
                          border-radius: 10px; font-weight: 600; }
            QPushButton:hover { background: #5938da; }
        """)
        layout = QVBoxLayout(self)
        panel = QFrame()
        panel.setObjectName("panel")
        panel.setFixedWidth(480)
        layout.addWidget(panel, alignment=Qt.AlignmentFlag.AlignCenter)
        content = QVBoxLayout(panel)
        content.setContentsMargins(36, 36, 36, 36)
        content.setSpacing(16)
        icon = styled_label("icon")
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setFixedSize(60, 60)
        icon.setPixmap(QIcon(str(ASSETS / "database.svg")).pixmap(32, 32))
        content.addWidget(icon)
        self.heading = styled_label("heading")
        content.addWidget(self.heading)
        self.description = QLabel()
        self.description.setWordWrap(True)
        self.description.setTextFormat(Qt.TextFormat.PlainText)
        content.addWidget(self.description)
        content.addSpacing(6)
        row = QHBoxLayout()
        self.stage = styled_label("stage")
        self.stage.setWordWrap(True)
        self.percent = styled_label("percent")
        self.percent.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.percent.setMinimumWidth(self.percent.fontMetrics().horizontalAdvance("100%") + 6)
        row.addWidget(self.stage, 1)
        row.addWidget(self.percent)
        content.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setAccessibleName("Wallet label download")
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        content.addWidget(self.progress)
        self.retry = QPushButton("Retry download")
        self.retry.setCursor(Qt.CursorShape.PointingHandCursor)
        content.addWidget(self.retry, alignment=Qt.AlignmentFlag.AlignLeft)

    def show_status(self, status: LabelStatus) -> None:
        self.retry.setVisible(bool(status.error))
        self.progress.setVisible(status.syncing)
        self.stage.setVisible(status.syncing)
        self.percent.setVisible(status.percent is not None)
        if status.error:
            self.heading.setText("Wallet labels unavailable")
            self.description.setText(status.error)
            return
        self.heading.setText("Setting up wallet labels")
        self.description.setText(
            "Keep this window open while we download and verify the database. "
            "AML Check will open automatically when the labels are ready."
        )
        self.stage.setText(status.message)
        self.progress.setRange(0, 0 if status.percent is None else 100)
        if status.percent is not None:
            self.progress.setValue(status.percent)
            self.percent.setText(f"{status.percent}%")


class LabelIndicator(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 4)
        row = QHBoxLayout()
        row.setContentsMargins(12, 0, 0, 0)
        icon = QLabel()
        icon.setPixmap(QIcon(str(ASSETS / "sync.svg")).pixmap(18, 18))
        row.addWidget(icon)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setStyleSheet("color: #535b71; font-size: 13px;")
        row.addWidget(self.message, 1)
        layout.addLayout(row)
        self.retry = QPushButton("Retry label update")
        self.retry.setFixedHeight(34)
        self.retry.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self.retry)
        self.hide()

    def show_status(self, status: LabelStatus) -> None:
        self.setVisible(status.syncing or bool(status.error))
        self.retry.setVisible(bool(status.error))
        if status.error:
            self.message.setText("Update failed. Using installed labels.")
        elif status.percent is not None:
            self.message.setText(f"Syncing labels · {status.percent}%")
        else:
            self.message.setText(status.message)
        self.setToolTip(status.error or status.message)
