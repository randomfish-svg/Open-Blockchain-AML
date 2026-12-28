from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...services.history import PAGE_SIZE, CheckEntry, get_history, get_report
from ..widgets import styled_label

STYLE = """
    QScrollArea, #content { background: #f7f8fc; border: none; }
    QLabel { color: #242a40; font-size: 14px; }
    #title { color: #191c2d; font-size: 30px; font-weight: 700; }
    #card { background: white; border: 1px solid #e4e6ee; border-radius: 16px; }
    #caption { color: #626a80; font-size: 13px; }
    #wallet { font-size: 15px; font-weight: 600; }
    #divider { background: #edf0f5; }
    #error { color: #b33049; }
    QPushButton {
        color: #6745ed; background: #f2efff; border-radius: 8px;
        padding: 8px 14px; font-size: 13px; font-weight: 600;
    }
    QPushButton:hover { background: #e8e2ff; }
    QPushButton:disabled { background: #f7f8fc; color: #9399ab; }
"""

RESULTS = {
    "direct": "Direct match",
    "first_hop": "First-hop match",
    "category": "Category risk",
    "tag": "Tag risk",
    "no_match": "No match",
    "incomplete": "Incomplete",
    "failed": "Failed",
}


class HistoryPage(QScrollArea):
    report_requested = Signal(object, object)

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet(STYLE)
        self.page = 0

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.refresh(self.page)

    def check_finished(self) -> None:
        self.page = 0
        if self.isVisible():
            self.refresh()

    def refresh(self, page: int = 0) -> None:
        self.page = page
        content = QWidget()
        content.setObjectName("content")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(32, 28, 32, 32)
        layout.setSpacing(20)
        layout.addWidget(styled_label("title", "History"))
        self.error = styled_label("error")
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)

        try:
            entries, total = get_history(page)
        except RuntimeError as error:
            self.show_error(str(error))
        else:
            card = QFrame()
            card.setObjectName("card")
            layout.addWidget(card)
            grid = QGridLayout(card)
            grid.setContentsMargins(22, 0, 22, 0)
            grid.setHorizontalSpacing(14)
            grid.setVerticalSpacing(0)
            grid.setColumnStretch(1, 1)
            if not entries:
                empty = styled_label("caption", "No checks yet. Run a wallet check to see it here.")
                empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                empty.setMinimumHeight(124)
                grid.addWidget(empty, 0, 0)
            else:
                for column, title in enumerate(("Local time", "Wallet", "Result", "Risk")):
                    label = styled_label("caption", title)
                    label.setFixedHeight(52)
                    grid.addWidget(label, 0, column)
                for index, entry in enumerate(entries, start=1):
                    self.add_row(grid, index * 2, entry)

            if total > PAGE_SIZE:
                footer = QHBoxLayout()
                start = page * PAGE_SIZE
                count = f"{start + 1}–{start + len(entries)} of {total} checks"
                footer.addWidget(styled_label("caption", count))
                footer.addStretch()
                previous = QPushButton("Previous")
                previous.setEnabled(page > 0)
                previous.clicked.connect(lambda: self.refresh(page - 1))
                footer.addWidget(previous)
                following = QPushButton("Next")
                following.setEnabled(start + len(entries) < total)
                following.clicked.connect(lambda: self.refresh(page + 1))
                footer.addWidget(following)
                layout.addLayout(footer)

        layout.addStretch()
        self.setWidget(content)
        self.verticalScrollBar().setValue(0)

    def add_row(self, grid: QGridLayout, row: int, entry: CheckEntry) -> None:
        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFixedHeight(1)
        grid.addWidget(divider, row - 1, 0, 1, 5)
        date = styled_label("caption", entry.checked_at.astimezone().strftime("%Y-%m-%d\n%H:%M:%S"))
        date.setFixedHeight(68)
        grid.addWidget(date, row, 0)
        identity = QVBoxLayout()
        identity.setSpacing(3)
        wallet = styled_label("wallet", f"{entry.address[:7]}…{entry.address[-5:]}")
        wallet.setToolTip(entry.address)
        identity.addWidget(wallet)
        identity.addWidget(styled_label("caption", entry.network))
        grid.addLayout(identity, row, 1, Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(QLabel(RESULTS[entry.status]), row, 2)

        risk = QLabel(str(entry.score) if entry.score is not None else "—")
        if entry.score is None or 0 < entry.score < 100:
            color, background = "#99610b", "#fff4d9"
        elif entry.score == 100:
            color, background = "#c52e49", "#ffebee"
        else:
            color, background = "#087754", "#e7f8f2"
        risk.setStyleSheet(
            f"color: {color}; background: {background}; font-weight: 600;"
            "border-radius: 12px; padding: 4px 11px;"
        )
        grid.addWidget(risk, row, 3, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if entry.status != "failed":
            view = QPushButton("View")
            view.setCursor(Qt.CursorShape.PointingHandCursor)
            view.clicked.connect(lambda: self.open_report(entry))
            grid.addWidget(view, row, 4)

    def open_report(self, entry: CheckEntry) -> None:
        try:
            report = get_report(entry)
        except RuntimeError as error:
            self.show_error(str(error))
        else:
            self.report_requested.emit(entry, report)

    def show_error(self, message: str) -> None:
        self.error.setText(message)
        self.error.show()
        self.verticalScrollBar().setValue(0)
