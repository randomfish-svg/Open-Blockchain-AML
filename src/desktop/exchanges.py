from functools import lru_cache
from xml.sax.saxutils import escape

from PySide6.QtGui import QIcon
from PySide6.QtSvg import QSvgRenderer

from . import ASSETS
from .icons import SvgIconEngine


NAMES = {
    "bingx": "BingX", "htx": "HTX", "kucoin": "KuCoin", "mexc": "MEXC", "okx": "OKX",
}


def exchange_name(entity: str) -> str:
    return NAMES.get(entity, entity.capitalize())


@lru_cache(maxsize=128)
def exchange_icon(entity: str) -> QIcon:
    if entity.isalnum():
        path = ASSETS / "exchanges" / f"{entity}.svg"
        if path.is_file():
            renderer = QSvgRenderer(str(path))
            if renderer.isValid():
                return QIcon(SvgIconEngine(renderer))

    initials = escape(entity[:2].upper())
    badge = f"""
        <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
            <circle cx="32" cy="32" r="32" fill="#ede9ff"/>
            <text x="32" y="42" text-anchor="middle" fill="#5535d7"
                  font-size="28" font-weight="bold">{initials}</text>
        </svg>
    """
    return QIcon(SvgIconEngine(QSvgRenderer(badge.encode())))
