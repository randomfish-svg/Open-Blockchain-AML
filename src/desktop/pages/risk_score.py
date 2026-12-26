from PySide6.QtCore import QLineF, QPointF, Qt
from PySide6.QtGui import QColor, QConicalGradient, QPainter, QPaintEvent, QPen, QRadialGradient
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget


class RiskGauge(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(280, 158)
        self.value = 0
        self.number = QLabel(alignment=Qt.AlignCenter)
        self.number.setStyleSheet("color: #171b30; font-size: 53px; font-weight: 700;")
        caption = QLabel("out of 100", alignment=Qt.AlignCenter)
        caption.setStyleSheet("color: #70778c; font-size: 14px;")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 6)
        layout.setSpacing(0)
        layout.addStretch()
        layout.addWidget(self.number)
        layout.addWidget(caption)

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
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
            painter.setPen(QPen(gradient, 4.25, Qt.SolidLine, Qt.RoundCap))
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
            shadow.setColorAt(1, Qt.transparent)
            painter.setPen(Qt.NoPen)
            painter.setBrush(shadow)
            painter.drawEllipse(marker, 17, 18)
            painter.setBrush(Qt.white)
            painter.drawEllipse(marker, 12.5, 12.5)
            painter.setBrush(QColor("#222538"))
            painter.drawEllipse(marker, 7.5, 7.5)


class RiskScoreCard(QFrame):
    def __init__(self):
        super().__init__(objectName="card")
        self.setMaximumWidth(364)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 19)
        layout.setSpacing(0)
        title = QLabel("Risk score")
        title.setStyleSheet("color: #191c2d; font-size: 18px; font-weight: 600;")
        layout.addWidget(title)
        layout.addSpacing(20)
        self.gauge = RiskGauge()
        layout.addWidget(self.gauge, alignment=Qt.AlignHCenter)
        layout.addSpacing(8)
        self.level = QLabel()
        layout.addWidget(self.level, alignment=Qt.AlignHCenter)

        layout.addSpacing(20)
        divider = QFrame(objectName="divider")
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
        else:
            level, color, background = "Low risk", "#087754", "#e7f8f2"
            self.match.setText("No match")
        self.level.setText(f"●  {level}")
        self.level.setStyleSheet(
            f"color: {color}; background: {background}; border-radius: 14px;"
            "font-size: 14px; font-weight: 600; padding: 6px 14px;"
        )
        self.show()
