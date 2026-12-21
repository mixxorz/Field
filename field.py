# SPDX-License-Identifier: GPL-3.0-or-later
import sys, time, json, hashlib

if __name__ == "__main__" and sys.platform == "win32":
    import multiprocessing

    multiprocessing.freeze_support()

from pathlib import Path
import numpy as np
from PySide6.QtWidgets import *
from PySide6.QtCore import *
from PySide6.QtGui import *
from engine import Engine, Meter, db
from reports import Report, Log, title, colors, stamp, finalize
from plots import Plot, HistoryPlot, orange, rta_range
from spectrogram import DEFAULT_LEVELS, MAX_HISTORY, frame_count

from audio_input import AudioInput
from update_ui import SoftwareUpdates
from controls import STYLE, Selector, IntegerInput, DecimalInput


class Reading(QLabel):
    """Fixed cells keep the decimal and each digit stationary, including with fallback fonts."""

    family = None

    @classmethod
    def loadFont(cls):
        try:
            if getattr(__loader__, "archive", None):
                data = __loader__.get_data("fonts/KodeMono.ttf")
            else:
                data = (
                    Path(__file__).resolve().parent / "fonts/KodeMono.ttf"
                ).read_bytes()
            faces = QFontDatabase.applicationFontFamilies(
                QFontDatabase.addApplicationFontFromData(data)
            )
            if "Kode Mono" in faces:
                return "Kode Mono"
        except OSError:
            pass
        return QFontDatabase.systemFont(QFontDatabase.FixedFont).family()

    def __init__(self):
        super().__init__("—")
        if Reading.family is None:
            Reading.family = self.loadFont()
        self.ink = "#dedbd6"
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)

    def sizeDigits(self, size, dose):
        self.dose = dose
        self.digits = QFont(self.family)
        self.digits.setPixelSize(size)
        self.digits.setWeight(QFont.DemiBold)
        self.setMaximumHeight(QFontMetrics(self.digits).height() + 2)
        self.setMinimumHeight(min(30, self.maximumHeight()))
        self.updateGeometry()

    def sizeHint(self):
        return QSize(50, self.maximumHeight())

    def cells(self):
        metrics = QFontMetricsF(self.digits)
        step = max(metrics.horizontalAdvance(c) for c in "0123456789.-")
        value = self.text()
        left, point, right = value.partition(".")
        # Reserve four whole positions (including sign) and one or three decimals.
        decimal = self.width() / 2 + (0 if self.dose else step)
        start = (
            decimal - len(left) * step
            if point
            else (self.width() - (len(value) - 1) * step) / 2
        )
        return [(c, start + i * step) for i, c in enumerate(value)]

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setFont(self.digits)
        painter.setPen(QColor(self.ink))
        metrics = painter.fontMetrics()
        baseline = (self.height() + metrics.ascent() - metrics.descent()) // 2
        for c, x in self.cells():
            painter.drawText(round(x - metrics.horizontalAdvance(c) / 2), baseline, c)
        painter.end()


class Mark(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(30, 30)
        self.setStyleSheet("background:transparent")

    def paintEvent(self, event):
        p = QPainter(self)
        for i, h in enumerate((8, 16, 26, 18, 10)):
            p.fillRect(2 + i * 6, 15 - h // 2, 3, h, QColor(orange))
        p.end()


def section(layout, inset=12):
    frame = QFrame()
    frame.setObjectName("section")
    layout.addWidget(frame)
    line = QHBoxLayout(frame)
    line.setContentsMargins(inset, 6, inset, 6)
    line.setSpacing(8)
    return line


def populate(bar, *widgets):
    for w in widgets:
        if w is None:
            bar.addStretch()
        else:
            bar.addWidget(w)


PEAK_HOLDS = (0.5, 1, 2, 3, 5, 10)

defaults = {
    "Axis": ["Log", "Third octave", "Linear"],
    "Style": ["Bars", "Line"],
    "Scale": ["Calibrated", "Digital"],
    "Top dBFS": (0, -80, 30),
    "Bottom dBFS": (-80, -200, 29),
    "History s": (4, 1, MAX_HISTORY),
}


def combo(items, index=0):
    w = Selector()
    w.addItems([str(i) for i in items])
    w.setCurrentIndex(index)
    return w


def button(name, fn=None, role="quiet"):
    w = QPushButton(name)
    w.setObjectName(role)
    if fn:
        w.clicked.connect(fn)
    return w


def label(s, color="#b8b3ab", size=14):
    w = QLabel(s)
    w.setTextFormat(Qt.PlainText)
    w.setStyleSheet(f"color:{color};font-size:{size}px;font-weight:600")
    return w


def row(layout, *widgets):
    bar = QHBoxLayout()
    layout.addLayout(bar)
    populate(bar, *widgets)
    return bar


def form(host, name, fields):
    dialog = QDialog(host)
    dialog.setWindowTitle(name)
    dialog.setMinimumWidth(420)
    layout = QFormLayout(dialog)
    layout.setContentsMargins(22, 18, 22, 20)
    layout.setVerticalSpacing(6)
    layout.setHorizontalSpacing(24)
    layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    layout.addRow(label(name, "#f0eee9", 18))
    controls = {}
    for k, v in fields.items():
        if isinstance(v, list):
            control = combo(v)
        elif isinstance(v, tuple):
            control = IntegerInput()
            control.setRange(*v[1:])
            control.setValue(v[0])
        elif isinstance(v, QWidget):
            control = v
        else:
            control = QLineEdit(v)
            control.setMaxLength(48)
        if k:
            layout.addRow(k, control)
        else:
            layout.addRow(control)
        controls[k] = control
    ok = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    if "Response" in controls:

        def adapt(response):
            exposure = response in ("NIOSH", "OSHA PEL")
            layout.setRowVisible(controls["Exposure"], exposure)
            layout.setRowVisible(controls["Weighting"], not exposure)
            layout.setRowVisible(controls["Leq window (minutes)"], response == "Leq")
            for key in ("Level colors", "Warning", "High"):
                layout.setRowVisible(controls[key], not exposure)
            validate()
            dialog.adjustSize()

        def validate():
            enabled = controls["Level colors"].currentIndex() == 1
            warning, high = controls["Warning"], controls["High"]
            for spin in (warning, high):
                spin.setEnabled(enabled)
            valid = (
                not enabled
                or controls["Response"].currentText() in ("NIOSH", "OSHA PEL")
                or warning.value() < high.value()
            )
            ok.button(QDialogButtonBox.Ok).setEnabled(valid)
            error.setVisible(not valid)

        error = label("Warning must be below High.", "#ff5c5c", 12)
        layout.addRow(error)
        controls["Level colors"].currentIndexChanged.connect(validate)
        controls["Warning"].valueChanged.connect(validate)
        controls["High"].valueChanged.connect(validate)
        controls["Response"].currentTextChanged.connect(adapt)
        adapt(controls["Response"].currentText())
    if "Reference or offset (dB)" in controls:

        def method(index):
            spin = controls["Reference or offset (dB)"]
            layout.setRowVisible(spin, index in (2, 3))
            layout.labelForField(spin).setText(
                "Reference (dB SPL)" if index == 2 else "Offset (dB)"
            )
            for key in ("Input", "Preview", ""):
                layout.setRowVisible(controls[key], index != 4)
            dialog.adjustSize()

        controls["Method"].currentIndexChanged.connect(method)
        method(0)
    ok.button(QDialogButtonBox.Ok).setObjectName("primary")
    ok.accepted.connect(dialog.accept)
    ok.rejected.connect(dialog.reject)
    layout.addRow(ok)
    if dialog.exec():
        return {
            k: (
                v.currentText()
                if isinstance(v, QComboBox)
                else (
                    v.value() if isinstance(v, (QSpinBox, QDoubleSpinBox)) else v.text()
                )
            )
            for k, v in controls.items()
        }


def key(device, ch, rate):
    return hashlib.sha256(json.dumps([device, ch, rate]).encode()).hexdigest()


def calibration(ref, level, over):
    if over or not np.isfinite(level) or not -95 < level < 0 or not 40 <= ref <= 150:
        raise ValueError("A stable, unclipped reference signal is required.")
    result = ref - level
    if not 30 <= result <= 210:
        raise ValueError("Check microphone gain.")
    return result


class Field(QWidget):
    def __init__(self, demo=False, *, driver=None, asio=False, remote=None):
        super().__init__()
        self.deviceKey = "asioDevice" if asio else "device"
        self.setWindowTitle(
            "Field (ASIO)" if asio else "Field   /   Sound level & spectrum"
        )
        self.resize(
            QSize(1320, 900).boundedTo(self.screen().availableSize() - QSize(8, 40))
        )
        self.settings = QSettings(
            QSettings.IniFormat, QSettings.UserScope, "Field Audio", "Field"
        )
        self.audio = AudioInput(driver, asio=asio)
        self.audio.remote = remote
        self.asioProbe = None
        self.asioReady = False
        self.asioTimer = QTimer(self)
        self.asioTimer.setInterval(50)
        self.asioTimer.timeout.connect(self.checkAsio)
        self.index = None
        self.exitPending = self.recordPending = False
        self.keepDemo = self.driverReady = False
        self.noAsioInputs = False
        self.inputTimer = QTimer(self)
        self.inputTimer.setInterval(15)
        self.inputTimer.timeout.connect(self.checkInput)
        self.log = None
        self.cursor = None
        self.rng = np.random.default_rng(21)
        self.peakHold = self.get("rtaPeakHold", 0)
        if self.peakHold not in PEAK_HOLDS:
            self.peakHold = 0
        self.opts = {k: v[0] for k, v in defaults.items()}
        old = self.get("plot", {})
        self.opts.update({k: v for k, v in old.items() if k in defaults})
        top = self.opts["Top dBFS"]
        if type(top) is not int or not -80 <= top <= 30:
            top = self.opts["Top dBFS"] = 0
        grid = old.get("Grid dB", 10)
        if type(grid) is not int or not 3 <= grid <= 15:
            grid = 10
        bottom = old.get("Bottom dBFS")
        if type(bottom) is not int or not -200 <= bottom < top:
            self.opts["Bottom dBFS"] = top - 8 * grid
        # Before independent bounds, SPL used eight grid intervals from Top,
        # even if a separate digital Bottom had already been saved.
        self.opts["SPL baseline"] = [top, top - 8 * grid]
        for key in ("SPL baseline", "SPL range"):
            pair = old.get(key)
            if (
                isinstance(pair, list)
                and len(pair) == 2
                and all(type(x) in (float, int) and -200 <= x <= 240 for x in pair)
                and round(pair[0] - pair[1], 2) >= 1
                and (key == "SPL range" or pair[0] <= 30)
            ):
                self.opts[key] = [round(x, 2) for x in pair]
        duration = self.opts["History s"]
        if type(duration) is not int or not 1 <= duration <= MAX_HISTORY:
            self.opts["History s"] = defaults["History s"][0]
        lo, hi = old.get("Floor"), old.get("Ceiling")
        if not (type(lo) is int and type(hi) is int and -150 <= lo < hi <= 10):
            lo, hi = (-90, -20) if self.settings.contains("plot") else DEFAULT_LEVELS
        self.opts.update(Floor=lo, Ceiling=hi)
        if old != self.opts:
            self.put("plot", self.opts)
        initial = [
            ["A", "Slow", 15],
            ["A", "Leq", 15],
            ["A", "Leq", 60],
            ["C", "Fast", 15],
            ["C", "Peak", 15],
            ["Z", "Slow", 15],
        ]
        saved = self.get("slots", [])
        self.specs = saved + initial[len(saved) :]
        self.levelColors = self.get("levelColors", {})
        layout = QVBoxLayout(self)
        self.setObjectName("workspace")
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(5)
        self.record = button("●   Record", self.startlog)
        self.note = button("Add note", self.annotate)
        self.note.hide()
        self.mode = QTabBar()
        self.mode.setAccessibleName("View")
        self.mode.setDrawBase(False)
        self.mode.setExpanding(False)
        for name in ("Split", "RTA", "Spectrogram", "Meters"):
            self.mode.addTab(name)
        # The three-meter nightly interprets count as a zero-based combo index.
        # Migrate early six-meter builds before repairing their unsafe index.
        legacy = self.get("count", 2)
        index = self.get("meterLayout", legacy)
        if type(index) is not int or not 0 <= index < 6:
            index = 2
        if type(legacy) is not int or not 0 <= legacy < 3:
            self.put("meterLayout", index)
            self.put("count", 2)
        self.count = combo([f"{n}-up" for n in range(1, 7)], index)
        self.count.setAccessibleName("SPL meter layout")
        self.count.setToolTip("SPL meter layout")
        self.run = button("Start", self.toggle, "primary")
        self.status = label("STOPPED", "#aaaeb6", 12)
        self.updater = SoftwareUpdates(self)
        self.menuButton = button("•••")
        self.menuButton.setAccessibleName("Main menu")
        self.menuButton.setToolTip("Main menu")
        menu = QMenu(self.menuButton)
        self.reportAction = menu.addAction("Reports")
        self.reportAction.triggered.connect(self.reports)
        self.alarmAction = menu.addAction("Recording alarm…")
        self.alarmAction.triggered.connect(self.configureAlarm)
        menu.addSeparator()
        self.updateAction = menu.addAction("Check for Updates")
        self.updateAction.triggered.connect(self.updater.open_panel)
        menu.addSeparator()
        self.closeAction = menu.addAction("Close")
        self.closeAction.setMenuRole(QAction.NoRole)
        self.closeAction.triggered.connect(self.close)
        self.menuButton.setMenu(menu)
        top = row(
            layout,
            Mark(),
            label("FIELD", "#f1efec", 19),
            self.mode,
            None,
            self.status,
            self.run,
            self.note,
            self.record,
            self.menuButton,
        )
        top.setSpacing(5)
        self.device = combo([])
        self.device.setMaximumWidth(360)
        self.device.currentTextChanged.connect(self.device.setToolTip)
        self.device.setMinimumWidth(160)
        self.device.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.device.setMinimumContentsLength(15)
        self.ch = combo([])
        self.rateLabel = label("", "#a6abb3", 12)
        self.badge = label("", orange, 12)
        self.cal = button("Calibrate", self.calibrate)
        self.overload = button("No clip", self.clearclip)
        self.overload.setStyleSheet("padding:5px 3px;color:#ff5c5c")
        self.resetBtn = button("Reset", self.reset)
        self.refresh = button("Refresh", lambda: self.scan(True))
        populate(
            section(layout),
            label("Input", "#c4c6ca", 13),
            self.device,
            self.ch,
            self.rateLabel,
            self.refresh,
            None,
            self.badge,
            self.cal,
            self.overload,
            self.count,
            self.resetBtn,
        )
        self.cards = []
        self.compact = False
        self.meterline = QGridLayout()
        layout.addLayout(self.meterline, 1)
        for i in range(6):
            frame = QFrame()
            frame.setObjectName("card")
            box = QGridLayout(frame)
            box.setContentsMargins(10, 3, 10, 7)
            box.setSpacing(2)
            cfg = button("", lambda checked=False, i=i: self.configure(i), "metric")
            cfg.setToolTip(f"Configure meter {i+1}")
            mx = button("Max  —", lambda checked=False, i=i: self.resetmax(i))
            mx.setToolTip("Reset maximum")
            mx.setMinimumWidth(100)

            number = Reading()
            number.setAlignment(Qt.AlignCenter)

            fill = QProgressBar()
            fill.setTextVisible(False)
            fill.setStyleSheet("QProgressBar::chunk{background:" + colors[i] + "}")
            detail = label("", "#aaafb7", 12)
            # The previous layout's full Leq text must not widen a compact card
            # while Qt is moving the six widgets into their new grid positions.
            detail.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            detail.setAlignment(Qt.AlignCenter)

            self.cards.append((frame, cfg, mx, number, fill, detail))
            self.meterline.addWidget(frame, i // 3, i % 3)
        self.panel = QWidget()
        self.panel.setStyleSheet(".QWidget {background:transparent}")
        plots = QVBoxLayout(self.panel)
        plots.setContentsMargins(0, 0, 0, 0)
        self.band = combo(
            ["1/48 oct", "1/24 oct", "1/12 oct", "1/6 oct", "1/3 oct", "1 oct"],
            self.get("band", 1),
        )
        self.avg = combo(["Fast", "Slow", "None"], self.get("avg", 0))
        self.band.setAccessibleName("Banding")
        self.avg.setAccessibleName("Averaging")
        self.avg.setToolTip("Fast 125 ms · Slow 1 s · None uses the latest spectrum")
        self.rtaLine = section(plots)
        self.spectrumTitle = label("RTA  ", "#f1efec", 15)
        self.settingsBtn = button("Graph settings", self.graph)
        populate(
            self.rtaLine,
            self.spectrumTitle,
            self.band,
            label("Average", size=12),
            self.avg,
            None,
            self.settingsBtn,
        )
        self.rta = Plot(self)
        self.water = HistoryPlot(self)
        plots.addWidget(self.rta, 1)
        self.timeline = QFrame()
        self.timeline.setObjectName("section")
        line = QHBoxLayout(self.timeline)
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setInvertedAppearance(True)
        self.seek.setRange(0, 0)
        self.seek.valueChanged.connect(self.water.update)
        self.ppo = combo(
            [f"{n} pts/oct" for n in (48, 24, 12, 6, 3, 1)], self.get("specPPO", 0)
        )
        self.ppo.currentIndexChanged.connect(self.configureHistory)
        self.hold = button("Pause")
        self.hold.setCheckable(True)
        self.hold.toggled.connect(self.water.freeze)
        self.seek.setAccessibleName("Spectrogram history")
        self.seek.setMaximumWidth(340)
        self.specSettings = button("Graph settings", self.graph)
        populate(
            line,
            label("Spectrogram  ", "#f1efec", 15),
            self.ppo,
            self.hold,
            None,
            label("History", size=12),
            self.seek,
            button("Latest", self.latest),
            self.specSettings,
        )
        self.divider = QWidget()
        self.divider.setFixedHeight(5)
        plots.addWidget(self.divider)
        plots.addWidget(self.timeline)
        plots.addWidget(self.water, 1)
        plots.setSpacing(0)
        for controls in (self.rtaLine, line):
            controls.setContentsMargins(12, 8, 12, 2)
            controls.parentWidget().setFixedHeight(40)
        layout.addWidget(self.panel, 1)
        self.footer = label("", size=12)
        self.clock = label("", orange, 12)
        self.clock.setAlignment(Qt.AlignRight)
        row(layout, self.footer, None, self.clock)
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.poll)
        self.device.currentIndexChanged.connect(self.select)
        self.ch.currentIndexChanged.connect(self.change)
        self.band.currentIndexChanged.connect(self.reband)
        self.avg.currentIndexChanged.connect(
            lambda: self.put("avg", self.avg.currentIndex())
        )
        self.mode.currentChanged.connect(self.view)
        self.count.currentIndexChanged.connect(self.changeCount)
        self.installDevices([])
        self.scan()
        if demo:
            self.toggle()

    def get(self, k, d):
        return json.loads(self.settings.value(k, json.dumps(d)))

    def put(self, k, v):
        if k == "plot":
            old = self.get(k, {})
            if "Target shift" in old:
                v = {**v, "Target shift": old["Target shift"]}
        self.settings.setValue(k, json.dumps(v))
        self.settings.sync()

    def warn(self, msg):
        QMessageBox.warning(self, "Field", str(msg))

    def scan(self, refresh=False):
        self.stop()
        self.keepDemo = False
        self.driverReady = False
        self.status.setToolTip("")
        if self.audio.remote:
            self.asioReady = False
            self.asioProbe = None
        self.audio.scan(refresh)
        self.syncInputControls()

    def preferredDevice(self):
        return self.get(
            self.deviceKey, self.get("asioDevice", "") if self.audio.remote else ""
        )

    def probeAsio(self):
        # Run only after the previous stream has closed on the audio worker.
        if self.audio.remote:
            self.asioProbe = self.audio.remote.scan()
            self.asioTimer.start()

    def checkAsio(self):
        if self.audio.operation == "scan" or not self.asioProbe.done():
            return
        self.asioTimer.stop()
        try:
            devices, notes = self.asioProbe.result()
            self.asioReady = True
        except Exception as error:
            devices, notes = [], [f"ASIO unavailable · {error or 'Refresh to retry'}"]
        self.asioProbe = None
        # Append without rebuilding the active regular input, calibration or log.
        names = [name for name, _ in devices]
        box = self.device
        box.blockSignals(True)
        if box.itemData(box.count() - 1) is None:
            box.removeItem(box.count() - 1)
        self.noAsioInputs = self.asioReady and not devices and box.count() == 1
        for name, (index, count, rate) in devices:
            at = box.count() - 1  # immediately before Demo
            if names.count(name) > 1:
                self.ambiguous.add(at)
                name += f" #{index}"
            # Negative IDs are local to the helper. Never pass them to PortAudio.
            box.insertItem(at, name, (-index - 1, count, rate))
        self.addInputNotes(notes)
        box.blockSignals(False)
        if (
            not self.keepDemo
            and self.index is None
            and not self.timer.isActive()
            and not self.log
        ):
            saved = self.preferredDevice()
            at = box.findText(saved) if saved else 0
            if at >= 0 and box.itemData(at) is not None:
                box.setCurrentIndex(at)
        self.syncInputControls()

    def addInputNotes(self, notes):
        for reason in notes:
            self.device.addItem(reason)
            item = self.device.model().item(self.device.count() - 1)
            item.setEnabled(False)
            item.setToolTip(reason)
        if notes:
            width = self.device.view().sizeHintForColumn(0)
            self.device.view().setMinimumWidth(min(580, max(0, width + 28)))

    def installDevices(self, devices):
        self.device.blockSignals(True)
        self.device.clear()
        for name, data in devices:
            self.device.addItem(name, data)
        names = [self.device.itemText(i) for i in range(self.device.count())]
        self.ambiguous = {i for i, n in enumerate(names) if names.count(n) > 1}
        for i in self.ambiguous:
            self.device.setItemText(
                i, names[i] + " #" + str(self.device.itemData(i)[0])
            )
        self.device.addItem("Demo signal · synthetic", (None, 1, 48000))
        idx = self.device.findText(self.preferredDevice())
        keep = self.keepDemo
        if keep or (idx < 0 and self.preferredDevice()):
            idx = self.device.count() - 1
        self.noAsioInputs = self.driverReady and self.audio.asio and not devices
        if self.driverReady:
            self.addInputNotes(self.audio.unavailable)
        if self.audio.remote and self.asioProbe:
            self.addInputNotes(["Scanning ASIO…"])
        self.device.setCurrentIndex(max(0, idx))
        self.device.setToolTip(self.device.currentText())
        self.device.blockSignals(False)
        if not keep:
            self.select()
            self.keepDemo = False

    def select(self):
        self.keepDemo = self.device.currentData()[0] is None
        self.stop()
        self.index, n, self.rate = self.device.currentData()
        self.ch.blockSignals(True)
        self.ch.clear()
        labels = [f"Ch {i+1}" for i in range(n)]
        self.ch.addItems(labels)
        self.ch.ensurePolished()
        # Left padding, text, separation and the fixed right-hand chevron.
        self.ch.setFixedWidth(
            max(map(self.ch.fontMetrics().horizontalAdvance, labels)) + 42
        )
        self.channelkey = "channels/" + key(self.device.currentText(), 0, self.rate)
        fallback = (
            self.get("channel", 0)
            if self.device.currentText() == self.preferredDevice()
            else 0
        )
        self.ch.setCurrentIndex(
            min(n - 1, self.get(self.channelkey, fallback))
            if self.device.currentIndex() not in self.ambiguous
            else 0
        )
        self.ch.blockSignals(False)
        self.change()

    def change(self):
        self.stop()
        self.ident = key(self.device.currentText(), self.ch.currentIndex(), self.rate)
        self.calkey = "offset/" + self.ident
        self.profile = "profile/" + self.ident
        self.volatile = self.device.currentIndex() in self.ambiguous
        self.tempOffset = None
        if self.index != None:
            if not self.volatile:
                self.put(self.channelkey, self.ch.currentIndex())
            self.put(self.deviceKey, self.device.currentText())
        self.syncInputControls()
        self.rateLabel.setText(f"{self.rate/1000:g} kHz")
        self.calInfo = self.get(self.profile, None) if not self.volatile else None
        self.reset()

    def changeCount(self):
        index = self.count.currentIndex()
        self.put("meterLayout", index)
        if index < 3:
            self.put("count", index)
        self.reset()

    def reset(self):
        if self.log:
            return
        self.offset = (
            120.0
            if self.index == None
            else (self.tempOffset if self.volatile else self.get(self.calkey, None))
        )
        self.badge.setText(self.caltext())
        if getattr(self, "graphPanel", None):
            self.graphPanel.syncRange()
        self.newEngine()
        self.view()
        self.display()

    def caltext(self):
        if self.index == None:
            return "SIMULATED  ·  +120 dB"
        if self.volatile and self.offset != None:
            return f"TEMPORARY  ·  +{self.offset:.2f} dB"
        return (
            "UNCALIBRATED  ·  dBFS"
            if self.offset == None
            else f"CALIBRATED  ·  +{self.offset:.2f} dB"
        )

    def reband(self):
        self.put("band", self.band.currentIndex())
        self.engine.bands([48, 24, 12, 6, 3, 1][self.band.currentIndex()])
        self.update()

    def latest(self):
        self.hold.setChecked(False)
        self.seek.setValue(0)

    def configureHistory(self):
        self.latest()
        idx = self.ppo.currentIndex()
        self.put("specPPO", idx)
        self.engine.spectrogram.configure([48, 24, 12, 6, 3, 1][idx])
        self.water.cacheKey = None
        self.display()

    def view(self):
        idx = self.mode.currentIndex()
        self.layout().setStretch(2, 1 if idx == 3 else 0)
        self.layout().setStretch(3, 0 if idx == 3 else 1)
        self.rta.setVisible(idx in (0, 1))
        self.water.setVisible(idx in (0, 2))
        self.divider.setVisible(idx == 0)
        self.timeline.setVisible(idx in (0, 2))
        self.rtaLine.parentWidget().setVisible(idx != 2)
        self.specSettings.setVisible(idx == 2)
        count = len(self.engine.meters)
        columns = 2 if count == 4 else min(3, count)
        self.compact = count > 3 and idx != 3
        for i, (frame, cfg, mx, num, fill, detail) in enumerate(self.cards):
            self.meterline.removeWidget(frame)
            if i < count:
                self.meterline.addWidget(frame, i // columns, i % columns)
            box = frame.layout()
            for widget in (cfg, mx, num, fill, detail):
                box.removeWidget(widget)
            if self.compact:
                box.setContentsMargins(7, 0, 7, 2)
                box.setSpacing(1)
                cfg.setStyleSheet("font-size:13px;padding:1px 2px")
                mx.setStyleSheet("padding:1px 2px")
                box.addWidget(cfg, 0, 0, Qt.AlignLeft)
                box.addWidget(mx, 1, 0, Qt.AlignLeft)
                box.setColumnMinimumWidth(0, 130)
                box.setColumnStretch(1, 1)
                box.addWidget(num, 0, 1)
                box.addWidget(detail, 1, 1)
            else:
                box.setColumnMinimumWidth(0, 0)
                box.setColumnStretch(1, 0)
                box.setContentsMargins(10, 3, 10, 7)
                box.setSpacing(2)
                cfg.setStyleSheet("")
                mx.setStyleSheet("")
                box.addWidget(cfg, 0, 0, Qt.AlignLeft)
                box.addWidget(mx, 0, 1, Qt.AlignRight)
                box.addWidget(num, 1, 0, 1, 2)
                box.addWidget(detail, 2, 0, 1, 2)
            box.addWidget(fill, 2 if self.compact else 3, 0, 1, 2)
        for col in range(3):
            self.meterline.setColumnStretch(col, int(col < columns))
        for i, (frame, cfg, *_) in enumerate(self.cards):
            frame.setVisible(i < len(self.engine.meters))
            cfg.setText(title(self.specs[i]) + "   ▾")
        self.sizeMeters()
        self.panel.setVisible(idx != 3)
        if idx == 3 and getattr(self, "graphPanel", None):
            self.graphPanel.close()
        self.display()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.sizeMeters()

    def sizeMeters(self):
        count = len(self.engine.meters)
        full = self.mode.currentIndex() == 3
        for i, (_, _, _, num, *_) in enumerate(self.cards):
            dose = self.specs[i][1] in ("NIOSH", "OSHA PEL")
            columns = 2 if count == 4 else min(count, 3)
            width = self.width() // columns - (175 if self.compact else 36)
            size = min(
                (
                    134
                    if full
                    else 30 if self.compact else 36 if self.height() < 640 else 62
                ),
                max(20, int(width / (5.8 if dose else 4.1))),
            )
            num.sizeDigits(size, dose)

    def colorKey(self, i):
        return f"{i}/{'dBFS' if self.offset is None else 'dB SPL'}"

    def configure(self, i):
        c, m, n = self.specs[i]
        key = self.colorKey(i)
        digital = self.offset is None
        pair = self.levelColors.get(key)
        low, high = pair or ((-18, -6) if digital else (85, 100))

        def threshold(value):
            control = DecimalInput()
            control.setDecimals(1)
            control.setRange(*((-200, 30) if digital else (0, 220)))
            control.setSuffix(" dBFS" if digital else " dB SPL")
            control.setValue(value)
            return control

        modes = ["Slow", "Fast", "Peak", "Leq", "NIOSH", "OSHA PEL"]
        opts = form(
            self,
            "Meter " + str(i + 1),
            {
                "Response": combo(modes, modes.index(m)),
                "Weighting": combo(list("ACZ"), "ACZ".index(c)),
                "Leq window (minutes)": (n, 1, 120),
                "Exposure": QLabel("A Slow only · estimate"),
                "Level colors": combo(["Off", "On"], int(bool(pair))),
                "Warning": threshold(low),
                "High": threshold(high),
            },
        )
        if opts:
            if opts["Response"] not in ("NIOSH", "OSHA PEL"):
                if opts["Level colors"] == "On":
                    self.levelColors[key] = [opts["Warning"], opts["High"]]
                else:
                    self.levelColors.pop(key, None)
                self.put("levelColors", self.levelColors)
            self.specs[i] = [
                opts["Weighting"],
                opts["Response"],
                opts["Leq window (minutes)"],
            ]
            if self.specs[i] != [c, m, n]:
                self.engine.meters[i] = Meter(self.specs[i])
            self.put("slots", self.specs)
            self.view()
            self.display()

    def clearclip(self):
        self.engine.clipped = False
        self.display()

    def resetmax(self, i):
        meter = self.engine.meters[i]
        meter.maximum = meter.preview_maximum = -np.inf
        self.display()

    def calibrate(self):
        if self.index == None:
            return self.warn("Select a hardware input to calibrate.")
        methods = [
            "94 dB calibrator",
            "114 dB calibrator",
            "Match A Slow reference",
            "Manual offset",
            "Clear calibration",
        ]
        spin = DecimalInput()
        spin.setRange(30, 210)
        spin.setValue(self.offset or 120)
        preview = QLabel()
        readout = QLabel()

        def refresh():
            e = self.engine
            readout.setText(
                "Start input first"
                if not self.timer.isActive() or not e.ticks
                else "Z Slow %.1f    A Slow %.1f dBFS"
                % (e.level["Z", "Slow"], e.level["A", "Slow"])
            )

            preview.setText(
                "Waiting for five seconds"
                if len(e.calhistory) < 50
                else f"Z range {np.ptp(np.array(e.calhistory)[:,0]):.2f} dB   /   A Slow {e.level['A','Slow']+spin.value():.1f} with offset"
            )

        timer = QTimer(self)
        timer.timeout.connect(refresh)
        timer.start(150)
        refresh()
        opts = form(
            self,
            "Set calibration",
            {
                "Method": methods,
                "Reference or offset (dB)": spin,
                "Input": readout,
                "Preview": preview,
                "": QLabel(
                    "Stabilize for 5 s. Keep gain unchanged.\nClear any overload before measuring."
                ),
            },
        )
        timer.stop()
        timer.deleteLater()
        if not opts:
            return
        idx = methods.index(opts["Method"])
        v = spin.value()
        e = self.engine
        if idx < 3:
            if self.timer.isActive() and hasattr(self, "pending"):
                # Drain any overflow or clip received while the dialog was open.
                self.poll()
                if (
                    time.monotonic() - self.pending.arrived > 0.25
                    or self.pending.dropped > self.expected
                ):
                    return self.warn("Wait for a continuous live input.")
                e = self.engine
            if not self.timer.isActive() or e.ticks < 50:
                return self.warn("Run the input for at least 5 seconds.")
            if (
                len(e.calhistory) < 50
                or any(r[2] for r in e.calhistory)
                or np.any(np.abs(e.pending) >= 0.999)
            ):
                return self.warn("Wait for five clean seconds after an overload.")
            if np.ptp(np.asarray(e.calhistory)[:, 0 if idx < 2 else 1]) > 0.5:
                return self.warn(
                    "Calibrator varies by more than 0.5 dB. Let it stabilize for five seconds."
                )
            try:
                v = calibration(
                    [94, 114, v][idx],
                    e.level["Z" if idx < 2 else "A", "Slow"],
                    e.clipped,
                )
            except ValueError as err:
                return self.warn(err)
        self.calInfo = (
            None
            if idx == 4
            else dict(
                method=methods[idx],
                utc=stamp(time.time()),
                reference=[94, 114, spin.value(), None][idx],
                offset=v,
            )
        )
        if not self.volatile:
            self.put(self.profile, self.calInfo)
        if self.volatile:
            self.tempOffset = None if idx == 4 else v
        else:
            self.put(self.calkey, None if idx == 4 else v)
        self.reset()

    def syncInputControls(self):
        op = self.audio.operation
        if op:
            self.inputTimer.start()
        else:
            self.inputTimer.stop()
        hardware = self.index is not None
        self.run.setEnabled(not (hardware and op in ("scan", "close")))
        self.record.setEnabled(not (hardware and op))
        self.refresh.setEnabled(self.log is None and not op and self.asioProbe is None)
        if self.timer.isActive():
            return
        status = {
            "scan": "Refreshing devices…",
            "open": "Opening input…",
            "close": "Closing input…",
        }.get(op, "No ASIO inputs" if self.noAsioInputs else "STOPPED")
        self.status.setText(status)

    def checkInput(self):
        operation = self.audio.operation
        try:
            result = self.audio.complete()
        except Exception as err:
            if self.exitPending:
                self.close()
                return
            if operation == "open":
                self.stop()
            elif operation == "scan":
                self.probeAsio()
                self.installDevices([])
            self.syncInputControls()
            if not self.timer.isActive():
                self.warn(err)
            else:
                self.status.setToolTip(str(err))
            return
        if result is None:
            if not self.timer.isActive() and time.monotonic() - self.audio.since > 2:
                self.status.setText("Waiting for driver…")
            return
        op, data = result
        if self.exitPending:
            self.close()
            return
        if op == "scan":
            self.driverReady = True
            self.probeAsio()
            self.installDevices(data)
        elif op == "open":
            self.timer.start(10)
            if self.recordPending:
                self.recordPending = False
                self.startlog()
        self.syncInputControls()

    def stop(self):
        self.timer.stop()
        if hasattr(self, "engine") and self.engine.peaks is not None:
            self.engine.clear_peaks()
            self.rta.update()
        self.recordPending = False
        self.audio.stop()
        self.run.setText("Start")
        if self.log:
            self.endlog()
        self.syncInputControls()

    def toggle(self):
        if self.timer.isActive() or self.audio.operation == "open":
            self.stop()
            return
        if self.audio.operation and self.index is not None:
            return
        self.reset()
        self.expected = 0
        self.origin = time.time()
        self.t = 0
        self.last = self.origin
        self.run.setText("Stop")
        if self.index is None:
            self.keepDemo = True
            self.status.setText("DEMO")
            self.timer.start(20)
        else:
            self.pending = self.audio.start(
                self.index,
                self.device.currentData()[1],
                self.ch.currentIndex(),
                self.rate,
                self.engine.packet,
            )
        self.syncInputControls()

    def synthetic(self, n=None):
        n = n or self.engine.n
        t = (np.arange(n) + self.t) / self.rate
        self.t += n
        # Continuous 125 Hz and 1 kHz references with a logarithmic upward sweep.
        u = t % 4
        k = np.log(8000 / 250) / 4
        phase = 2 * np.pi * 250 * np.expm1(k * u) / k
        taper = np.minimum(1, np.minimum(u, 4 - u) / 0.04)
        return (
            0.04 * np.sin(2 * np.pi * 125 * t)
            + 0.012 * np.sin(2 * np.pi * 1000 * t)
            + 0.08 * taper * np.sin(phase)
            + self.rng.normal(0, 1.8e-5, n)
        )

    def poll(self):
        try:
            now = time.time()
            if self.index == None:
                n = self.engine.packet
                count = min(100, int((now - self.origin) * self.rate - self.t) // n)
                if count <= 0:
                    return
                for _ in range(count):
                    x = self.synthetic(n)
                    self.consume(self.origin + self.t / self.rate, x)
            else:
                count = self.pending.qsize()
                if not count and time.monotonic() - self.pending.arrived <= 2:
                    return
                for _ in range(count):
                    t, x, bad, seq = self.pending.get_nowait()
                    if bad or seq != self.expected + 1:
                        # Count missing packets once. Callback timestamps also
                        # include any extra time lost during a driver stall.
                        elapsed = (seq - self.expected) * self.engine.packet
                        if self.packetTime is not None:
                            elapsed = max(
                                elapsed, round((t - self.packetTime) * self.rate)
                            )
                        lost = (
                            elapsed if bad or seq <= self.expected else elapsed - len(x)
                        )
                        if self.status.text() != "Input gap":
                            self.gap(t, "Input discontinuity", max(0, lost))
                            self.status.setText("Input gap")
                        elif lost > 0:
                            self.skipAudio(lost)
                    self.packetTime = max(t, self.packetTime or t)
                    if bad or seq <= self.expected:
                        self.expected = max(seq, self.expected)
                        continue
                    self.expected = seq
                    if self.status.text() != "LIVE":
                        self.status.setText("LIVE")
                    self.consume(t, x)
                if time.monotonic() - self.pending.arrived > 2:
                    raise RuntimeError(
                        "No audio received. Check the input and restart."
                    )
            self.display()
        except Exception as err:
            try:
                if self.log:
                    self.log.event(max(self.last, time.time()), "GAP · " + str(err))
            except OSError:
                pass
            finally:
                self.stop()
            self.warn(err)

    def skipAudio(self, missing):
        self.elapsedSamples += missing
        self.gapUntil = self.elapsedSamples + 10 * self.rate
        # Packetize holds the block after clipping. Those pending samples
        # have advanced the clock but haven't reached the FFT.
        held = len(self.engine.pending) if self.engine.over else 0
        self.engine.spectrogram.gap(missing + held)

    def gap(self, t, reason, missing=None):
        if self.log:
            self.log.event(max(self.last, t - 0.001), "GAP · " + reason)
        self.skipAudio(self.engine.packet if missing is None else missing)
        self.newEngine(recovering=True)

    def newEngine(self, *, recovering=False):
        previous = self.engine if recovering else None
        self.engine = Engine(
            self.rate,
            self.offset,
            self.specs[: self.count.currentIndex() + 1],
            spectrogram=previous.spectrogram if recovering else None,
        )
        self.engine.set_peak_hold(self.peakHold)
        if recovering:
            # Re-prime measurements without replacing the visual timeline.
            self.engine.clipped = previous.clipped
        else:
            self.elapsedSamples = self.gapUntil = 0
            self.packetTime = None
            self.configureHistory()
        self.reband()

    def consume(self, t, x):
        self.elapsedSamples += len(x)
        average = self.avg.currentText()
        tail = None
        if len(x) != self.engine.n:
            packet = self.engine.packetize(x, average, None)
            if packet is None:
                return
            x, tail = packet
        if self.engine.over and np.max(np.abs(x)) < 0.999:
            if self.log:
                self.log.event(max(self.last, t - 0.001), "GAP · Overload recovery")
            self.newEngine(recovering=True)
        self.last = t
        self.engine.feed(x, average, None, tail=tail)
        if self.log and t >= self.logStart:
            self.log.add(t, self.engine)

    def units(self, m):
        return (
            "%"
            if m.mode in ["NIOSH", "OSHA PEL"]
            else ("dBFS" if self.offset is None else "dB SPL")
        )

    def display(self):
        e = self.engine
        self.overload.setVisible(bool(e.clipped))
        self.overload.setText("Clip · Clear")
        for i, (m, (_, cfg, mx, num, fill, detail)) in enumerate(
            zip(e.meters, self.cards)
        ):
            v = e.preview.get((m.curve, m.mode), m.value)
            u = self.units(m)
            dose = u == "%"
            num.setText(
                "—"
                if v == None
                else (
                    "−∞"
                    if not dose and v - (self.offset or 0) <= -199
                    else format(v, ".3f" if dose else ".1f")
                )
            )
            limit = self.log.meta["limit"] if self.log else None
            alarm = u == "dB SPL" and limit != None and v != None and v >= limit
            pair = self.levelColors.get(self.colorKey(i))
            ink = "#dedbd6"
            if pair and not dose and v is not None:
                if v >= pair[1]:
                    ink = "#ff5c5c"
                elif v >= pair[0]:
                    ink = "#ffc04d"
            if alarm:
                ink = "#ff5c5c"
            if num.ink != ink:
                num.ink = ink
                num.update()
            high = max(m.maximum, m.preview_maximum)
            mx.setText("Max  " + (f"{high:.1f}" if np.isfinite(high) else "—"))
            fill.setValue(
                0
                if v == None
                else int(np.clip(v if dose else 100 + v - (self.offset or 0), 0, 100))
            )
            text = (
                "Dose estimate"
                if dose
                else "Sound pressure" if self.offset != None else "Digital level"
            )
            if dose and self.offset == None:
                text = "Calibration required"
            if m.mode == "Leq":
                k = len(m.window.data) // 10
                text = (
                    f"Filling   {k//60:02}:{k%60:02} / {m.window.capacity//600} min"
                    if len(m.window.data) < m.window.capacity
                    else "Rolling window"
                )
            if self.compact:
                if text.startswith("Filling"):
                    text = f"Filling {k//60:02}:{k%60:02}"
                elif text == "Calibration required":
                    text = "Calibrate first"
            separator = " · " if self.compact else "    ·    "
            detail.setText(u + (separator + text if dose or m.mode == "Leq" else ""))
        prior = getattr(self, "lastTicks", 0)
        frames = e.spectrogram.sequence
        self.seek.setMaximum(max(0, len(e.spectrogram.frames) - 1))
        if self.seek.value() and frames > prior:
            self.seek.setValue(self.seek.value() + frames - prior)
        self.lastTicks = frames
        seconds = self.elapsedSamples // self.rate
        self.footer.setText(
            "Input gap · meters restarted"
            if self.elapsedSamples < self.gapUntil
            else (
                "Synthetic input   ·   125 Hz + 1 kHz   ·   250 Hz – 8 kHz sweep"
                if self.index is None
                else ""
            )
        )
        self.clock.setText(
            ("●   RECORDING     " if self.log else "")
            + f"{seconds//3600:02}:{seconds//60%60:02}:{seconds%60:02}"
        )
        self.rta.update()
        if (
            frames != prior or self.water.cacheKey is None
        ) and self.water.frozen is None:
            self.water.update()

    def graph(self):
        if getattr(self, "graphPanel", None) is not None:
            self.graphPanel.raise_()
            self.graphPanel.activateWindow()
            return
        panel = self.graphPanel = QDialog(self, Qt.Tool)
        panel.setWindowTitle("Graph settings")
        panel.setAttribute(Qt.WA_DeleteOnClose)
        panel.finished.connect(lambda _: setattr(self, "graphPanel", None))
        layout = QGridLayout(panel)
        bounds = []
        for i, (key, choices) in enumerate(defaults.items()):
            title = "History duration" if key == "History s" else key
            label = QLabel(title)
            value = self.opts[key]
            if key in ("Top dBFS", "Bottom dBFS"):
                ctrl = DecimalInput()
                bounds.append((label, ctrl))
            elif isinstance(choices, list):
                ctrl = combo(choices, choices.index(value))
                ctrl.currentTextChanged.connect(
                    lambda v, k=key: self.graphChanged(k, v)
                )
            else:
                ctrl = IntegerInput()
                ctrl.setRange(*choices[1:])
                ctrl.setValue(value)
                ctrl.setSuffix(" s")
                ctrl.valueChanged.connect(lambda v, k=key: self.graphChanged(k, v))
            ctrl.setAccessibleName(title)
            row, col = divmod(i, 3)
            layout.addWidget(label, row * 2, col)
            layout.addWidget(ctrl, row * 2 + 1, col)
        (_, top), (_, bottom) = bounds

        def syncRange():
            units, high, low = rta_range(self.opts, self.offset)
            spl = units == "dB SPL"
            for (label, ctrl), name in zip(bounds, ("Top", "Bottom")):
                label.setText(f"{name} {units}")
                ctrl.setAccessibleName(label.text())
            with QSignalBlocker(top), QSignalBlocker(bottom):
                for ctrl in (top, bottom):
                    ctrl.setDecimals(2 if spl else 0)
                top.setRange(max(-200 if spl else -80, low + 1), 240 if spl else 30)
                bottom.setRange(-200, high - 1)
                top.setValue(high)
                bottom.setValue(low)

        def editRange():
            spl = rta_range(self.opts, self.offset)[0] == "dB SPL"
            if spl:
                self.graphChanged("SPL range", [top.value(), bottom.value()])
            else:
                for key, control in (("Top dBFS", top), ("Bottom dBFS", bottom)):
                    self.graphChanged(key, int(control.value()))
            top.setMinimum(max(-200 if spl else -80, bottom.value() + 1))
            bottom.setMaximum(top.value() - 1)

        panel.syncRange = syncRange
        syncRange()
        top.valueChanged.connect(editRange)
        bottom.valueChanged.connect(editRange)
        enabled = QCheckBox("RTA peak hold")
        enabled.setStyleSheet(
            "QCheckBox::indicator:unchecked {border: 1px solid #858890; border-radius: 3px;"
            "background: #1c1e22; width: 12px; height: 12px}"
        )
        enabled.setChecked(bool(self.peakHold))
        seconds = self.peakHold or self.get("rtaPeakDuration", 1)
        if seconds not in PEAK_HOLDS:
            seconds = 1
        hold = combo([f"{s} s" for s in PEAK_HOLDS], PEAK_HOLDS.index(seconds))
        hold.setAccessibleName("RTA peak hold duration")
        hold.setEnabled(enabled.isChecked())
        hold.setToolTip(
            "Hold each band’s peak before averaging, then fall at 20 dB/s. "
            "Changing the duration clears held peaks."
        )
        enabled.setToolTip(hold.toolTip())

        def changeHold():
            hold.setEnabled(enabled.isChecked())
            self.changePeakHold(
                PEAK_HOLDS[hold.currentIndex()] if enabled.isChecked() else 0
            )

        enabled.toggled.connect(changeHold)
        hold.currentIndexChanged.connect(changeHold)
        layout.addWidget(enabled, 4, 0)
        layout.addWidget(hold, 4, 1)
        done = button("Done", panel.accept, "primary")
        done.setAutoDefault(False)
        layout.addWidget(done, 4, 2)
        panel.adjustSize()
        panel.move(self.mapToGlobal(QPoint((self.width() - panel.width()) // 2, 10)))
        panel.show()

    def changePeakHold(self, seconds):
        if not seconds:
            self.put("rtaPeakDuration", self.peakHold)
        self.peakHold = seconds
        self.engine.set_peak_hold(self.peakHold)
        self.put("rtaPeakHold", self.peakHold)
        self.rta.update()

    def graphChanged(self, key, value):
        if value == self.opts.get(key):
            return
        self.opts[key] = value
        if key == "Scale" and getattr(self, "graphPanel", None):
            self.graphPanel.syncRange()
        self.put("plot", self.opts)
        self.water.update()
        self.rta.update()

    def sessionsFolder(self):
        return (
            Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation))
            / "Field Sessions"
        )

    def configureAlarm(self):
        if self.log:
            return
        limit, accepted = QInputDialog.getInt(
            self,
            "Recording alarm",
            "Shared limit in dB SPL (0 = off)\nOnly calibrated recordings use this alarm.",
            self.get("alarm", 0),
            0,
            160,
        )
        if accepted:
            self.put("alarm", limit)

    def startlog(self):
        if self.log:
            return self.endlog()
        if not self.timer.isActive():
            self.toggle()
            if self.audio.operation == "open":
                self.recordPending = True
                return
            if not self.timer.isActive():
                return
        try:
            folder = self.sessionsFolder()
            folder.mkdir(parents=True, exist_ok=True)
            name = time.strftime("Field-%Y%m%d-%H%M%S")
            attempt = 0
            while True:
                suffix = f"-{attempt}" if attempt else ""
                path = folder / (name + suffix + ".field")
                try:
                    self.begin(path, "", "", "", self.get("alarm", 0), automatic=True)
                    return
                except FileExistsError:
                    attempt += 1
        except (OSError, ValueError) as exc:
            self.warn(f"Could not start recording: {exc}")

    def begin(self, path, event, venue, operator, limit, *, automatic=False):
        if self.log or not self.timer.isActive():
            raise ValueError("Start input first")
        meta = dict(
            event=event,
            venue=venue,
            operator=operator,
            device=f"{self.device.currentText()} / {self.ch.currentText()} / {self.rate} Hz",
            cal=self.caltext(),
            version="Field 0.7",
            limit=(limit or None) if self.offset != None else None,
            labels=[title(s) for s in self.specs[: len(self.engine.meters)]],
            units=[self.units(m) for m in self.engine.meters],
            offset=self.offset,
            source=self.ident,
            calibration=self.calInfo,
            channel=self.ch.currentIndex() + 1,
            rate=self.rate,
            started=stamp(time.time()),
            preRollSeconds=self.engine.ticks / 10,
        )
        self.logStart = time.time()
        self.log = Log(path, meta)
        self.log.automatic = automatic
        if automatic:
            self.put("lastSession", str(path))
        self.record.setToolTip(str(path))
        self.lock(True)
        self.display()

    def lock(self, r):
        for w in [
            self.device,
            self.ch,
            self.cal,
            self.count,
            self.resetBtn,
            *[card[1] for card in self.cards],
        ]:
            w.setEnabled(not r)
        self.syncInputControls()
        self.alarmAction.setEnabled(not r)
        self.record.setText("■   End" if r else "●   Record")
        self.record.setObjectName("active" if r else "")
        self.record.setStyleSheet("color:#ff5c5c" if r else "")
        self.note.setVisible(r)

    def annotate(self):
        text, ok = QInputDialog.getText(self, "Session note", "Note")
        if ok and self.log:
            self.log.event(max(self.logStart, self.last), text[:100].replace("\n", " "))

    def endlog(self):
        log = self.log
        self.log = None
        self.lock(False)
        self.record.setToolTip("")
        self.display()
        try:
            if not log.hasRows:
                log.event(self.logStart, "Ended before first complete reading")
            log.close()
        except OSError as exc:
            self.warn(f"Session close failed: {exc}\nCheck {log.path}")
            return
        if log.automatic:
            self.finishSession(Path(log.path))

    def finishSession(self, source):
        # Capture is already a complete, reopenable .field file before any prompt.
        dialog = QDialog(self)
        dialog.setWindowTitle("Recording stopped")
        dialog.setFixedWidth(490)
        layout = QFormLayout(dialog)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.addRow(label("Recording stopped", "#f0eee9", 18))
        details = [QLineEdit() for _ in range(3)]
        for name, edit in zip(("Name", "Venue", "Operator"), details):
            edit.setMaxLength(48)
            edit.setPlaceholderText("Optional")
            layout.addRow(name, edit)
        location = label(
            f"Captured in {source}\nKeep original or close to leave this file unchanged.",
            size=12,
        )
        location.setWordWrap(True)
        location.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addRow(location)
        buttons = QDialogButtonBox()
        keep = buttons.addButton("Keep original", QDialogButtonBox.RejectRole)
        browse = buttons.addButton("Save as…", QDialogButtonBox.ActionRole)
        save = buttons.addButton("Save", QDialogButtonBox.AcceptRole)
        save.setObjectName("primary")
        save.setDefault(True)
        layout.addRow(buttons)
        keep.clicked.connect(dialog.reject)

        def write(destination):
            try:
                finalize(source, destination, *(edit.text() for edit in details))
            except (OSError, ValueError) as exc:
                self.warn(
                    f"Could not finalize the session: {exc}\nOriginal capture: {source}"
                )
                return
            self.put("lastSession", str(destination))
            dialog.accept()

        def choose():
            path = QFileDialog.getSaveFileName(
                dialog,
                "Save recording as",
                str(source),
                "Field (*.field)",
                options=QFileDialog.DontConfirmOverwrite,
            )[0]
            if path:
                write(
                    Path(path if path.lower().endswith(".field") else path + ".field")
                )

        save.clicked.connect(lambda: write(source))
        browse.clicked.connect(choose)
        dialog.exec()

    def reports(self):
        path = (
            self.log.path
            if self.log
            else QFileDialog.getOpenFileName(
                self,
                "Open session",
                self.get("lastSession", str(self.sessionsFolder())),
                "Field (*.field);;All files (*)",
            )[0]
        )
        if path:
            try:
                Report(self, path).exec()
            except Exception as err:
                self.warn(err)

    def closeEvent(self, event):
        if self.log and self.log.automatic:
            if (
                QMessageBox.question(
                    self,
                    "Recording in progress",
                    "End recording and close Field?\nThe capture will be kept even if you skip session details.",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                != QMessageBox.Yes
            ):
                event.ignore()
                return
        self.stop()
        if self.audio.operation:
            # Keep the event loop pumping until PortAudio can terminate safely.
            self.exitPending = True
            self.setEnabled(False)
            event.ignore()
            return
        self.asioTimer.stop()
        if self.audio.remote:
            self.audio.remote.dispose()
        self.audio.dispose()
        event.accept()


def main():
    app = QApplication(sys.argv)
    # Leave the packaged Mac Dock icon to AppKit and its asset catalog.
    use_qt_icon = sys.platform != "darwin" or not getattr(sys, "frozen", False)
    if use_qt_icon:
        icon = Path(__file__).resolve().parent / "icons" / "Field.ico"
        if getattr(__loader__, "archive", None):  # portable.py zipapp
            pixmap = QPixmap()
            pixmap.loadFromData(__loader__.get_data("icons/Field.ico"), "ICO")
            app.setWindowIcon(QIcon(pixmap))
        else:
            app.setWindowIcon(QIcon(str(icon)))
    smoke = "--smoke" in sys.argv
    if smoke:
        import tempfile

        temp = tempfile.TemporaryDirectory()
        QSettings.setDefaultFormat(QSettings.IniFormat)
        QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, temp.name)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    smoke = "--smoke" in sys.argv
    remote = None
    if sys.platform == "win32":
        import os
        from asio_host import AsioHost

        os.environ.pop("SD_ENABLE_ASIO", None)
        remote = AsioHost()
    w = Field(smoke or "--demo" in sys.argv, remote=remote)
    if "--spectrogram" in sys.argv:
        w.mode.setCurrentIndex(2)
    w.show()
    if smoke:

        def verify():
            try:
                if "--require-asio" in sys.argv and w.asioProbe is not None:
                    captureTimer.start(250)
                    return
                number = w.cards[0][3]
                assert (
                    Reading.family == "Kode Mono"
                    and QFontInfo(number.digits).family() == "Kode Mono"
                )
                assert (
                    Path(__file__).resolve().parent / "fonts/OFL.txt"
                ).is_file() or getattr(__loader__, "archive", None)
                if use_qt_icon:
                    assert not w.windowIcon().pixmap(32).isNull(), "Missing Field icon"
                if sys.platform == "win32" and app.platformName() == "windows":
                    if not all(w.fontMetrics().inFont(ch) for ch in "Field 0123456789"):
                        raise RuntimeError("Windows UI font cannot render meter labels")
                if getattr(sys, "frozen", False) and "--require-updater" in sys.argv:
                    assert w.updater.meta["version"] and w.updater.channel == "nightly"
                assert w.engine.ticks >= 10 and w.engine.avg is not None
                if "--require-driver" in sys.argv:
                    assert w.driverReady, "PortAudio discovery did not complete"
                if "--spectrogram" in sys.argv:
                    assert w.engine.spectrogram.sequence >= frame_count(4)
                    assert w.grab().save("Field-spectrogram.png")
                    w.mode.setCurrentIndex(0)
                    app.processEvents()
                assert w.grab().save("Field-live.png")
                if "--require-asio" in sys.argv:
                    assert w.asioReady, "Isolated ASIO discovery did not complete"
                if sys.stdout:
                    print("PASS: entry point, demo, FFT, Qt render", flush=True)
                w.close()
            except Exception:
                import traceback

                traceback.print_exc()
                app.exit(1)

        captureTimer = QTimer(w)
        captureTimer.setSingleShot(True)
        captureTimer.setTimerType(Qt.PreciseTimer)
        captureTimer.timeout.connect(verify)
        captureTimer.start(4450 if "--spectrogram" in sys.argv else 2300)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
