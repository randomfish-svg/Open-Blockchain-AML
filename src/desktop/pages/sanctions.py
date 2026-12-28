from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QShowEvent
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QScrollArea, QWidget

from ...services.sanctions import SanctionsList, get_sanctions_summary
from .. import ASSETS
from ..widgets import styled_label

STYLE = """
    QScrollArea, #content { background: #f7f8fc; border: none; }
    QLabel { color: #191c2d; font-weight: 500; }
    #title { font-size: 30px; font-weight: 700; }
    #card { background: white; border: 1px solid #e4e6ee; border-radius: 16px; }
    #icon { background: #f0edff; border-radius: 12px; }
    #caption { color: #626a80; font-size: 14px; }
    #value { font-size: 26px; font-weight: 650; }
    #divider { background: #edf0f5; }
    #loaded, #empty { font-size: 13px; padding: 5px 12px; border-radius: 13px; }
    #loaded { background: #e7f8f2; color: #087754; }
    #empty { background: #f4f5f9; color: #535b71; }
    #error { color: #b33049; }
"""


def summary_card(title: str, value: str, icon_name: str) -> QFrame:
    card = QFrame()
    card.setObjectName("card")
    layout = QGridLayout(card)
    layout.setContentsMargins(22, 20, 22, 20)
    layout.setHorizontalSpacing(16)
    layout.setVerticalSpacing(3)

    icon = styled_label("icon")
    icon.setFixedSize(48, 48)
    icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
    icon.setPixmap(QIcon(str(ASSETS / icon_name)).pixmap(24, 24))
    layout.addWidget(icon, 0, 0, 2, 1)
    layout.addWidget(styled_label("caption", title), 0, 1)
    layout.addWidget(styled_label("value", value), 1, 1)
    return card


def sanctions_table(lists: list[SanctionsList]) -> QFrame:
    table = QFrame()
    table.setObjectName("card")
    layout = QGridLayout(table)
    layout.setContentsMargins(24, 0, 24, 0)
    layout.setHorizontalSpacing(20)
    layout.setVerticalSpacing(0)
    layout.setColumnStretch(0, 2)
    layout.setColumnStretch(1, 1)

    for column, title in enumerate(("Sanctions list", "Status", "Records")):
        header = styled_label("caption", title)
        header.setFixedHeight(52)
        layout.addWidget(header, 0, column, Qt.AlignmentFlag.AlignRight if column == 2 else Qt.AlignmentFlag.AlignLeft)

    for index, item in enumerate(lists, start=1):
        row = index * 2
        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFixedHeight(1)
        layout.addWidget(divider, row - 1, 0, 1, 3)

        name = QLabel(item.name)
        name.setTextFormat(Qt.TextFormat.PlainText)
        name.setWordWrap(True)
        name.setMinimumHeight(64)
        status = QLabel("Loaded" if item.records else "No records")
        status.setObjectName("loaded" if item.records else "empty")
        layout.addWidget(name, row, 0)
        layout.addWidget(status, row, 1, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(QLabel(f"{item.records:,}"), row, 2, Qt.AlignmentFlag.AlignRight)
    return table


class SanctionsPage(QScrollArea):
    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setStyleSheet(STYLE)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        content = QWidget()
        content.setObjectName("content")
        layout = QGridLayout(content)
        layout.setContentsMargins(32, 28, 32, 32)
        layout.setSpacing(20)
        layout.setColumnStretch(0, 1)
        layout.setColumnStretch(1, 1)
        layout.setRowStretch(3, 1)
        layout.addWidget(styled_label("title", "Sanctions"), 0, 0, 1, 2)

        try:
            summary = get_sanctions_summary()
        except RuntimeError as error:
            message = styled_label("error", f"{error} Check the file and reopen this tab.")
            message.setWordWrap(True)
            layout.addWidget(message, 1, 0, 1, 2)
        else:
            loaded = f"{summary.loaded_lists} of {len(summary.lists)}"
            total = f"{summary.total_records:,}"
            layout.addWidget(summary_card("Lists loaded", loaded, "list-checks.svg"), 1, 0)
            layout.addWidget(summary_card("Total records", total, "database.svg"), 1, 1)
            layout.addWidget(sanctions_table(summary.lists), 2, 0, 1, 2)

        self.setWidget(content)
