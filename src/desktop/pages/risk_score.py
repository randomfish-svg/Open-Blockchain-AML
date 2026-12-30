from PySide6.QtCore import QLineF, QPointF, Qt
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QPainter,
    QPaintEvent,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ...core.first_hop import TagMatch, WalletReport
from ..exchanges import exchange_name


def describe_counterparties(report: WalletReport) -> list[str]:
    groups = {}
    for match in report.counterparty_labels.values():
        if isinstance(match, TagMatch):
            reason = ", ".join(sorted(tag for tag, score in match.tags.items() if score == match.risk_score))
        else:
            reason = match.category
        name = f"{exchange_name(match.entity)} ({reason.replace('_', ' ')})"
        if match.incoming:
            groups.setdefault((match.risk_score, "Incoming"), []).append(name)
        if match.outgoing:
            groups.setdefault((match.risk_score, "Outgoing"), []).append(name)

    notes = []
    for (score, direction), peers in sorted(groups.items(), reverse=True):
        names = ", ".join(sorted(set(peers)))
        unit = "counterparty" if len(peers) == 1 else "counterparties"
        notes.append(f"{direction} · Risk {score} · {len(peers)} {unit} · {names}")
    return notes


def describe_risk(report: WalletReport, *, compact: bool = False) -> tuple[str, list[str]]:
    notes = []
    scope = "Wallet + first hop" if report.history_checked else "Direct check"
    if report.nbctf_orders:
        notes.append(f"NBCTF orders · {', '.join(report.nbctf_orders)} · Review only, no score impact")
    if report.labels_error:
        notes.append(report.labels_error)
    if report.sanctions_note:
        notes.append(report.sanctions_note)
    if report.direct_sources:
        scope = "Direct sanctions"
        names = ", ".join(sorted(report.direct_sources))
        notes.append(f"Wallet listed by {names}. No history requested.")
    elif report.history_note and not compact:
        notes.append(f"{report.history_provider} · {report.history_note}")
    elif not report.limitations:
        if not report.history_checked:
            notes.append("Direct address check only. First-hop data is unavailable for this network.")
        elif not report.assets:
            source = report.history_provider or "The indexer"
            notes.append(f"{source} returned no incoming or outgoing transfers with a positive value.")

    if report.wallet_label and report.category_risk_score:
        category = report.wallet_label.category.replace("_", " ").capitalize()
        if not compact:
            notes.append(f"Wallet category · {category} · Risk {report.category_risk_score}/100")
        if report.status == "category":
            scope = category
    if report.wallet_label and report.wallet_label.tags:
        for tag, score in sorted(report.wallet_label.tags.items()):
            risk = f"Risk {score}/100" if score is not None else "Unscored"
            notes.append(f"Wallet tag · {tag.replace('_', ' ')} · {risk}")
        if report.status == "tag":
            scope = "Wallet tag"
    if report.matches:
        scope = "First-hop sanctions"
        names = ", ".join(sorted(set().union(*report.matches.values())))
        notes.append(f"Sanctioned counterparties ({len(report.matches)}) · {names}")
    elif report.status == "first_hop":
        scope = "First-hop risk"
    if compact and report.score is None and report.limitations:
        notes.append("Incomplete check. Hover over the risk score for details.")
    if not compact:
        notes.extend(describe_counterparties(report))
        notes.extend(report.limitations)
    return scope, notes


class RiskGauge(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(280, 158)
        self.value: int | None = 0
        self.number = QLabel()
        self.number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.number.setStyleSheet("color: #171b30; font-size: 53px; font-weight: 700;")
        caption = QLabel("out of 100")
        caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        caption.setStyleSheet("color: #70778c; font-size: 14px;")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 6)
        layout.setSpacing(0)
        layout.addStretch()
        layout.addWidget(self.number)
        layout.addWidget(caption)

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.translate(self.width() / 2, 140)
            gradient = QConicalGradient(0, 0, 0)
            gradient.setColorAt(0, QColor("#ef475d"))
            gradient.setColorAt(0.10, QColor("#ff7047"))
            gradient.setColorAt(0.20, QColor("#ffb332"))
            gradient.setColorAt(0.27, QColor("#f5d147"))
            gradient.setColorAt(0.38, QColor("#84d568"))
            gradient.setColorAt(0.46, QColor("#2dc791"))
            gradient.setColorAt(0.50, QColor("#1dc290"))
            gradient.setColorAt(1, QColor("#ef475d"))
            painter.setPen(QPen(gradient, 4.25, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for index in range(54):
                angle = 180 * (1 - index / 53)
                inner = QLineF.fromPolar(105, angle).p2()
                outer = QLineF.fromPolar(132, angle).p2()
                painter.drawLine(inner, outer)

            if self.value is None:
                return
            marker = QLineF.fromPolar(119, 180 * (1 - self.value / 100)).p2()
            shadow = QRadialGradient(marker + QPointF(0, 1), 17)
            shadow.setColorAt(0.6, QColor(49, 44, 74, 80))
            shadow.setColorAt(1, Qt.GlobalColor.transparent)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(shadow)
            painter.drawEllipse(marker, 17, 18)
            painter.setBrush(Qt.GlobalColor.white)
            painter.drawEllipse(marker, 12.5, 12.5)
            painter.setBrush(QColor("#222538"))
            painter.drawEllipse(marker, 7.5, 7.5)


class RiskScoreCard(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("card")
        self.setMaximumWidth(364)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 19)
        layout.setSpacing(0)
        title = QLabel("Risk score")
        title.setStyleSheet("color: #191c2d; font-size: 18px; font-weight: 600;")
        layout.addWidget(title)
        layout.addSpacing(20)
        self.gauge = RiskGauge()
        layout.addWidget(self.gauge, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(8)
        self.level = QLabel()
        layout.addWidget(self.level, alignment=Qt.AlignmentFlag.AlignHCenter)

        layout.addSpacing(20)
        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFixedHeight(1)
        layout.addWidget(divider)
        layout.addSpacing(16)
        details = QHBoxLayout()
        self.source = QLabel()
        self.source.setStyleSheet("color: #626a80; font-size: 14px;")
        self.match = QLabel()
        self.match.setStyleSheet("color: #191c2d; font-size: 14px; font-weight: 600;")
        details.addWidget(self.source)
        details.addStretch()
        details.addWidget(self.match)
        layout.addLayout(details)

    def show_score(self, score: int | None, scope: str) -> None:
        self.source.setText(scope)
        self.gauge.value = score
        self.gauge.number.setText(str(score) if score is not None else "—")
        self.gauge.update()
        if score == 100:
            level, color, background = "High risk", "#c52e49", "#ffebee"
            self.match.setText("Match found")
        elif score is None:
            level, color, background = "Incomplete", "#99610b", "#fff4d9"
            self.match.setText("Partial data")
        elif score > 0:
            level, color, background = "Risk detected", "#99610b", "#fff4d9"
            self.match.setText("Match found")
        else:
            level, color, background = "Low risk", "#087754", "#e7f8f2"
            self.match.setText("No match")
        self.level.setText(f"●  {level}")
        self.level.setStyleSheet(
            f"color: {color}; background: {background}; border-radius: 14px;"
            "font-size: 14px; font-weight: 600; padding: 6px 14px;"
        )
        self.show()
