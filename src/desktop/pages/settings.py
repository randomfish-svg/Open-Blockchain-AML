from PySide6.QtCore import Qt
from PySide6.QtGui import QHideEvent, QShowEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...services.settings import (
    OPTIONAL_KEYS,
    PROVIDER_NETWORKS,
    configured_providers,
    remove_api_key,
    save_api_key,
)
from ..widgets import styled_label

STYLE = """
    QScrollArea, #content { background: #f7f8fc; border: none; }
    QLabel { color: #191c2d; }
    #title { font-size: 30px; font-weight: 700; }
    #card { background: white; border: 1px solid #e4e6ee; border-radius: 16px; }
    #provider { font-size: 18px; font-weight: 600; }
    #networks { color: #626a80; font-size: 14px; }
    #saved { color: #087754; background: #e7f8f2; border-radius: 12px;
             font-size: 13px; font-weight: 500; padding: 4px 10px; }
    QLineEdit { background: white; color: #282d42; border: 1px solid #dce0ea;
                border-radius: 10px; padding: 0 12px; placeholder-text-color: #767e92; }
    QLineEdit:focus { border-color: #9c85fc; }
    QPushButton { color: white; background: #6745ed; border: 2px solid transparent;
                  border-radius: 10px; padding: 0 18px; font-weight: 600; }
    QPushButton:hover { background: #5938da; }
    QPushButton:disabled { background: #f0edff; color: #785fc9; }
    #remove { background: transparent; color: #b33049; padding: 0 6px; font-size: 14px; }
    #remove:hover { background: #ffebee; }
    QPushButton:focus { border-color: #bbaeff; }
    #error { color: #b33049; font-size: 14px; }
"""


class ApiKeyCard(QFrame):
    def __init__(self, provider: str, networks: list[str]):
        super().__init__()
        self.setObjectName("card")
        self.provider = provider
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 22)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(12)
        header.addWidget(styled_label("provider", provider))
        self.saved = styled_label("saved", "Saved")
        header.addWidget(self.saved)
        header.addStretch()
        self.remove = QPushButton("Remove")
        self.remove.setObjectName("remove")
        self.remove.setCursor(Qt.CursorShape.PointingHandCursor)
        self.remove.clicked.connect(self.remove_key)
        header.addWidget(self.remove)
        layout.addLayout(header)

        description = " · ".join(networks).replace("-", "‑")
        if provider in OPTIONAL_KEYS:
            description += " · Optional key. Leave blank for public access with lower limits."
        chains = styled_label("networks", description)
        chains.setWordWrap(True)
        layout.addWidget(chains)
        layout.addSpacing(6)

        row = QHBoxLayout()
        row.setSpacing(12)
        self.field = QLineEdit()
        self.field.setAccessibleName(f"{provider} API key")
        self.field.setEchoMode(QLineEdit.EchoMode.Password)
        self.field.setFixedHeight(44)
        self.field.returnPressed.connect(self.save_key)
        self.save = QPushButton("Save key")
        self.save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save.setFixedHeight(44)
        self.save.setEnabled(False)
        self.save.clicked.connect(self.save_key)
        self.field.textChanged.connect(lambda text: self.save.setEnabled(bool(text.strip())))
        row.addWidget(self.field, 1)
        row.addWidget(self.save)
        layout.addLayout(row)
        self.error = styled_label("error")
        self.error.setWordWrap(True)
        self.error.hide()
        self.field.textChanged.connect(self.error.hide)
        layout.addWidget(self.error)

    def set_saved(self, saved: bool) -> None:
        self.saved.setVisible(saved)
        self.remove.setVisible(saved)
        self.field.setText("")
        self.field.setPlaceholderText("Enter new API key" if saved else "Enter API key")
        self.save.setText("Replace key" if saved else "Save key")
        self.error.hide()

    def save_key(self) -> None:
        try:
            save_api_key(self.provider, self.field.text())
        except (RuntimeError, ValueError) as error:
            self.error.setText(str(error))
            self.error.show()
        else:
            self.set_saved(True)

    def remove_key(self) -> None:
        answer = QMessageBox.question(
            self, "Remove API key", f"Remove the saved {self.provider} API key?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            remove_api_key(self.provider)
        except RuntimeError as error:
            self.error.setText(str(error))
            self.error.show()
        else:
            self.set_saved(False)


class SettingsPage(QScrollArea):
    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setStyleSheet(STYLE)
        content = QWidget()
        content.setObjectName("content")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(32, 28, 32, 32)
        layout.setSpacing(20)
        layout.addWidget(styled_label("title", "Settings"))
        self.error = styled_label("error")
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        self.cards = [ApiKeyCard(name, chains) for name, chains in PROVIDER_NETWORKS.items()]
        for card in self.cards:
            layout.addWidget(card)
        layout.addStretch()
        self.setWidget(content)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        try:
            saved = configured_providers()
        except RuntimeError as error:
            self.error.setText(str(error))
            self.error.show()
            for card in self.cards:
                card.hide()
        else:
            self.error.hide()
            for card in self.cards:
                card.set_saved(card.provider in saved)
                card.show()

    def hideEvent(self, event: QHideEvent) -> None:
        for card in self.cards:
            card.field.setText("")
        super().hideEvent(event)
