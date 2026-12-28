"""Model and reasoning controls for the current live account."""

import re
from PySide6.QtCore import Qt, QPoint, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QWidget,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QScrollArea,
    QGraphicsDropShadowEffect,
    QFrame,
)

LABELS = dict(
    none="关闭",
    minimal="极轻",
    low="轻度",
    medium="中等",
    high="深度",
    xhigh="超高",
    max="最大",
    ultra="极致",
    persistent="持续",
)


def key(live):
    return live.slot, live.profile.get("identity"), live.model


def current(live):
    levels, default = live.profile.get("efforts", {}).get(live.model, ([], None))
    choice = live.effort_choices.get(key(live), default)
    return (
        levels,
        choice if choice in levels else default if default in levels else None,
    )


def pretty(title):
    return re.sub(r"(?<=\d)-(?=[A-Za-z])", " ", title)


def caption(live, title):
    level = current(live)[1]
    return pretty(title) + ("  " + LABELS.get(level, level) if level else "")


class Picker(QWidget):
    def __init__(self, live):
        super().__init__(live, Qt.Popup | Qt.FramelessWindowHint)
        self.live = live
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setStyleSheet("""
        QFrame#card {background:white;border:1px solid #e7e7ea;border-radius:18px}
        QLabel {background:transparent;color:#85858a;font:13px 'Microsoft YaHei UI'}
        QLabel#mark {font:17px 'Segoe UI Symbol';color:#424246}
        QPushButton {background:transparent;text-align:left;padding:0 10px;border:0;border-radius:12px;color:#202124;font:14px 'Segoe UI'}
        QPushButton:hover,QPushButton:focus {background:#f1f1f2}
        QPushButton:disabled {color:#aaa}
        QScrollArea,QWidget#rows {background:white;border:0}
        QScrollBar:vertical {background:transparent;width:6px}
        QScrollBar::handle:vertical {background:#c3c3c6;border-radius:3px;min-height:22px}
        QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
        QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent}
        QLabel#level {color:#202125;font-weight:600;border-top:1px solid #eee;padding-top:7px}
        QSlider::groove:horizontal {height:16px;border-radius:8px;background:#e9e9eb}
        QSlider::sub-page:horizontal {background:#0787ff;border-radius:8px}
        QSlider::handle:horizontal {width:22px;margin:-4px 0;background:white;border:1px solid #d9dade;border-radius:12px}
        """)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)
        card = QFrame()
        card.setObjectName("card")
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(26)
        shadow.setColor(QColor(0, 0, 0, 34))
        shadow.setOffset(0, 4)
        card.setGraphicsEffect(shadow)
        outer.addWidget(card)
        box = QVBoxLayout(card)
        box.setContentsMargins(9, 10, 9, 10)
        box.setSpacing(4)
        box.addWidget(QLabel("  选择模型"))
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        rows = QWidget()
        rows.setObjectName("rows")
        layout = QVBoxLayout(rows)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(0)
        self.scroll.setWidget(rows)
        box.addWidget(self.scroll, 1)
        self.items = []
        models = live.profile["models"]
        default = next((m for m in models if m[3]), models[0] if models else None)
        for i, m in enumerate([default, *models]):
            if not m:
                continue
            button = QPushButton(pretty(m[1]) if i else "默认\n ")
            button.setFixedHeight(33 if i else 50)
            if not i:
                tip = QLabel("推荐模型集", button)
                tip.move(10, 25)
                tip.setAttribute(Qt.WA_TransparentForMouseEvents)
            button.setToolTip("支持图片" if m[2] else "仅支持文字")
            button.setEnabled(m[2] or not live.photos)
            button.setCursor(Qt.PointingHandCursor)
            mark = QLabel("✓", button)
            mark.setObjectName("mark")
            mark.setAttribute(Qt.WA_TransparentForMouseEvents)
            check = QVBoxLayout(button)
            check.setContentsMargins(0, 0, 12, 0)
            check.addWidget(mark, 0, Qt.AlignRight | Qt.AlignVCenter)
            button.clicked.connect(lambda _, idx=i: self.select(idx))
            self.items.append((button, mark, m))
            layout.addWidget(button)
        layout.addStretch()
        self.level = QLabel()
        self.level.setObjectName("level")
        self.level.setAlignment(Qt.AlignCenter)
        box.addWidget(self.level)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setAccessibleName("推理强度")
        self.slider.setFixedHeight(30)
        self.slider.valueChanged.connect(self.adjust)
        box.addWidget(self.slider)
        self.refresh()

    def refresh(self):
        live = self.live
        for i, (button, mark, m) in enumerate(self.items):
            selected = (
                live.auto_model if not i else not live.auto_model and m[0] == live.model
            )
            mark.setVisible(selected)
            button.setAccessibleName(
                button.text().strip() + ("，已选择" if selected else "")
            )
            if selected:
                QTimer.singleShot(
                    0, self, lambda b=button: self.scroll.ensureWidgetVisible(b, 0, 2)
                )
        levels, choice = current(live)
        self.options = (
            levels
            if live.profile.get("efforts", {}).get(live.model, ([], None))[1] in levels
            else [None, *levels]
        )
        self.slider.blockSignals(True)
        self.slider.setRange(0, len(self.options) - 1)
        self.slider.setValue(self.options.index(choice))
        self.slider.blockSignals(False)
        self.slider.setVisible(len(self.options) > 1)
        self.level.setVisible(bool(levels))
        self.describe(choice)

    def describe(self, choice):
        name = LABELS.get(choice, choice or "默认")
        self.level.setText("推理强度   ·   " + name)
        self.slider.setToolTip(name)

    def adjust(self, index):
        choice = self.options[index]
        self.live.effort_choices[key(self.live)] = choice
        self.describe(choice)
        self.live.sync()

    def select(self, index):
        self.live.model = self.items[index][2][0]
        self.live.auto_model = index == 0
        self.live.sync()
        self.refresh()

    def open_at(self, anchor):
        area = anchor.screen().availableGeometry()
        pos = anchor.mapToGlobal(QPoint(anchor.width(), 0))
        self.resize(
            min(318, area.width()), min(458, area.height(), 192 + 33 * len(self.items))
        )
        self.move(
            max(
                area.left(),
                min(pos.x() - self.width() + 12, area.right() - self.width()),
            ),
            max(area.top(), pos.y() - self.height() + 8),
        )
        self.show()
        self.setFocus()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)
