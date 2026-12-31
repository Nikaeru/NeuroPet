"""Russian desktop control room. UI emits intents; application owns all effects."""

from __future__ import annotations

import html
import os
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QIcon, QPainter, QPen, QTextCursor
from PySide6.QtMultimedia import QMediaDevices
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from . import __version__, addon
from .activities import MENU
from .behavior import STYLES, Mind
from .desktop import ACCENT, PALE, robot
from .media import audio_id, screen_id, wayland
from .outings import WINDOW_MENU
from .replies import PLAY_MENU
from .state import NAMES, VISION_EDGES, VISION_TIMEOUT_RANGE, Settings, normalize

CSS = """
QWidget {font-family:"Segoe UI","DejaVu Sans"; font-size:14px; color:#25334a;}
#root,#pages,#body {background:#f6f7fb;}
QLabel {background:transparent;}
#side {background:#19243a;}
#side QLabel {color:#dae2f4;}
#side #brand {font-size:23px;font-weight:700;color:white;}
#side #kicker {color:#74e9c9;font-weight:600;letter-spacing:1px;font-size:11px;}
#side #sub {color:#afbdd6;font-size:12px;}
#side QPushButton {border:none;background:transparent;color:#c1cde3;text-align:left;padding:10px 12px;}
#side QPushButton:hover {background:#253654;color:white;}
#side QPushButton:checked {background:#364968;color:white;font-weight:600;}
#side QPushButton#mood {font-size:13px;padding:5px 10px;}
#feelings {background:white;border:1px solid #dfe5f1;border-radius:12px;}
#heading {font-weight:700;font-size:25px;}
#section {font-weight:650;font-size:17px;color:#213452;margin-top:8px;}
#sub {color:#616f86;font-size:13px;}
#status {background:#e4eaf5;padding:8px 12px;border-radius:9px;color:#425475;font-size:12px;}
#dot {color:#146a61;background:#d9f6ee;border-radius:11px;padding:5px 11px;font-size:12px;font-weight:600;}
#foot {background:#f6f7fb;border-top:1px solid #e1e6f0;}
QPushButton {background:white;border:1px solid #d5dcea;border-radius:9px;padding:8px 13px;font-weight:550;}
QPushButton:hover {background:#eff3ff;border-color:#abbaef;}
QPushButton:pressed,QPushButton:checked {background:#e4eaff;color:#314eaf;}
QPushButton:disabled {color:#98a3b8;}
QPushButton#primary {background:#3556c5;color:white;border:1px solid #3556c5;font-weight:600;}
QPushButton#primary:hover {background:#2544ac;}
QPushButton#pause {background:#ffdfb4;color:#743813;border:1px solid #efb76b;}
QComboBox,QLineEdit,QSpinBox,QPlainTextEdit,QListWidget,QTextBrowser {background:white;border:1px solid #d8dfeb;selection-background-color:#4c65bd;padding:7px;border-radius:8px;}
QComboBox:focus,QLineEdit:focus,QPlainTextEdit:focus {border:1px solid #526bd7;}
QComboBox,QSpinBox,QLineEdit {min-height:21px;}
QComboBox::drop-down {width:27px;border:none;}
QComboBox QAbstractItemView {background:white;selection-background-color:#dbe5ff;selection-color:#1d3656;}
QCheckBox {spacing:8px;padding:4px;}
QCheckBox::indicator {width:17px;height:17px;}
QListWidget::item {padding:10px;border-bottom:1px solid #eef0f6;}
QListWidget::item:selected {background:#e8edff;color:#223666;}
QTextBrowser {padding:14px;border-radius:16px;}
QToolTip {color:#fff;background:#233049;}
QScrollArea {border:0;background:transparent;}
QScrollBar:vertical {width:10px;background:transparent;}
QScrollBar::handle:vertical {background:#c9d1e0;border-radius:4px;min-height:28px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
"""


def label(text, name="sub", wrap=True):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setWordWrap(wrap)
    w.setObjectName(name)
    return w


def button(text, slot=None, kind=""):
    b = QPushButton(text)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setObjectName(kind)
    if slot:
        b.clicked.connect(slot)
    return b


def row(*widgets):
    box = QWidget()
    layout = QHBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    for w in widgets:
        if w is None:
            layout.addStretch()
        else:
            layout.addWidget(w)
    return box


class DropDown(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor("#5c708e"), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        x, y = self.width() - 15, self.height() // 2
        p.drawLine(x - 4, y - 2, x, y + 2)
        p.drawLine(x, y + 2, x + 4, y - 2)
        p.end()


def combo(options):
    box = DropDown()
    box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(8)
    box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    for k, v in options.items():
        box.addItem(v, k)
    return box


TITLES = ["Диалоги", "Персонажи", "Модели", "Голоса", "Память", "Зрение", "Диагностика"]


class AreaPicker(QDialog):
    """Transparent drag surface on one display. Selecting an area never captures it."""

    def __init__(self, screen):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setScreen(screen)
        self.setGeometry(screen.geometry())
        QGuiApplication.instance().screenRemoved.connect(self.reject)
        self.anchor = None
        self.selection = QRect()
        self.hint = "Выделите область мышью    ·    Esc отменяет выбор"

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.reject()
        elif event.button() == Qt.MouseButton.LeftButton:
            self.anchor = event.position().toPoint()
            self.selection = QRect()
            self.update()

    def mouseMoveEvent(self, event):
        if self.anchor is not None:
            point = event.position().toPoint()
            x, right = sorted((self.anchor.x(), point.x()))
            y, bottom = sorted((self.anchor.y(), point.y()))
            self.selection = QRect(x, y, right - x + 1, bottom - y + 1).intersected(self.rect())
            self.update()

    def mouseReleaseEvent(self, event):
        if self.anchor is None or event.button() != Qt.MouseButton.LeftButton:
            return
        self.mouseMoveEvent(event)
        self.anchor = None
        if self.selection.width() >= 96 and self.selection.height() >= 72:
            self.accept()
        else:
            self.hint = "Выделите область от 96 × 72    ·    Esc для отмены"
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(12, 21, 40, 130))
        if not self.selection.isEmpty():
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            p.fillRect(self.selection, QColor(0, 0, 0, 1))
            p.setPen(QPen(QColor("#70f8d3"), 3))
            p.drawRect(self.selection.adjusted(1, 1, -1, -1))
        text = self.hint if self.anchor is None else f"{self.selection.width()} × {self.selection.height()}"
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#19243a"))
        box = QRect((self.width() - 470) // 2, 25, 470, 40)
        p.drawRoundedRect(box, 10, 10)
        p.setPen(QColor("white"))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        p.end()


class Panel(QWidget):
    submit = Signal(str, str)
    saved = Signal()
    probe = Signal(str)
    try_voice = Signal(str, str)
    toggle_vision = Signal()
    sample = Signal()
    select_area = Signal()
    test_vision = Signal()
    clear_memory = Signal()
    edit_memory = Signal(int)
    remove_memory = Signal(int)
    exit_requested = Signal()
    hold = Signal(bool)
    clear_chat = Signal()
    key_change = Signal(str)
    import_pack = Signal()
    import_voice = Signal(str)
    pet = Signal(str)
    reset_bonds = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("root")
        self.setWindowTitle(f"NeuroPet {__version__}")
        self.setWindowIcon(QIcon(robot("neuro")))
        self.setStyleSheet(CSS)
        self.resize(960, 720)
        self.setMinimumSize(780, 570)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        side = QFrame(objectName="side")
        side.setFixedWidth(193)
        left = QVBoxLayout(side)
        left.setContentsMargins(16, 26, 16, 20)
        left.setSpacing(5)
        left.addWidget(label("  NeuroPet", "brand", False))
        left.addWidget(label("   NEURO   +   EVIL", "kicker"))
        left.addSpacing(25)
        self.tabs = QButtonGroup(self)
        self.stack = QStackedWidget(objectName="pages")
        for i, name in enumerate(TITLES):
            b = button(name)
            b.setCheckable(True)
            self.tabs.addButton(b, i)
            left.addWidget(b)
        left.addStretch()
        self.vbadge = button("●  Экран   /   пауза", self.toggle_vision.emit)
        self.vbadge.setStyleSheet("#side QPushButton {color:#ffc480;background:#44382f;font-size:13px;}")
        self.vbadge.hide()
        left.addWidget(self.vbadge)
        self.state_labels = {}
        for who, name in NAMES.items():
            b = button(name, lambda _, k=who: self.open_chat(k), "mood")
            b.setIcon(QIcon(robot(who)))
            b.setIconSize(QSize(32, 32))
            self.state_labels[who] = b
            left.addWidget(b)
        left.addSpacing(8)
        left.addWidget(button("Выйти", self.exit_requested.emit))
        layout.addWidget(side)
        right = QWidget()
        column = QVBoxLayout(right)
        column.setContentsMargins(26, 23, 26, 18)
        column.setSpacing(14)
        self.header = label(TITLES[0], "heading", False)
        self.connection = label("Автономно", "dot", False)
        column.addWidget(row(self.header, None, self.connection))
        column.addWidget(self.stack, 1)
        self.status = label("Готово", "status")
        self.apply = button("Применить", self.saved.emit, "primary")
        self.status.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        column.addWidget(row(self.status, self.apply))
        layout.addWidget(right, 1)
        self.controls = {}
        self.keys = {}
        self.forms = {}
        self.build_chat()
        self.build_pets()
        self.build_models()
        self.build_sound()
        self.build_memory()
        self.build_vision()
        self.build_stats()
        self.tabs.idClicked.connect(self.select)
        self.select(0)
        self.allow_close = False
        self.closing = False

    def select(self, i):
        self.tabs.button(i).setChecked(True)
        self.header.setText(TITLES[i])
        self.stack.setCurrentIndex(i)
        self.apply.setVisible(i in (1, 2, 3, 4, 5))

    def open_chat(self, who="both"):
        self.select(0)
        self.target.setCurrentIndex(max(0, self.target.findData(who)))
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.entry.setFocus()

    def build_chat(self):
        page = QWidget()
        body = QVBoxLayout(page)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)
        self.target = combo({"both": "Обе сестры", **NAMES})
        self.target.setFixedWidth(135)
        self.stop = button("Прервать")
        self.hush = button("Тишина")
        self.hush.setCheckable(True)
        self.turn_info = label("", "sub", False)
        self.turn_info.setMinimumWidth(0)
        self.turn_info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.turn_info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.addWidget(
            row(self.target, self.turn_info, self.hush, self.stop, button("Очистить", self.clear_chat.emit))
        )
        self.chat = QTextBrowser()
        self.chat.setOpenLinks(False)
        self.chat.document().setMaximumBlockCount(280)
        body.addWidget(self.chat, 1)
        self.partial = label("", "sub")
        self.partial.hide()
        body.addWidget(self.partial)
        self.entry = QLineEdit(placeholderText="Напишите сообщение…")
        self.entry.setMaxLength(1800)
        self.entry.returnPressed.connect(self.send)
        self.discuss = button("Поговорите вдвоём", self.start_discussion)
        self.discuss.setToolTip("Напишите тему в поле сообщения, чтобы обсудить её вместе")
        self.entry.textChanged.connect(
            lambda text: self.discuss.setText("Обсудить тему" if text.strip() else "Поговорите вдвоём")
        )
        self.mic = button("Микрофон")
        self.mic.setToolTip("Удерживайте для локального распознавания речи")
        self.mic.pressed.connect(lambda: self.hold.emit(True))
        self.mic.released.connect(lambda: self.hold.emit(False))
        body.addWidget(row(self.entry, self.mic, button("Отправить", self.send, "primary")))
        self.discussion_style = combo({"auto": "По настроению", **STYLES})
        self.discussion_style.setFixedWidth(162)
        self.discussion_style.setToolTip("Как сёстрам вести разговор по вашей команде")
        quick = button("Команды")
        menu = QMenu(quick)
        windows = menu.addMenu("Жизнь на окнах")
        for text in WINDOW_MENU:
            windows.addAction(text, lambda _=False, t=text: self.submit.emit(t, "both"))
        games = menu.addMenu("Игры с сёстрами")
        for text in PLAY_MENU:
            games.addAction(text, lambda _=False, t=text: self.submit.emit(t, "both"))
        menu.addSeparator()
        for text in MENU:
            menu.addAction(text, lambda _=False, t=text: self.submit.emit(t, "both"))
        menu.addSeparator()
        for text, who in (
            ("Neuro, прыгни", "neuro"),
            ("Evil, привет", "evil"),
            ("Девочки, помашите", "both"),
            ("Девочки, подмигните", "both"),
        ):
            menu.addAction(text, lambda _=False, t=text, k=who: self.submit.emit(t, k))
        quick.setMenu(menu)
        self.pause_pair = button("Пауза")
        self.pause_pair.setCheckable(True)
        self.pause_pair.setToolTip("Остановить голос, движение и инициативу обеих сестёр")
        body.addWidget(row(self.discussion_style, self.discuss, None, self.pause_pair, quick))
        self.stack.addWidget(page)

    def start_discussion(self):
        topic = self.entry.text().strip()
        self.entry.clear()
        self.target.setCurrentIndex(self.target.findData("both"))
        self.submit.emit("Обсудите " + topic if topic else "Поговорите", "both")

    def send(self):
        text = self.entry.text().strip()
        if text:
            self.entry.clear()
            self.submit.emit(text, self.target.currentData())

    def message(self, who, text, en="", scope="both"):
        name = NAMES.get(who, "Вы" if who == "user" else "NeuroPet")
        if who == "user" and scope in NAMES:
            name += " → " + NAMES[scope]
        color = ACCENT.get(who, "#3857bd" if who == "user" else "#6c788d")
        stamp = datetime.now().strftime("%H:%M")
        subtitle = f'<br><span style="font-size:13px;color:#747f94">{html.escape(en)}</span>' if en else ""
        self.chat.append(
            f'<p style="margin-top:7px;margin-bottom:12px;line-height:135%">'
            f'<b style="color:{color}">{name}</b> &nbsp; <span style="font-size:11px;color:#8c97a9">{stamp}</span><br>'
            f'<span style="font-size:15px">{html.escape(text)}</span>{subtitle}</p>'
        )
        self.chat.moveCursor(QTextCursor.MoveOperation.End)

    def form(self):
        wrap = QScrollArea()
        wrap.setWidgetResizable(True)
        page = QWidget(objectName="body")
        form = QFormLayout(page)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setContentsMargins(0, 2, 13, 16)
        form.setHorizontalSpacing(19)
        form.setVerticalSpacing(12)
        wrap.setWidget(page)
        self.stack.addWidget(wrap)
        return form

    def section(self, f, title, description=""):
        f.addRow(label(title, "section"))
        if description:
            f.addRow(label(description))

    def add(self, f, key, title, w=None):
        w = w or QLineEdit()
        self.controls[key] = w
        if title:
            f.addRow(title, w)
        else:
            f.addRow(w)
        return w

    def spin(self, f, key, title, low, high, suffix=""):
        w = QSpinBox()
        w.setRange(low, high)
        w.setSuffix(suffix)
        return self.add(f, key, title, w)

    def path(self, f, key, title, file=False):
        w = QLineEdit()
        self.controls[key] = w

        def choose():
            path = (
                QFileDialog.getOpenFileName(self, title)[0]
                if file
                else QFileDialog.getExistingDirectory(self, title)
            )
            if path:
                w.setText(path)

        f.addRow(title, row(w, button("Обзор…", choose)))

    def build_pets(self):
        f = self.form()
        self.section(f, "Настроение и отношения")
        self.feelings = {}
        self.meters = {}
        cards = []
        for who, name in NAMES.items():
            card = QFrame(objectName="feelings")
            layout = QVBoxLayout(card)
            layout.setContentsMargins(15, 13, 15, 13)
            layout.setSpacing(9)
            title = label(name, "", False)
            title.setStyleSheet(f"font-size:16px;font-weight:700;color:{ACCENT[who]}")
            self.feelings[who] = label("", "sub", False)
            layout.addWidget(row(title, None, self.feelings[who]))
            for key, text in (("energy", "Энергия"), ("affinity", "К вам"), ("sister", "К сестре")):
                caption = label(text, "sub", False)
                caption.setFixedWidth(65)
                gauge = QProgressBar()
                gauge.setTextVisible(False)
                gauge.setFixedHeight(7)
                gauge.setStyleSheet(
                    f"QProgressBar {{border:0;border-radius:3px;background:{PALE[who]};}}"
                    f"QProgressBar::chunk {{border-radius:3px;background:{ACCENT[who]};}}"
                )
                value = label("", "sub", False)
                value.setFixedWidth(26)
                value.setAlignment(Qt.AlignmentFlag.AlignRight)
                self.meters[who, key] = (gauge, value)
                layout.addWidget(row(caption, gauge, value))
            layout.addWidget(button("Погладить", lambda _, k=who: self.pet.emit(k)))
            cards.append(card)
        f.addRow(row(*cards))
        self.bond_info = label("")
        self.reset_relations = button("Сбросить отношения", self.reset_bonds.emit)
        f.addRow(row(self.bond_info, self.reset_relations))
        self.section(
            f,
            "Пакет NeuroPet",
            "Выберите распакованную папку с img, conf и voice. Без неё появятся два маленьких робота.",
        )
        self.path(f, "pack", "Папка ресурсов")
        self.pack_info = label("")
        f.addRow(self.pack_info)
        self.spin(f, "scale", "Размер", 50, 200, " %")
        self.add(f, "", "", button("Вернуть питомцев на экран", self.import_pack.emit))
        self.section(f, "Поведение")
        self.add(
            f,
            "mode",
            "Режим",
            combo(
                {
                    "normal": "Обычный",
                    "work": "Работа · по команде",
                    "game": "Игра · скрыть питомцев",
                    "silent": "Тишина · только текст",
                }
            ),
        )
        self.section(f, "Жизнь на рабочем столе")
        self.add(f, "windows", "", QCheckBox("Площадки на окнах всех мониторов"))
        self.add(f, "window_jumps", "", QCheckBox("Прыгать между окнами"))
        f.addRow(
            label(
                "В Windows сёстры видят расположение окон без заголовков и снимков экрана. Перетащите фигурку, если она мешает."
            )
        )
        self.spin(f, "solo_min", "Личная пауза от", 1, 3600, " с")
        self.spin(f, "solo_max", "Личная пауза до", 1, 3600, " с")
        self.section(f, "Совместные действия")
        self.spin(f, "interval_min", "Общая пауза от", 20, 3600, " с")
        self.spin(f, "interval_max", "Общая пауза до", 20, 3600, " с")
        self.add(f, "invitations", "", QCheckBox("Приглашать друг друга и обсуждать выбор"))
        self.add(f, "activities", "", QCheckBox("Прогулки, игры и жесты"))
        self.add(f, "cross_screens", "", QCheckBox("Переходить на соседний монитор"))
        self.add(f, "climbing", "", QCheckBox("Лазать по стенам и потолку"))
        self.add(f, "activity_voice", "", QCheckBox("Озвучивать совместные действия"))
        f.addRow(
            label(
                "У каждой сестры своё расписание. Общая сцена или разговор начнутся, когда обе свободны. В режиме «Работа» используйте «Команды» в чате."
            )
        )
        self.section(f, "Игры и прикосновения")
        self.add(f, "cursor_reactions", "", QCheckBox("Замечать курсор поблизости"))
        self.add(f, "interaction_talk", "", QCheckBox("Комментировать прикосновения и игры"))
        self.add(f, "sister_reactions", "", QCheckBox("Вторая сестра реагирует и делится печеньем"))
        f.addRow(
            label(
                "Откройте «Команды» → «Игры с сёстрами». В погоне у сестёр 20 секунд. Печенье можно бросить или передать в руки. Положение мыши обрабатывается локально без снимков экрана."
            )
        )
        self.section(f, "Разговоры")
        self.add(f, "pair_replies", "", QCheckBox("Обе сестры отвечают на общее сообщение"))
        f.addRow(
            label(
                "В обычном режиме с локальной моделью вторая сестра добавит свою реплику. Обратитесь к одной по имени для личной беседы."
            )
        )
        self.add(
            f,
            "profile",
            "Производительность",
            combo(
                {
                    "eco": "Экономичный · 30 FPS",
                    "balanced": "Сбалансированный · 60 FPS",
                    "quality": "Качество · 60 FPS",
                }
            ),
        )
        self.add(f, "startup", "", QCheckBox("Запускать при входе в систему"))
        for who in NAMES:
            self.section(f, "Характер " + NAMES[who])
            w = QPlainTextEdit()
            w.setFixedHeight(106)
            self.add(f, "personas." + who, "", w)

    def show_minds(self, minds: dict[str, Mind], asleep: set[str], remember: bool) -> None:
        for who, mind in minds.items():
            feeling = "Спит" if who in asleep else mind.feeling
            self.feelings[who].setText(feeling)
            self.state_labels[who].setText(f"{NAMES[who]}\n{feeling}")
            self.state_labels[who].setToolTip(mind.describe())
            for key in ("energy", "affinity", "sister"):
                meter, label_value = self.meters[who, key]
                value = round(getattr(mind, key))
                if meter.value() != value:
                    meter.setValue(value)
                    label_value.setText(str(value))
        self.bond_info.setText(
            "Близость к вам и к сестре сохраняется. Настроение меняется в течение сеанса."
            if remember
            else "Память выключена. Изменения отношений действуют до конца сеанса."
        )

    def model_fields(self, f, prefix):
        self.add(f, prefix + "_url", "Адрес API")
        models = combo({})
        models.setEditable(True)
        models.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        models.setPlaceholderText("Выберите или введите имя модели")
        self.controls[prefix + "_model"] = models
        f.addRow("Модель", row(models, button("Проверить и найти", lambda: self.probe.emit(prefix))))

    def build_models(self):
        f = self.form()
        self.section(
            f,
            "Локальный чат",
            "Запустите сервер с OpenAI-совместимым API. Без модели доступны заготовленные реплики. Приложение само не загружает модель чата.",
        )
        self.model_fields(f, "local")
        self.section(
            f,
            "Облачный чат",
            "При включении текст разговоров с персонажами уходит поставщику. Локальные воспоминания, наблюдения и аудио исключены. Смена сервера начинает новый контекст.",
        )
        self.add(f, "cloud", "", QCheckBox("Я выбираю облачный API для чата"))
        self.model_fields(f, "cloud")
        self.secret = QLineEdit(placeholderText="Оставьте пустым, чтобы сохранить текущий ключ")
        self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        f.addRow("Ключ API", row(self.secret, button("Забыть", lambda: self.key_change.emit("clear"))))
        self.section(
            f,
            "Распознавание голоса",
            "Кнопка «Микрофон» работает только во время удержания. Нужен локальный /audio/transcriptions.",
        )
        self.add(f, "stt_url", "Адрес API")
        self.add(f, "stt_model", "Модель")

    def build_sound(self):
        f = self.form()
        self.section(
            f,
            "Английские голоса",
            "Сначала ищем запись из voice/en. Выбранный синтезатор озвучит новые фразы. Примените настройки до прослушивания.",
        )
        self.voice_info = label("", "status")
        f.addRow(self.voice_info)
        self.add(
            f,
            "voice",
            "Синтез",
            combo({"off": "Выключен", "cpu": "CPU · NeoTTS", "gpu": "GPU · Qwen3-TTS → CPU"}),
        )
        self.add(
            f,
            "device",
            "Вывод",
            combo(
                {
                    "": "Системный по умолчанию",
                    **{audio_id(d): d.description() for d in QMediaDevices.audioOutputs()},
                }
            ),
        )
        self.spin(f, "speed", "Скорость", 70, 150, " %")
        self.add(f, "language_en", "", QCheckBox("Показывать английский текст под русским"))
        for who in NAMES:
            self.section(f, NAMES[who])
            self.spin(f, "volumes." + who, "Громкость", 0, 100, " %")
            self.add(f, "references." + who, "Образец для GPU", combo({"": "Автовыбор из пакета"}))
            f.addRow(
                "Прослушать",
                row(
                    *[
                        button(t, lambda _, k=who, m=m: self.try_voice.emit(k, m))
                        for t, m in [("Запись", "clip"), ("CPU", "cpu"), ("GPU", "gpu")]
                    ]
                ),
            )
        self.section(
            f,
            "Синтез на CPU",
            "По умолчанию используется voice_engine из пакета ресурсов. Для отдельной установки укажите папку движка или импортируйте архив NeuroPet_voice.zip.",
        )
        self.path(f, "cpu_engine", "Папка voice_engine")
        if os.name == "nt":
            self.import_zip = button("Импорт ZIP…", self.choose_archive)
            f.addRow(
                row(
                    button("Скачать на GitHub · 975 МБ", lambda: QDesktopServices.openUrl(QUrl(addon.URL))),
                    self.import_zip,
                    None,
                )
            )
        self.add(f, "allow_cpu", "", QCheckBox("Разрешить синтез CPU из доверенного пакета voice_engine"))
        self.path(f, "cpu_python", "Python для CPU", True)
        self.section(
            f,
            "Синтез на GPU",
            "Нужны отдельная среда qwen-tts и локальные веса Qwen3-TTS 0.6B Base. В сбалансированном режиме загрузка пропускается, если nvidia-smi сообщает о менее чем 3 ГиБ свободной видеопамяти.",
        )
        self.path(f, "gpu_python", "Python для GPU", True)
        self.path(f, "gpu_model", "Папка модели GPU")

    def choose_archive(self):
        archive = QFileDialog.getOpenFileName(self, "Архив с голосами", "", "ZIP (*.zip)")[0]
        if archive:
            self.import_voice.emit(archive)

    def voice_status(self, pack, cfg):
        count = sum(len(x) for x in pack.clips.values())
        root = Path(cfg.cpu_engine) if cfg.cpu_engine else pack.root / "voice_engine" if pack.root else None
        cpu = "нет движка"
        if root and (root / "cpu_voice/bert.onnx").is_file():
            cpu = "разрешён" if cfg.allow_cpu else "нужно разрешение"
        gpu = "настроен" if cfg.gpu_python and cfg.gpu_model else "не настроен"
        self.voice_info.setText(f"Записей {count}    ·    CPU {cpu}    ·    GPU {gpu}")

    def build_memory(self):
        f = self.form()
        self.add(f, "memory", "", QCheckBox("Запоминать факты локально и использовать их в диалогах"))
        self.section(
            f,
            "Воспоминания",
            "Локальная модель извлекает факты отдельно для каждой сестры и общего чата. Личные факты доступны только выбранной сестре. Знак вопроса отмечает спорную запись. Правка подтверждает её.",
        )
        self.memory_scope = combo({"all": "Все записи", "both": "Общие", **NAMES, "review": "На проверку"})
        self.memory_scope.setFixedWidth(165)
        self.search = QLineEdit(placeholderText="Найти воспоминание…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_memory)
        self.memory_scope.currentIndexChanged.connect(self.filter_memory)
        f.addRow(row(self.memory_scope, self.search))
        self.mem = QListWidget()
        self.mem.setMinimumHeight(145)
        self.mem.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.mem.setWordWrap(True)
        f.addRow(self.mem)

        def selected(signal):
            item = self.mem.currentItem()
            if item and not item.isHidden():
                signal.emit(item.data(Qt.ItemDataRole.UserRole))

        f.addRow(
            row(
                button("Изменить", lambda: selected(self.edit_memory)),
                button("Удалить", lambda: selected(self.remove_memory)),
                None,
                button("Забыть всё", self.clear_memory.emit),
            )
        )

    def edit_fact(self, fact) -> tuple[str, str] | None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Воспоминание")
        dialog.setMinimumWidth(440)
        form = QFormLayout(dialog)
        text = QLineEdit(fact["content"])
        text.setMaxLength(220)
        owner = combo({"both": "Обе сестры", "neuro": "Только Neuro", "evil": "Только Evil"})
        owner.setCurrentIndex(owner.findData(fact["owner"]))
        form.addRow("Запись", text)
        form.addRow("Кто помнит", owner)
        form.addRow(label("Сохранение подтверждает запись. Общие факты доступны обеим сёстрам."))
        save = button("Сохранить", dialog.accept, "primary")
        save.setDefault(True)
        form.addRow(row(None, button("Отмена", dialog.reject), save))
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                return text.text().strip(), owner.currentData()
            return None
        finally:
            dialog.deleteLater()

    def filter_memory(self):
        scope = self.memory_scope.currentData()
        needle = normalize(self.search.text())
        for i in range(self.mem.count()):
            item = self.mem.item(i)
            owner, review, norm = item.data(Qt.ItemDataRole.UserRole + 1)
            matches = scope in ("all", owner) or (scope == "review" and review)
            item.setHidden(not matches or needle not in norm)

    def show_memory(self, items):
        self.mem.clear()
        for r in items:
            owner = NAMES.get(r["owner"], "Общее")
            item = QListWidgetItem(("?   " if r["review"] else "") + owner + "    ·    " + r["content"])
            item.setData(Qt.ItemDataRole.UserRole, r["id"])
            item.setData(Qt.ItemDataRole.UserRole + 1, (r["owner"], bool(r["review"]), r["norm"]))
            self.mem.addItem(item)
        self.filter_memory()

    def build_vision(self):
        f = self.form()
        self.section(
            f,
            "Зрение на этом устройстве",
            "NeuroPet не сохраняет кадры и ответы, не отправляет их в облако и не добавляет в чат. После выхода разрешение сбрасывается.",
        )
        self.arm = button("Разрешить обзор…", self.toggle_vision.emit, "primary")
        self.once = button("Посмотри сейчас", self.sample.emit)
        self.once.setEnabled(False)
        f.addRow(row(self.arm, self.once))
        self.vision_info = label("Доступ выключен", "status")
        f.addRow(self.vision_info)
        self.model_fields(f, "vision")
        wait = self.spin(f, "vision_timeout", "Ожидание ответа", *VISION_TIMEOUT_RANGE, " с")
        wait.setToolTip(
            "Сколько ждать обработки одного кадра. Пока модель занята, новые кадры пропускаются."
        )
        self.test_sight = button("Проверить зрение", self.test_vision.emit)
        self.test_info = label("")
        self.controls["vision_model"].currentTextChanged.connect(self.reset_test_info)
        self.controls["vision_url"].textChanged.connect(self.reset_test_info)
        wait.valueChanged.connect(self.reset_test_info)
        self.reset_test_info()
        f.addRow(row(self.test_sight, self.test_info))
        self.section(f, "Область обзора")
        resolution = self.add(
            f,
            "vision_max_edge",
            "Размер кадра",
            combo(
                {
                    VISION_EDGES[0]: "Быстрый · до 768 пикселей",
                    VISION_EDGES[1]: "Подробный · до 1280 пикселей",
                }
            ),
        )
        resolution.setToolTip(
            "Ограничение по длинной стороне. Для мелкого текста лучше выбрать меньшую область или подробный режим."
        )
        self.add(f, "monitor", "Монитор", combo({}))
        self.vision_area = {}
        self.area_label = label("Весь монитор")
        self.pick_area = button("Выделить область…", self.select_area.emit)
        self.reset_area = button("Весь монитор", lambda: self.set_area({}))
        if not wayland():
            f.addRow("Границы", row(self.pick_area, self.reset_area, None))
            f.addRow(self.area_label)
        auto = self.add(f, "vision_auto", "", QCheckBox("Смотреть периодически в обычном режиме"))
        self.spin(f, "capture_interval", "Между снимками", 10, 600, " с")
        self.spin(f, "vision_cooldown", "Между репликами", 15, 1800, " с")
        for key in ("capture_interval", "vision_cooldown"):
            self.controls[key].setEnabled(auto.isChecked())
            auto.toggled.connect(self.controls[key].setEnabled)
        self.add(f, "vision_voice", "", QCheckBox("Произносить комментарии вслух"))
        self.section(
            f,
            "Управление",
            "Примените настройки и разрешите обзор. Спросите в чате «Эвил, посмотри, какого цвета график?» или выберите «Посмотри сейчас» в трее. В режиме «Работа» доступны только ручные запросы.",
        )
        self.screens()
        QGuiApplication.instance().screenAdded.connect(self.screens)
        QGuiApplication.instance().screenRemoved.connect(self.screens)

    def reset_test_info(self):
        self.test_info.setText("Отправит локальной модели картинку с полосами без доступа к экрану.")

    def set_area(self, area: dict):
        self.vision_area = area.copy()
        self.reset_area.setEnabled(bool(area))
        box = area.get("box")
        if isinstance(box, list) and len(box) == 4:
            self.area_label.setText(
                f"Область {box[2]} × {box[3]}    ·    отступ слева {box[0]}, сверху {box[1]}"
            )
        else:
            self.area_label.setText("Весь монитор" if not area else "Выделите область заново")

    def screens(self, *args):
        w = self.controls["monitor"]
        old = w.currentData()
        w.clear()
        if wayland():
            w.addItem("Системный выбор Wayland", "portal")
        else:
            for i, s in enumerate(QGuiApplication.screens()):
                w.addItem(
                    f"{i + 1}  {s.name()}   ·   {s.size().width()} × {s.size().height()}", screen_id(s)
                )
        w.setCurrentIndex(max(0, w.findData(old)))

    def build_stats(self):
        f = self.form()
        self.section(f, "Состояние компонентов")
        self.reconnect = button("Переподключиться")
        self.self_check = button("Самопроверка")
        f.addRow(row(self.reconnect, self.self_check, None))
        self.check_result = label("Проверка движения, голосов и сервера выполняется без снимков экрана.")
        f.addRow(self.check_result)
        self.stats = label("", "")
        self.stats.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        f.addRow(self.stats)
        self.section(
            f,
            "Быстрые команды",
            "Нажмите на питомца для чата. Проведите по голове, чтобы погладить. Тяните за корпус, чтобы перенести. Правая кнопка открывает меню. В чате доступны «тише», «можно говорить», «прыгни», «сядь», «спать», «иди», «посмотри», «запомни» и «забудь».",
        )
        self.section(
            f,
            "О проекте",
            "Неофициальная переработка NeuroPet. Пользовательские пакеты подключаются отдельно. Сведения об авторах и лицензиях приведены в документации проекта.",
        )

    def pack_changed(self, pack, cfg):
        self.pack_info.setText(pack.report())
        for who in NAMES:
            images = pack.sprites[who].get("idle")
            self.state_labels[who].setIcon(QIcon(str(images[0].image)) if images else QIcon(robot(who)))
            w = self.controls["references." + who]
            w.clear()
            w.addItem("Автовыбор из пакета", "")
            for text in pack.clips[who]:
                if "{" not in text:
                    w.addItem(text[:96], text)
            w.setCurrentIndex(max(0, w.findData(cfg.references.get(who, ""))))

    def load(self, cfg: Settings):
        self.set_area(cfg.vision_area)
        for key, w in self.controls.items():
            if not key:
                continue
            field, _, sub = key.partition(".")
            v = getattr(cfg, field)
            if sub:
                v = v.get(sub, "")
            if isinstance(w, QCheckBox):
                w.setChecked(v)
            elif isinstance(w, QSpinBox):
                w.setValue(v)
            elif isinstance(w, QPlainTextEdit):
                w.setPlainText(v)
            elif isinstance(w, QComboBox):
                if w.isEditable():
                    w.setEditText(v)
                else:
                    w.setCurrentIndex(max(0, w.findData(v)))
            else:
                w.setText(v)
        self.hush.setChecked(cfg.mode == "silent")

    def read(self, cfg: Settings):
        cfg.vision_area = self.vision_area.copy()
        for key, w in self.controls.items():
            if not key:
                continue
            if isinstance(w, QCheckBox):
                v = w.isChecked()
            elif isinstance(w, QSpinBox):
                v = w.value()
            elif isinstance(w, QPlainTextEdit):
                v = w.toPlainText().strip()[:1500]
            elif isinstance(w, QComboBox):
                v = w.currentText().strip() if w.isEditable() else w.currentData() or ""
            else:
                v = w.text().strip()
            field, _, sub = key.partition(".")
            if sub:
                getattr(cfg, field)[sub] = v
            else:
                setattr(cfg, field, v)
        cfg.verify()

    def closeEvent(self, event):
        if self.closing:
            event.accept()
        else:
            event.ignore()
            if self.allow_close:
                self.hide()
            else:
                self.exit_requested.emit()
