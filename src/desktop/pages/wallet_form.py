from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QStandardItemModel
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QComboBox, QListView

from ...services.first_hop import FIRST_HOP_NETWORKS
from .. import ASSETS
from ..icons import SvgIconEngine

STYLE = """
    QScrollArea, #content { background: #f7f8fc; border: none; }
    #title { color: #191c2d; font-size: 30px; font-weight: 700; }
    #card { background: white; border: 1px solid #e4e6ee; border-radius: 16px; }
    #divider { background: #e4e6ee; }
    QTabBar::tab {
        height: 53px; margin-right: 26px; border-bottom: 3px solid transparent;
        color: #626a80; font-size: 14px; font-weight: 500;
    }
    QTabBar::tab:hover { color: #6745ed; }
    QTabBar::tab:selected { color: #6745ed; border-bottom-color: #6745ed; }
    QLineEdit, QComboBox {
        background: white; color: #282d42; border: 1px solid #dce0ea;
        border-radius: 10px; padding: 0 12px; selection-background-color: #6745ed;
        selection-color: white;
    }
    QLineEdit { placeholder-text-color: #767e92; }
    QLineEdit:focus, QComboBox:focus { border-color: #9c85fc; }
    QComboBox::drop-down { border: none; width: 36px; }
    QComboBox::down-arrow { image: url("ASSETS/chevron-down.svg"); width: 17px; height: 17px; }
    QComboBox QAbstractItemView {
        background: white; color: #282d42; border: 1px solid #e4e6ee;
        selection-background-color: #f0edff; selection-color: #5535d7; padding: 5px;
    }
    QComboBox#networkPicker:hover { border-color: #bbaeff; }
    QComboBox#networkPicker QListView { outline: none; }
    QComboBox#networkPicker QListView::item {
        height: 40px; padding: 0 7px; border-radius: 7px;
    }
    QComboBox#networkPicker QListView::item:selected {
        background: #f0edff; color: #5535d7;
    }
    QComboBox#networkPicker QListView::item:disabled {
        background: white; color: #a4a9ba;
    }
    QPushButton {
        background: #6745ed; color: white; border-radius: 10px;
        font-weight: 600; border: 2px solid transparent;
    }
    QPushButton:hover { background: #5938da; }
    QPushButton:pressed { background: #4528c5; }
    QPushButton:focus { border-color: #bbaeff; }
    #message { color: #535b71; font-size: 14px; }
""".replace("ASSETS", ASSETS.as_posix())


class NetworkPicker(QComboBox):
    def __init__(self, *, include_local: bool = False):
        super().__init__()
        self.setObjectName("networkPicker")
        self.setAccessibleName("Network")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        view = QListView()
        view.setUniformItemSizes(True)
        view.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setView(view)
        self.setIconSize(QSize(22, 22))
        self.setMinimumWidth(224)
        self.setFixedHeight(46)
        names = list(FIRST_HOP_NETWORKS)
        if include_local:
            names.insert(1, "TRON")
        for name in names:
            filename = name.lower().replace(" ", "-") + ".svg"
            renderer = QSvgRenderer(str(ASSETS / "networks" / filename))
            self.addItem(QIcon(SvgIconEngine(renderer, circular=True)), name)

    def set_available_networks(self, networks: tuple[str, ...]) -> None:
        model = self.model()
        assert isinstance(model, QStandardItemModel)
        for index in range(self.count()):
            item = model.item(index)
            assert item is not None
            enabled = not networks or item.text() in networks
            item.setEnabled(enabled)
            item.setSelectable(enabled)
        if networks and self.currentText() not in networks:
            self.setCurrentText(networks[0])
        self.setToolTip(
            "This address format works on multiple networks. Choose the network to check."
            if len(networks) > 1 else ""
        )
