import sys

from PySide6.QtCore import QSize, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QFont, QFontDatabase, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..sanctions import storage
from ..services.label_sync import LabelStatus, LabelSync
from ..services.sanctions_sync import SanctionsSync
from ..services.tokens import update_tokens
from . import ASSETS
from .data_updates import UpdateStatus
from .label_sync import LabelIndicator, LabelSetup
from .pages.aml_check import AmlCheckPage
from .pages.graph_intelligence import GraphIntelligencePage
from .pages.history import HistoryPage
from .pages.sanctions import SanctionsPage
from .pages.settings import SettingsPage

STYLE = """
    #workspace { background: #f7f8fc; }
    #sidebar { background: white; border-right: 1px solid #e4e6ee; }
    #brand { color: #191c2d; font-size: 16px; font-weight: 700; }
    #sidebar QPushButton {
        text-align: left;
        padding-left: 11px;
        border: 2px solid transparent;
        border-radius: 10px;
        color: #535b71;
        font-weight: 500;
    }
    #sidebar QPushButton:hover { background: #f6f7fa; }
    #sidebar QPushButton:checked {
        color: #6745ed;
        background: #f0edff;
    }
    #sidebar QPushButton:focus:!checked { border-color: #bbaeff; }
"""


def create_sidebar(
    pages: QStackedWidget, indicator: LabelIndicator, sanctions: SanctionsSync | None,
) -> QWidget:
    sidebar = QWidget()
    sidebar.setObjectName("sidebar")
    sidebar.setFixedWidth(242)
    menu = QVBoxLayout(sidebar)
    menu.setContentsMargins(16, 0, 17, 16)
    menu.setSpacing(5)

    brand = QHBoxLayout()
    brand.setContentsMargins(9, 0, 0, 0)
    brand.setSpacing(11)
    logo = QLabel()
    logo.setPixmap(QIcon(str(ASSETS / "mark.svg")).pixmap(37, 41))
    name = QLabel(
        'Open Blockchain<br>'
        '<span style="color: #6745ed; font-size: 15px;">AML</span> '
        '<span style="color: #626a80; font-size: 12px; font-weight: 500;">by CitrusAML</span>'
    )
    name.setObjectName("brand")
    name.setFixedHeight(95)
    brand.addWidget(logo)
    brand.addWidget(name, 1)
    menu.addLayout(brand)

    aml = AmlCheckPage(sanctions)
    history = HistoryPage()
    tabs = (
        ("AML Check", "shield-check", aml),
        ("Graph Intelligence", "waypoints", GraphIntelligencePage()),
        ("History", "history", history),
        ("Sanctions", "shield-ban", SanctionsPage(sanctions)),
        ("Settings", "settings", SettingsPage()),
    )
    navigation = QButtonGroup(sidebar)
    for index, (title, icon_name, page) in enumerate(tabs):
        icon = QIcon(str(ASSETS / f"{icon_name}.svg"))
        icon.addFile(str(ASSETS / f"{icon_name}-active.svg"), QSize(), QIcon.Mode.Normal, QIcon.State.On)
        button = QPushButton(icon, title)
        button.setIconSize(QSize(28, 20))
        button.setFixedHeight(44)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setCheckable(True)
        button.setChecked(index == 0)
        navigation.addButton(button, index)
        if isinstance(page, SettingsPage):
            menu.addStretch()
            menu.addWidget(indicator)
            menu.addWidget(UpdateStatus(sidebar, update_tokens, "Retry token update"))
        menu.addWidget(button)
        pages.addWidget(page)

    navigation.idClicked.connect(pages.setCurrentIndex)

    def open_report(entry, report):
        if not aml.form_card.isEnabled():
            history.show_error("Wait for the current wallet check to finish, then open the report.")
            return
        index = pages.indexOf(aml)
        navigation.button(index).setChecked(True)
        pages.setCurrentIndex(index)
        aml.show_saved_report(entry, report)

    history.report_requested.connect(open_report)
    aml.check_finished.connect(history.check_finished)
    return sidebar


class DesktopWindow(QStackedWidget):
    labels_changed = Signal(object)

    def __init__(self, sanctions: SanctionsSync | None = None):
        super().__init__()
        self.sanctions = sanctions
        self.setWindowTitle("Open Blockchain AML")
        self.setWindowIcon(QIcon(str(ASSETS / "mark.svg")))
        self.resize(1200, 780)
        self.setStyleSheet(STYLE)
        self.setup = LabelSetup()
        self.addWidget(self.setup)
        self.workspace = QWidget()
        self.addWidget(self.workspace)
        self.indicator = LabelIndicator()
        self.sync = LabelSync(self.labels_changed.emit)
        self.labels_changed.connect(self.show_label_status)
        self.setup.retry.clicked.connect(self.sync.start)
        self.indicator.retry.clicked.connect(self.sync.start)
        app = QApplication.instance()
        assert app is not None
        app.aboutToQuit.connect(self.sync.stop)
        self.sync.start()

    @Slot(object)
    def show_label_status(self, status: LabelStatus) -> None:
        if not status.ready:
            self.setup.show_status(status)
            self.setCurrentWidget(self.setup)
            return
        if self.workspace.layout() is None:
            layout = QHBoxLayout(self.workspace)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)
            pages = QStackedWidget()
            pages.setObjectName("workspace")
            layout.addWidget(create_sidebar(pages, self.indicator, self.sanctions))
            layout.addWidget(pages, 1)
        self.setCurrentWidget(self.workspace)
        self.indicator.show_status(status)


def main() -> int:
    app = QApplication(sys.argv)
    app.aboutToQuit.connect(lambda: QThreadPool.globalInstance().waitForDone())
    QFontDatabase.addApplicationFont(str(ASSETS / "inter-latin-wght-normal.woff2"))
    font = QFont("Inter")
    font.setPixelSize(15)
    app.setFont(font)

    sanctions = SanctionsSync(storage.DATABASE_PATH)
    app.aboutToQuit.connect(sanctions.stop)
    sanctions.start()
    window = DesktopWindow(sanctions)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
