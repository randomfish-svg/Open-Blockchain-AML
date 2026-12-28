from collections.abc import Callable

from PySide6.QtCore import QCoreApplication, QThread, Signal, Slot
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

Update = Callable[[Callable[[str], None], Callable[[], bool]], None]


class UpdateThread(QThread):
    progress = Signal(str)
    failed = Signal(str)

    def __init__(self, parent: QWidget, update: Update):
        super().__init__(parent)
        self.update_data = update

    def run(self):
        try:
            self.update_data(self.progress.emit, self.isInterruptionRequested)
        except RuntimeError as error:
            if not self.isInterruptionRequested():
                self.failed.emit(str(error))


class UpdateStatus(QWidget):
    def __init__(self, parent: QWidget, update: Update, retry_text: str):
        super().__init__(parent)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setStyleSheet("color: #535b71; font-size: 13px;")
        self.retry = QPushButton(retry_text)
        self.retry.hide()
        layout = QVBoxLayout(self)
        layout.addWidget(self.message)
        layout.addWidget(self.retry)
        self.hide()

        self.worker = UpdateThread(self, update)
        self.worker.progress.connect(self.show_progress)
        self.worker.failed.connect(self.show_error)
        self.worker.finished.connect(self.finish)
        self.retry.clicked.connect(self.start)
        app = QCoreApplication.instance()
        assert app is not None
        app.aboutToQuit.connect(self.stop)
        self.start()

    @Slot()
    def start(self):
        self.retry.hide()
        self.retry.setEnabled(False)
        self.worker.start()

    @Slot(str)
    def show_progress(self, text: str):
        self.message.setText(text)
        self.show()

    @Slot(str)
    def show_error(self, text: str):
        self.show_progress(text)
        self.retry.show()

    @Slot()
    def finish(self):
        self.retry.setEnabled(True)
        if self.retry.isHidden():
            self.hide()

    @Slot()
    def stop(self):
        self.worker.requestInterruption()
        self.worker.wait()
