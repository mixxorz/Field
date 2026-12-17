# SPDX-License-Identifier: GPL-3.0-or-later
from PySide6.QtWidgets import (
    QSpinBox,
    QDoubleSpinBox,
    QComboBox,
    QStyleOptionSpinBox,
    QStyle,
)
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtCore import QPointF

STYLE = """
QWidget {background:#101113;color:#dedbd6;font-size:13px}
QWidget#workspace {background:#090a0c}
QFrame#card,QFrame#section {background:#101113;border-radius:6px}
QPushButton::menu-indicator {image:none;width:0}
QMenu {background:#1c1e22;border:1px solid #303238}
QMenu::item {padding:8px 15px}
QMenu::item:selected {background:#393127;color:#ffae55}
QLabel,QTabBar,QProgressBar {background:transparent}
QTabBar::tab {background:transparent;color:#aaaeb6;padding:6px 10px;border-bottom:2px solid transparent;font-weight:600}
QTabBar::tab:selected {border-bottom-color:#ff8a00;color:#ff9b33}
QTabBar::tab:hover {background:#191a1e;color:white}
QPushButton,QComboBox,QLineEdit,QSpinBox,QDoubleSpinBox,QPlainTextEdit,QListWidget {
background:#1c1e22;border:1px solid #303238;border-radius:4px;padding:5px 10px;min-height:18px}
QComboBox {padding-right:20px}
QSpinBox,QDoubleSpinBox {selection-background-color:#60462b;selection-color:white;padding-right:18px}
QSpinBox::up-button,QDoubleSpinBox::up-button,QSpinBox::down-button,QDoubleSpinBox::down-button {background:#25272c;width:20px}
QComboBox::drop-down {width:0px;border:none}
QComboBox QAbstractItemView {selection-background-color:#393127;selection-color:#ffae55}
QPushButton#quiet {background:transparent;border-color:transparent;color:#c1c4ca}
QPushButton#metric {background:transparent;border-color:transparent;font-size:15px;font-weight:600;padding-left:0}
QPushButton#primary {background:#ff921c;color:#101113;border-color:#ff921c;font-weight:600;padding:5px 17px}
QPushButton#primary:hover {background:#ffad50}
QPushButton:hover,QComboBox:hover,QPushButton#quiet:hover,QPushButton#metric:hover {background:#292b30;color:white}
QPushButton:checked,QPushButton#active {background:#302317;color:#ff9f2a;border-color:#694623}
QPushButton:focus,QComboBox:focus,QLineEdit:focus,QSpinBox:focus,QDoubleSpinBox:focus,QPushButton#quiet:focus,QPushButton#metric:focus {border-color:#bd803f}
QPushButton:disabled,QComboBox:disabled,QSpinBox:disabled {color:#81858d}
QListWidget::item {padding:6px}
QListWidget::item:selected {background:#2b2117;color:#ff9f2a}
QSlider::groove:horizontal{background:#373a40;height:3px}
QSlider::handle:horizontal{background:#c4c6ca;width:10px;margin:-4px 0;border-radius:5px}
QScrollBar:vertical{background:#181a1e;width:10px}
QScrollBar::handle:vertical{background:#484d56;min-height:24px;border-radius:4px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0}
QProgressBar{background:#282b30;border:none;max-height:3px}
"""


class Selector(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#aaaeb6"), 1.5))
        p.translate(self.width() - 13, self.height() / 2)
        p.drawPolyline(QPolygonF([QPointF(-4, -2), QPointF(0, 2), QPointF(4, -2)]))
        p.end()


class Stepper:
    """Draw contrast-safe chevrons over the native spin button targets."""

    def paintEvent(self, event):
        super().paintEvent(event)
        option = QStyleOptionSpinBox()
        self.initStyleOption(option)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#b9bdc5"), 1.4))
        for part, direction in ((QStyle.SC_SpinBoxUp, -1), (QStyle.SC_SpinBoxDown, 1)):
            rect = self.style().subControlRect(QStyle.CC_SpinBox, option, part, self)
            p.save()
            p.translate(rect.center())
            p.drawPolyline(
                QPolygonF(
                    [
                        QPointF(-3, -direction),
                        QPointF(0, 2 * direction),
                        QPointF(3, -direction),
                    ]
                )
            )
            p.restore()
        p.end()


class IntegerInput(Stepper, QSpinBox):
    pass


class DecimalInput(Stepper, QDoubleSpinBox):
    pass
