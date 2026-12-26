import ctypes
import json
import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QRect,
    QSignalBlocker,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QIcon,
    QImage,
    QPainter,
    QPen,
    QPixmap,
    QPolygon,
    QRegion,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

import model_store
from engine import LANG, process
from keys import Hook, label
from textlog import create_history, record

BASE = Path(os.getenv("LOCALAPPDATA")) / "LumaTranslate"
BASE.mkdir(exist_ok=True)
PREF = BASE / "settings.json"
log = logging.getLogger("luma")
log.setLevel(logging.INFO)
handler = RotatingFileHandler(
    BASE / "diagnostics.log", maxBytes=65536, backupCount=1, encoding="utf-8"
)
handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
log.addHandler(handler)
history = create_history(BASE / "translations.log")
STYLE = """
QWidget {font: 10.5pt "Segoe UI"; color:#eff4fa;}
QDialog, QMenu {background:#151c28;}
QFrame#panel {background:#151c28;border:1px solid #414b5b;border-radius:14px;}
QLabel {background:transparent;}
QLabel#sub {color:#b4c2d3;}
QLabel#heading {font: bold 18pt "Segoe UI";}
QPushButton, QComboBox {background:#273345;border:0;border-radius:8px;padding:8px 14px;}
QPushButton:hover, QComboBox:hover {background:#394961;}
QPushButton#primary {background:#70ead1;color:#102923;font-weight:bold;}
QPushButton#primary:hover {background:#95fbe4;}
QPushButton#flat {background:transparent;color:#c3d0e0;}
QPushButton#flat:hover {background:#2b384d;color:white;}
QComboBox::drop-down {width:0;}
QComboBox QAbstractItemView {background:#202b3a;selection-background-color:#33635f;outline:0;}
QMenu {padding:6px;border:1px solid #384457;}
QMenu::item {padding:7px 22px;border-radius:5px;}
QMenu::item:selected {background:#334254;}
"""


def logo():
    pix = QPixmap(128, 128)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor("#70ead1"))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(4, 4, 120, 120, 32, 32)
    p.setPen(QPen(QColor("#122433"), 9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    for points in [
        [(28, 53), (28, 29), (52, 29)],
        [(76, 99), (100, 99), (100, 75)],
        [(44, 84), (64, 40), (84, 84)],
        [(52, 69), (76, 69)],
    ]:
        p.drawPolyline(QPolygon([QPoint(*v) for v in points]))
    p.end()
    return pix


def button(text, slot, name=""):
    b = QPushButton(text)
    b.setObjectName(name)
    b.setCursor(Qt.PointingHandCursor)
    b.setAutoDefault(False)
    b.clicked.connect(slot)
    return b


def title(text, kind="sub"):
    label = QLabel(text)
    label.setObjectName(kind)
    return label


def horizontal(parent, *widgets):
    row = QHBoxLayout()
    for w in widgets:
        if w is None:
            row.addStretch()
        else:
            row.addWidget(w)
    parent.addLayout(row)


def languages(ctrl):
    box = QComboBox()
    for k, v in LANG.items():
        box.addItem(v + "   ▾", k)
    box.setCurrentIndex(box.findData(ctrl.target))
    box.currentIndexChanged.connect(lambda: ctrl.change(box.currentData()))
    box.setCursor(Qt.PointingHandCursor)
    return box


class Settings(QDialog):
    download_status = Signal(str, int)

    def download_model(self, model):
        button = self.download_buttons[model]
        button.setEnabled(False)
        button.setText("Загрузка…")

        def worker():
            try:
                model_store.install(
                    model, lambda n: self.download_status.emit(model, n)
                )
            except Exception as exc:
                log.error("model_download model=%s type=%s", model, type(exc).__name__)
                self.download_status.emit(model, -1)
            else:
                self.download_status.emit(model, 101)

        threading.Thread(target=worker, daemon=True).start()

    def update_download(self, model, percent):
        b = self.download_buttons[model]
        if percent == 101:
            b.setText("Установлено")
            self.mode.model().item(1).setEnabled(True)
        elif percent < 0:
            b.setText("Повторить")
            b.setEnabled(True)
        else:
            b.setText(f"{percent}%")

    def __init__(self, c):
        super().__init__()
        self.c = c
        self.setWindowTitle("Luma  •  Перевод с экрана")
        self.setFixedWidth(466)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(int(self.winId())), 3, ctypes.byref(ctypes.c_int(1)), 4
        )
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 24, 26, 24)
        v.setSpacing(10)
        pic = QLabel()
        pic.setPixmap(
            logo().scaled(44, 44, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )
        horizontal(v, pic, title(" Luma", "heading"), None, title("Перевод с экрана"))
        tip = title(
            "Нажмите горячую клавишу и выделите текст мышью.\nЧтобы закрыть перевод, нажмите Esc."
        )
        v.addWidget(tip)
        self.box = languages(c)
        horizontal(v, QLabel("Переводить на"), None, self.box)
        self.key = button(label(c.hook.keys), self.record)
        horizontal(v, QLabel("Клавиша вызова"), None, self.key)
        self.note = title("Нажмите на клавишу выше, чтобы заменить её.")
        v.addWidget(self.note)
        mode = QComboBox()
        mode.addItems(["Автоматически", "Только локально"])
        self.mode = mode
        ready = any(model_store.installed(m) for m in model_store.MODELS)
        mode.model().item(1).setEnabled(ready)
        mode.setCurrentIndex(int(c.local_only))
        mode.currentIndexChanged.connect(c.set_mode)
        horizontal(v, QLabel("Перевод"), None, mode)
        self.download_buttons = {}
        self.download_status.connect(self.update_download)
        for model, caption in [
            ("m2m", "M2M100 · 494 МБ · MIT"),
            ("nllb", "NLLB · 630 МБ · некоммерческая"),
        ]:
            ready = model_store.installed(model)
            b = button(
                "Установлено" if ready else "Скачать",
                lambda checked=False, m=model: self.download_model(m),
            )
            b.setEnabled(not ready)
            self.download_buttons[model] = b
            horizontal(v, QLabel(caption), None, b)
        info = title(
            "Автоматически — сначала Google, при сбое — установленные модели. Для работы без сети скачайте модель с Hugging Face и выберите «Только локально»."
        )
        info.setWordWrap(True)
        v.addWidget(info)
        check = QCheckBox("Сохранять оригинал и перевод в журнале")
        check.setChecked(c.log_text)
        check.toggled.connect(c.set_history)
        v.addWidget(check)
        horizontal(
            v,
            button("В трей", self.hide, "flat"),
            None,
            button("Выделить область", c.start, "primary"),
        )

    def record(self):
        self.c.hook.recording = True
        self.key.setText("Нажмите клавиши…")
        self.note.setText("Esc — отмена. Можно нажать одну клавишу.")

    def acceptKey(self, keys):
        if keys != (27,):
            self.c.hook.keys = keys
            self.c.save()
        self.key.setText(label(self.c.hook.keys))
        self.note.setText("Вызов по нажатию. Настройки сохранены.")

    def hideEvent(self, e):
        self.c.hook.recording = False
        self.key.setText(label(self.c.hook.keys))
        self.note.setText("Нажмите на клавишу выше, чтобы заменить её.")


class Overlay(QWidget):
    def __init__(self, c, screen):
        super().__init__(
            None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.c = c
        self.setScreen(screen)
        self.setGeometry(screen.geometry())
        self.snap = screen.grabWindow(0)
        self.dpr = self.snap.width() / self.width()
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)
        self.origin = None
        self.rectsel = QRect()
        self.results = []
        self.original = False
        self.bar = QFrame(self)
        self.bar.setObjectName("panel")
        self.bar.setCursor(Qt.ArrowCursor)
        row = QHBoxLayout(self.bar)
        row.setContentsMargins(13, 8, 8, 8)
        row.setSpacing(8)
        pic = QLabel()
        pic.setPixmap(
            logo().scaled(32, 32, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )
        self.src = title("Авто")
        self.box = languages(c)
        gear = button("⚙", c.settings, "flat")
        gear.setToolTip("Настройки")
        close = button("✕", c.dismiss, "flat")
        close.setToolTip("Закрыть  ·  Esc")
        for widget in (pic, self.src, title(" → "), self.box, gear, close):
            row.addWidget(widget)
        self.footer = QFrame(self)
        self.footer.setObjectName("panel")
        self.footer.setCursor(Qt.ArrowCursor)
        row = QHBoxLayout(self.footer)
        row.setContentsMargins(16, 8, 12, 8)
        self.msg = QLabel("Выделите текст мышью    ·    Esc — выход")
        self.copy = button("Копировать", self.copyText, "primary")
        self.toggle = button("Оригинал", self.switch, "flat")
        self.retry = button("Повторить", lambda: self.c.run(self), "primary")
        for w in (self.msg, self.toggle, self.copy, self.retry):
            row.addWidget(w)
        self.status(self.msg.text())

    def status(self, text, retry=False):
        self.retry.setVisible(retry)
        self.msg.setText(text)
        for w in (self.toggle, self.copy):
            w.setVisible(bool(self.results))
        for w in (self.bar, self.footer):
            w.adjustSize()
            w.move(
                (self.width() - w.width()) // 2,
                18 if w == self.bar else self.height() - w.height() - 24,
            )
            if w.geometry().intersects(self.rectsel):
                for x in (12, self.width() - w.width() - 12):
                    if not QRect(QPoint(x, w.y()), w.size()).intersects(self.rectsel):
                        w.move(x, w.y())
                        break
                else:
                    if w == self.bar:
                        w.move(w.x(), self.height() - w.height() - 90)
                    else:
                        w.move(w.x(), 85)
        self.update()

    def copyText(self):
        QApplication.clipboard().setText(
            "\n".join(b[4] if self.original else s for b, s, _ in self.results)
        )
        self.copy.setText("Скопировано")
        QTimer.singleShot(1300, self, lambda: self.copy.setText("Копировать"))

    def switch(self):
        self.original = not self.original
        self.toggle.setText("Перевод" if self.original else "Оригинал")
        self.update()

    def closeEvent(self, e):
        self.c.dismiss()
        e.accept()

    def mousePressEvent(self, e):
        if e.button() == Qt.RightButton:
            self.c.dismiss()
            return
        if e.button() != Qt.LeftButton:
            return
        self.c.cancel()
        for o in self.c.windows:
            o.results = []
            o.rectsel = QRect()
            o.src.setText("Авто")
            o.original = False
            o.toggle.setText("Оригинал")
            o.bar.hide()
            o.footer.hide()
            o.update()
        self.origin = e.position().toPoint()

    def mouseMoveEvent(self, e):
        if self.origin is not None:
            self.rectsel = (
                QRect(self.origin, e.position().toPoint())
                .normalized()
                .intersected(self.rect())
            )
            self.update()

    def mouseReleaseEvent(self, e):
        if self.origin is None:
            return
        self.mouseMoveEvent(e)
        self.origin = None
        self.bar.show()
        self.footer.show()
        if self.rectsel.width() < 10 or self.rectsel.height() < 7:
            self.rectsel = QRect()
            self.status("Выделите текст мышью    ·    Esc — выход")
            return
        self.c.run(self)

    def pixels(self):
        r = self.rectsel
        d = self.dpr
        img = self.snap.copy(
            round(r.x() * d),
            round(r.y() * d),
            round(r.width() * d),
            round(r.height() * d),
        ).toImage()
        img.setDevicePixelRatio(1)
        img = img.scaledToWidth(
            max(
                1, round(img.width() * min(2.5, 4000 / max(img.width(), img.height())))
            ),
            Qt.SmoothTransformation,
        ).convertToFormat(QImage.Format_Grayscale8)
        data = bytes(img.constBits())
        if img.bytesPerLine() != img.width():
            data = b"".join(
                data[y : y + img.width()]
                for y in range(0, len(data), img.bytesPerLine())
            )
        return data, img.width(), img.height(), img.width() / r.width()

    def paintEvent(self, event):
        p = QPainter(self)
        p.drawPixmap(0, 0, self.snap)
        p.setClipRegion(QRegion(self.rect()).subtracted(QRegion(self.rectsel)))
        p.fillRect(self.rect(), QColor(6, 12, 24, 82))
        p.setClipping(False)
        if self.rectsel.isValid():
            p.setPen(QPen(QColor("#70ead1"), 2))
            p.drawRect(self.rectsel.adjusted(-1, -1, 1, 1))
        if not self.original:
            p.setRenderHint(QPainter.Antialiasing)
            for block, s, _ in self.results:
                x, y, r, d, _, h = block
                area = (
                    QRect(round(x), round(y), round(r - x) + 1, round(d - y) + 1)
                    .translated(self.rectsel.topLeft())
                    .adjusted(-3, -2, 3, 2)
                )
                flags = Qt.AlignCenter | Qt.TextWordWrap
                font = QFont("Segoe UI")
                size = max(10, round(h * 1.14))
                while True:
                    font.setPixelSize(size)
                    bounds = QFontMetrics(font).boundingRect(area, flags, s)
                    if (
                        bounds.height() <= area.height()
                        and bounds.width() <= area.width()
                        or size <= 10
                    ):
                        break
                    size -= 1
                if bounds.height() > area.height() or bounds.width() > area.width():
                    area.setWidth(
                        min(
                            self.width() - area.x(),
                            max(
                                bounds.width(), area.width(), min(300, area.width() * 2)
                            ),
                        )
                    )
                    area.setHeight(
                        max(
                            area.height(),
                            QFontMetrics(font).boundingRect(area, flags, s).height(),
                        )
                    )
                    if area.bottom() >= self.height():
                        area.moveBottom(self.height() - 1)
                p.setBrush(QColor("#101c2c"))
                p.setPen(Qt.NoPen)
                p.drawRoundedRect(area, 3, 3)
                p.setFont(font)
                p.setPen(Qt.white)
                p.drawText(area, flags, s)
        p.end()


class Controller(QObject):
    done = Signal(int, object, str, str)
    progress = Signal(int, str)

    def __init__(self):
        super().__init__()
        try:
            pref = json.loads(PREF.read_text())
            self.target = pref["target"]
            keys = tuple(pref["keys"])
            if self.target not in LANG or not keys:
                raise ValueError()
        except Exception:
            pref = {}
            self.target, keys = "ru", (163,)
        self.windows = []
        self.active = None
        self.local_only = (
            bool(pref.get("local_only", False))
            if "pref" in locals() and isinstance(pref, dict)
            else False
        )
        self.log_text = bool(pref.get("log_text", False))
        self.job = 0
        self.stop = threading.Event()
        self.hook = Hook(keys)
        self.dialog = Settings(self)
        self.hook.recorded.connect(self.dialog.acceptKey)
        self.hook.fired.connect(self.start)
        self.hook.failed.connect(
            lambda: self.dialog.note.setText("Не удалось подключить горячую клавишу.")
        )
        self.tray = QSystemTrayIcon(QApplication.windowIcon(), self)
        self.menu = QMenu()
        self.capture = self.menu.addAction("Выделить область", self.start)
        self.menu.addAction("Настройки", self.settings)
        self.menu.addSeparator()
        self.menu.addAction("Выход", QApplication.quit)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(
            lambda reason: self.settings()
            if reason == QSystemTrayIcon.Trigger
            else None
        )
        self.tray.show()
        self.save()
        self.done.connect(self.finish)
        self.progress.connect(self.translating)
        QApplication.instance().aboutToQuit.connect(self.hook.close)
        QApplication.instance().installEventFilter(self)
        self.pending = False

    def eventFilter(self, obj, e):
        if self.windows and e.type() == QEvent.KeyPress and e.key() == Qt.Key_Escape:
            self.dismiss()
            return True
        return False

    def set_history(self, enabled):
        self.log_text = enabled
        self.save()

    def set_mode(self, index):
        self.local_only = bool(index)
        self.save()

    def save(self):
        PREF.write_text(
            json.dumps(
                dict(
                    keys=self.hook.keys,
                    target=self.target,
                    local_only=self.local_only,
                    log_text=self.log_text,
                )
            )
        )
        key = label(self.hook.keys)
        self.capture.setText("Выделить область     " + key)
        self.tray.setToolTip("Luma  •  " + key)

    def change(self, lang):
        self.target = lang
        self.save()
        for view in [self.dialog] + self.windows:
            with QSignalBlocker(view.box):
                view.box.setCurrentIndex(view.box.findData(lang))
        if self.active:
            self.run(self.active)

    def settings(self):
        self.dismiss()
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()

    def cancel(self):
        self.job += 1
        self.stop.set()
        self.active = None

    def dismiss(self):
        self.cancel()
        self.pending = False
        for o in self.windows:
            o.hide()
            o.deleteLater()
        self.windows = []

    def start(self):
        if self.windows:
            self.dismiss()
            return
        if self.pending:
            return
        self.pending = True
        delay = 400 if self.dialog.isVisible() else 70
        self.dialog.hide()
        QTimer.singleShot(delay, self.showOverlay)

    def showOverlay(self):
        if not self.pending:
            return
        self.pending = False
        self.windows = [Overlay(self, s) for s in QApplication.screens()]
        for o in self.windows:
            o.show()
        current = next(
            (o for o in self.windows if o.geometry().contains(QCursor.pos())),
            self.windows[0],
        )
        current.raise_()
        current.activateWindow()

    def run(self, o):
        self.cancel()
        self.active = o
        o.results = []
        o.original = False
        o.toggle.setText("Оригинал")
        o.status("Распознаю текст…")
        self.stop = threading.Event()
        args = (self.job, o.pixels(), self.target, self.stop, self.local_only)
        threading.Thread(target=self.worker, args=args, daemon=True).start()

    def worker(self, n, pixels, target, stop, local_only):
        providers = set()
        records = [] if self.log_text else None
        try:
            result, lang = process(
                pixels,
                target,
                stop,
                lambda msg: self.progress.emit(n, msg),
                local_only,
                providers,
                records,
            )
            log.info("job_finished blocks=%d cancelled=%s", len(result), stop.is_set())
            message = (
                (
                    "Часть текста оставлена в оригинале"
                    if "Оригинал" in providers
                    else " + ".join(sorted(providers)) + "  ·  Esc — выход"
                )
                if result
                else "Текст не найден. Выделите область крупнее."
            )
        except Exception as err:
            result, lang = [], ""
            message = "Перевод недоступен. Проверьте интернет и повторите выделение."
            if isinstance(err, RuntimeError):
                message = str(err)
            log.error(
                "job_error type=%s status=%s",
                type(err).__name__,
                getattr(err, "code", "-"),
            )
        if not stop.is_set():
            if records and self.log_text:
                record(history, n, target, records)
            self.done.emit(n, result, lang, message)

    def translating(self, n, message):
        if self.job == n:
            self.active.status(message)

    def finish(self, n, result, lang, message):
        if self.job != n:
            return
        self.active.results = result
        self.active.src.setText(LANG.get(lang, lang.upper() or "Авто"))
        self.active.status(message, retry=not result)


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    app.setWindowIcon(QIcon(logo()))
    name = "LumaTranslate-" + os.getenv("USERNAME", "local")
    client = QLocalSocket()
    client.connectToServer(name)
    if client.waitForConnected(300):
        return
    server = QLocalServer()
    server.listen(name)
    c = Controller()

    def reopen():
        sock = server.nextPendingConnection()
        if sock:
            sock.deleteLater()
        c.settings()

    server.newConnection.connect(reopen)
    c.settings()
    app.exec()


if __name__ == "__main__":
    main()
