from PySide6.QtWidgets import QLabel


def styled_label(name: str, text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName(name)
    return label
