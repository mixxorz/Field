# SPDX-License-Identifier: GPL-3.0-or-later
import sys, queue, time, json, hashlib
from pathlib import Path
import numpy as np
from PySide6.QtWidgets import *
from PySide6.QtCore import *
from PySide6.QtGui import *
from engine import Engine, Meter, db
from reports import Report, Log, title, colors, stamp
from plots import Plot, HistoryPlot, orange
from spectrogram import DEFAULT_LEVELS, MAX_HISTORY

try:
    import sounddevice as sd
except (ImportError, OSError):
    sd = None

from update_ui import SoftwareUpdates
from controls import STYLE, Selector, IntegerInput, DecimalInput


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


defaults = {
    "RTA window": ["Detailed", "Quick"],
    "Axis": ["Log", "Third octave", "Linear"],
    "Style": ["Bars", "Line"],
    "Scale": ["Calibrated", "Digital"],
    "Width": (2, 1, 6),
    "Grid dB": (10, 3, 15),
    "Top dBFS": (0, -80, 30),
    "Target shift": (-40, -150, 100),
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
    layout.setVerticalSpacing(12)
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
        if k == "RTA window":
            control.setAccessibleName("RTA window")
            layout.addRow(k, control)
            layout.addRow(
                QLabel("Quick responds sooner. Detailed separates nearby low tones.")
            )
        elif k == "History s":
            # Keep the original settings key for existing profiles.
            layout.addRow(label("Spectrogram", "#f0eee9", 15))
            control.setSuffix(" s")
            control.setAccessibleName("History duration in seconds")
            layout.addRow("History duration", control)
            layout.addRow(
                QLabel(
                    f"1 to {MAX_HISTORY} seconds  ·  Older rows stay blank until filled"
                )
            )
        elif k:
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
            dialog.adjustSize()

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


def channel(data, ch):
    if data.ndim != 2 or not 0 <= ch < data.shape[1]:
        raise ValueError("Invalid channel")
    return data[:, ch].copy()


def calibration(ref, level, over):
    if over or not np.isfinite(level) or not -95 < level < 0 or not 40 <= ref <= 150:
        raise ValueError("A stable, unclipped reference signal is required.")
    result = ref - level
    if not 30 <= result <= 210:
        raise ValueError("Check microphone gain.")
    return result


class Field(QWidget):
    def __init__(self, demo=False):
        super().__init__()
        self.setWindowTitle("Field   /   Sound level & spectrum")
        self.resize(1320, 900)
        self.settings = QSettings(
            QSettings.IniFormat, QSettings.UserScope, "Field Audio", "Field"
        )
        self.demo = demo
        self.stream = None
        self.log = None
        self.cursor = None
        self.target = None
        self.correction = None
        self.rng = np.random.default_rng(21)
        self.opts = {k: v[0] for k, v in defaults.items()}
        old = self.get("plot", {})
        self.opts.update({k: v for k, v in old.items() if k in defaults})
        duration = self.opts["History s"]
        if type(duration) is not int or not 1 <= duration <= MAX_HISTORY:
            self.opts["History s"] = defaults["History s"][0]
        lo, hi = old.get("Floor"), old.get("Ceiling")
        if not (type(lo) is int and type(hi) is int and -150 <= lo < hi <= 10):
            lo, hi = DEFAULT_LEVELS
        self.opts.update(Floor=lo, Ceiling=hi)
        if old != self.opts:
            self.put("plot", self.opts)
        self.specs = self.get(
            "slots", [["A", "Slow", 15], ["A", "Leq", 15], ["A", "Leq", 60]]
        )
        self.traces = self.get("traces", [])
        target = self.get("target", None)
        if target is not None:
            self.target = np.array(target)
        layout = QVBoxLayout(self)
        self.setObjectName("workspace")
        layout.setContentsMargins(16, 10, 16, 10)
        layout.setSpacing(10)
        self.record = button("●   Record", self.startlog)
        self.note = button("Add note", self.annotate)
        self.note.hide()
        self.mode = QTabBar()
        self.mode.setAccessibleName("View")
        self.mode.setDrawBase(False)
        self.mode.setExpanding(False)
        for name in ("Split", "RTA", "Spectrogram", "Meters"):
            self.mode.addTab(name)
        self.count = combo(["1-up", "2-up", "3-up"], self.get("count", 2))
        self.count.setAccessibleName("SPL meter layout")
        self.count.setToolTip("SPL meter layout")
        self.run = button("Start", self.toggle, "primary")
        self.status = label("STOPPED", "#aaaeb6", 12)
        self.updateButton = button("Updates")
        self.updateButton.setAccessibleName("Check for Updates")
        self.updater = SoftwareUpdates(self)
        self.updateButton.clicked.connect(self.updater.open_panel)
        top = row(
            layout,
            Mark(),
            label("FIELD   ", "#f1efec", 19),
            self.mode,
            None,
            self.status,
            self.run,
            self.note,
            self.record,
            button("Reports", self.reports),
            self.updateButton,
        )
        top.setSpacing(10)
        self.device = combo([])
        self.device.setMaximumWidth(360)
        self.device.currentTextChanged.connect(self.device.setToolTip)
        self.device.setMinimumWidth(206)
        self.device.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.device.setMinimumContentsLength(23)
        self.ch = combo([])
        self.rateLabel = label("", "#a6abb3", 12)
        self.badge = label("", orange, 12)
        self.cal = button("Calibrate", self.calibrate)
        self.overload = button("No clip", self.clearclip)
        self.overload.setMinimumWidth(112)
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
        self.meterline = QHBoxLayout()
        layout.addLayout(self.meterline)
        for i in range(3):
            frame = QFrame()
            frame.setObjectName("card")
            box = QVBoxLayout(frame)
            box.setContentsMargins(16, 7, 16, 12)
            box.setSpacing(5)
            cfg = button("", lambda checked=False, i=i: self.configure(i), "metric")
            cfg.setToolTip(f"Configure meter {i+1}")
            mx = button("Max  —", lambda checked=False, i=i: self.resetmax(i))
            mx.setToolTip("Reset maximum")
            row(box, cfg, None, mx)
            number = label("—", "#dedbd6", 66)
            number.setAlignment(Qt.AlignCenter)
            box.addStretch()
            box.addWidget(number)
            box.addStretch()
            fill = QProgressBar()
            fill.setTextVisible(False)
            fill.setStyleSheet("QProgressBar::chunk{background:" + colors[i] + "}")
            detail = label("", "#aaafb7", 12)
            detail.setAlignment(Qt.AlignCenter)
            box.addWidget(detail)
            box.addSpacing(3)
            box.addWidget(fill)
            self.cards.append((frame, cfg, mx, number, fill, detail))
            self.meterline.addWidget(frame, 1)
        self.panel = QWidget()
        self.panel.setStyleSheet(".QWidget {background:transparent}")
        plots = QVBoxLayout(self.panel)
        plots.setContentsMargins(0, 0, 0, 0)
        self.band = combo(
            ["1/48 oct", "1/24 oct", "1/12 oct", "1/6 oct", "1/3 oct", "1 oct"],
            self.get("band", 2),
        )
        self.avg = combo(["Fast", "Slow", "None"], self.get("avg", 0))
        self.live = button("Live", role="toggle")
        self.live.setCheckable(True)
        self.live.setChecked(True)
        self.capture = button("Capture", self.snap)
        self.library = button("Traces", self.manage)
        self.curves = button("Curves", self.curve)
        self.rtaLine = section(plots)
        self.spectrumTitle = label("RTA  ", "#f1efec", 15)
        self.settingsBtn = button("Graph settings", self.graph)
        populate(
            self.rtaLine,
            self.spectrumTitle,
            self.band,
            label("Average", size=12),
            self.avg,
            self.live,
            None,
            self.capture,
            self.library,
            self.curves,
            self.settingsBtn,
        )
        self.rta = Plot(self)
        self.water = HistoryPlot(self)
        plots.addWidget(self.rta, 1)
        self.timeline = QFrame()
        self.timeline.setObjectName("section")
        line = QHBoxLayout(self.timeline)
        line.setContentsMargins(12, 6, 12, 6)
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
        self.specCurves = button("Curves", self.curve)
        populate(
            line,
            label("Spectrogram  ", "#f1efec", 15),
            self.ppo,
            self.hold,
            None,
            label("History", size=12),
            self.seek,
            button("Latest", self.latest),
            button("Save PNG", self.saveSpectrum),
            self.specCurves,
            self.specSettings,
        )
        self.divider = QWidget()
        self.divider.setFixedHeight(10)
        plots.addWidget(self.divider)
        plots.addWidget(self.timeline)
        plots.addWidget(self.water, 1)
        plots.setSpacing(0)
        self.rtaLine.parentWidget().setFixedHeight(42)
        self.timeline.setFixedHeight(42)
        layout.addWidget(self.panel, 1)
        self.footer = label("", size=12)
        self.clock = label("", orange, 12)
        self.clock.setMinimumWidth(330)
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
        self.scan()
        if demo:
            self.toggle()

    def get(self, k, d):
        return json.loads(self.settings.value(k, json.dumps(d)))

    def put(self, k, v):
        self.settings.setValue(k, json.dumps(v))
        self.settings.sync()

    def warn(self, msg):
        QMessageBox.warning(self, "Field", str(msg))

    def scan(self, refresh=False):
        self.stop()
        self.device.blockSignals(True)
        self.device.clear()
        if sd:
            try:
                if refresh and hasattr(sd, "_terminate"):
                    if sd._initialized:
                        sd._terminate()
                    sd._initialize()
                for d in sd.query_devices():
                    if d["max_input_channels"]:
                        name = (
                            sd.query_hostapis(d["hostapi"])["name"] + " / " + d["name"]
                        )
                        if int(d["default_samplerate"]) not in (
                            32000,
                            44100,
                            48000,
                            88200,
                            96000,
                            176400,
                            192000,
                        ):
                            continue
                        self.device.addItem(
                            name,
                            (
                                d["index"],
                                d["max_input_channels"],
                                int(d["default_samplerate"]),
                            ),
                        )
            except Exception as err:
                self.warn(err)
        names = [self.device.itemText(i) for i in range(self.device.count())]
        self.ambiguous = {i for i, n in enumerate(names) if names.count(n) > 1}
        for i in self.ambiguous:
            self.device.setItemText(
                i, names[i] + " #" + str(self.device.itemData(i)[0])
            )
        self.device.addItem("Demo signal · synthetic", (None, 1, 48000))
        idx = self.device.findText(self.get("device", ""))
        self.device.setCurrentIndex(
            self.device.count() - 1
            if (self.demo and not refresh) or (idx < 0 and self.get("device", ""))
            else max(0, idx)
        )
        self.device.blockSignals(False)
        self.select()

    def select(self):
        self.stop()
        self.index, n, self.rate = self.device.currentData()
        self.ch.blockSignals(True)
        self.ch.clear()
        self.ch.addItems(["Ch " + str(i + 1) for i in range(n)])
        self.channelkey = "channels/" + key(self.device.currentText(), 0, self.rate)
        fallback = (
            self.get("channel", 0)
            if self.device.currentText() == self.get("device", "")
            else 0
        )
        self.ch.setCurrentIndex(
            min(n - 1, self.get(self.channelkey, fallback))
            if self.device.currentIndex() not in self.ambiguous
            else 0
        )
        self.ch.blockSignals(False)
        self.correction = None
        self.change()

    def change(self):
        self.stop()
        self.ident = key(self.device.currentText(), self.ch.currentIndex(), self.rate)
        self.calkey = "offset/" + self.ident
        self.profile = "profile/" + self.ident
        self.volatile = self.device.currentIndex() in self.ambiguous
        self.tempOffset = None
        correction = self.get("mic/" + self.ident, None) if not self.volatile else None
        self.correction = None if correction is None else np.array(correction)
        if self.index != None:
            if not self.volatile:
                self.put(self.channelkey, self.ch.currentIndex())
            self.put("device", self.device.currentText())
        self.rateLabel.setText(f"{self.rate/1000:g} kHz")
        self.calInfo = self.get(self.profile, None) if not self.volatile else None
        self.reset()

    def changeCount(self):
        self.put("count", self.count.currentIndex())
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

    def saveSpectrum(self):
        img = self.water.grab()
        path = QFileDialog.getSaveFileName(
            self, "Save spectrogram", "Spectrogram.png", "PNG (*.png)"
        )[0]
        if path and not img.save(path, "PNG"):
            self.warn("Could not write image.")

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
        self.panel.setVisible(idx != 3)
        self.rta.setVisible(idx in (0, 1))
        self.water.setVisible(idx in (0, 2))
        self.divider.setVisible(idx == 0)
        self.timeline.setVisible(idx in (0, 2))
        self.rtaLine.parentWidget().setVisible(idx != 2)
        self.specSettings.setVisible(idx == 2)
        self.specCurves.setVisible(idx == 2)
        for i, (frame, cfg, mx, num, *_) in enumerate(self.cards):
            frame.setVisible(i < len(self.engine.meters))
            cfg.setText(title(self.specs[i]) + "   ▾")
            num.setStyleSheet(
                "color:#dedbd6;font-weight:600;font-size:"
                + str(
                    (102 if len(self.engine.meters) == 3 else 134) if idx == 3 else 62
                )
                + "px"
            )

    def configure(self, i):
        c, m, n = self.specs[i]
        modes = ["Slow", "Fast", "Peak", "Leq", "NIOSH", "OSHA PEL"]
        opts = form(
            self,
            "Meter " + str(i + 1),
            {
                "Response": combo(modes, modes.index(m)),
                "Weighting": combo(list("ACZ"), "ACZ".index(c)),
                "Leq window (minutes)": (n, 1, 120),
                "Exposure": QLabel("A Slow only · estimate"),
            },
        )
        if opts:
            self.specs[i] = [
                opts["Weighting"],
                opts["Response"],
                opts["Leq window (minutes)"],
            ]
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
            if not self.timer.isActive() or e.ticks < 50:
                return self.warn("Run the input for at least 5 seconds.")
            if len(e.calhistory) < 50 or any(r[2] for r in e.calhistory):
                return self.warn("Wait for five clean seconds after an overload.")
            if idx < 2 and np.ptp(np.asarray(e.calhistory)[:, 0]) > 0.5:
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

    def stop(self):
        if self.log:
            self.endlog()
        self.timer.stop()
        if self.stream:
            self.stream.close()
            self.stream = None
        self.run.setText("Start")
        self.status.setText("STOPPED")

    def toggle(self):
        if self.timer.isActive():
            self.stop()
            return
        self.reset()
        self.pending = queue.Queue(160)  # retain 3.2 seconds across UI stalls
        self.sequence = 0
        self.expected = 0
        self.dropped = False
        self.origin = time.time()
        self.t = 0
        self.last = self.origin
        self.last_adc = None
        self.arrived = time.monotonic()
        if self.index != None:
            ch = self.ch.currentIndex()

            clockOrigin = None

            def callback(data, frames, timing, status):
                nonlocal clockOrigin
                if clockOrigin is None:
                    clockOrigin = time.time() - timing.currentTime
                try:
                    self.arrived = time.monotonic()
                    self.sequence += 1
                    timestamp = (
                        clockOrigin + timing.inputBufferAdcTime + frames / self.rate
                        if timing.inputBufferAdcTime > 0
                        else time.time()
                    )
                    self.pending.put_nowait(
                        (
                            timestamp,
                            channel(data, ch),
                            bool(status),
                            self.sequence,
                        )
                    )
                except queue.Full:
                    pass

            try:
                count = ch + 1
                if hasattr(sd, "check_input_settings"):
                    for candidate in dict.fromkeys(
                        [count, max(2, count), self.device.currentData()[1]]
                    ):
                        if candidate > self.device.currentData()[1]:
                            continue
                        try:
                            sd.check_input_settings(
                                device=self.index,
                                channels=candidate,
                                samplerate=self.rate,
                                dtype="float32",
                            )
                        except Exception:
                            continue
                        count = candidate
                        break
                    else:
                        raise RuntimeError(
                            "Unsupported channel layout. Check interface settings."
                        )
                settings = dict(
                    device=self.index,
                    samplerate=self.rate,
                    channels=count,
                    blocksize=self.engine.packet,
                    dtype="float32",
                    callback=callback,
                )
                try:
                    self.stream = sd.InputStream(latency="low", **settings)
                except sd.PortAudioError:
                    # Some hosts reject a low-latency request at this rate.
                    self.stream = sd.InputStream(**settings)
                self.stream.start()
            except Exception as err:
                self.stop()
                self.warn(err)
                return
        self.status.setText("DEMO" if self.index == None else "LIVE")
        self.run.setText("Stop")
        self.timer.start(20 if self.index is None else 10)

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
                if not count and time.monotonic() - self.arrived <= 2:
                    return
                for _ in range(count):
                    t, x, bad, seq = self.pending.get_nowait()
                    self.dropped = seq != self.expected + 1
                    self.expected = seq
                    if (
                        bad
                        or self.dropped
                        or self.last_adc is not None
                        and (
                            t - self.last_adc > len(x) / self.rate + 0.059
                            or t <= self.last_adc
                        )
                    ):
                        if self.last_adc is not None and t <= self.last_adc:
                            raise ValueError(
                                "Input clock moved backwards. Restart the device."
                            )
                        self.gap(t, "Input discontinuity")
                        self.dropped = False
                    self.last_adc = t
                    self.consume(t, x)
                if time.monotonic() - self.arrived > 2:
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

    def gap(self, t, reason):
        if self.log:
            self.log.event(max(self.last, t - 0.001), "GAP · " + reason)
        self.seek.setValue(0)
        self.newEngine()

    def newEngine(self):
        self.engine = Engine(
            self.rate, self.offset, self.specs[: self.count.currentIndex() + 1]
        )
        if self.opts["RTA window"] == "Quick":
            self.engine.set_window(True)
        self.configureHistory()
        self.reband()

    def consume(self, t, x):
        average = self.avg.currentText()
        tail = None
        if len(x) != self.engine.n:
            packet = self.engine.packetize(x, average, self.correction)
            if packet is None:
                return
            x, tail = packet
        if self.engine.over and np.max(np.abs(x)) < 0.999:
            latch = self.engine.clipped
            self.gap(t, "Overload recovery")
            self.engine.clipped = latch
        self.last = t
        self.engine.feed(x, average, self.correction, tail=tail)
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
        self.overload.setStyleSheet("color:#ff5c5c" if e.clipped else "")
        for m, (_, cfg, mx, num, fill, detail) in zip(e.meters, self.cards):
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
            if num.property("alarm") != alarm:
                num.setProperty("alarm", alarm)
                num.setStyleSheet(
                    num.styleSheet().replace("#dedbd6", "#ff5c5c")
                    if alarm
                    else num.styleSheet().replace("#ff5c5c", "#dedbd6")
                )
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
            detail.setText(u + ("    ·    " + text if dose or m.mode == "Leq" else ""))
        prior = getattr(self, "lastTicks", 0)
        frames = e.spectrogram.sequence
        self.seek.setMaximum(max(0, len(e.spectrogram.frames) - 1))
        if self.seek.value() and frames > prior:
            self.seek.setValue(self.seek.value() + frames - prior)
        self.lastTicks = frames
        self.capture.setEnabled(e.avg is not None)
        self.footer.setText(
            (
                "Synthetic input    ·    125 Hz + 1 kHz    ·    250 Hz – 8 kHz sweep"
                if self.index == None
                else "Input "
                + str(self.index)
                + "   ·   Verify calibration after gain changes"
            )
            + ("     /     Mic correction on" if self.correction is not None else "")
            + ("     /     Target on" if self.target is not None else "")
        )
        self.clock.setText(
            ("●   RECORDING     " if self.log else "")
            + f"{e.ticks//36000:02}:{e.ticks//600%60:02}:{e.ticks//10%60:02}"
        )
        self.rta.update()
        if (
            frames != prior or self.water.cacheKey is None
        ) and self.water.frozen is None:
            self.water.update()

    def graph(self):
        fields = {
            k: (
                combo(v, v.index(self.opts[k]))
                if isinstance(v, list)
                else (self.opts[k], *v[1:])
            )
            for k, v in defaults.items()
        }
        opts = form(self, "Graph settings", fields)
        if opts:
            if opts["RTA window"] != self.opts["RTA window"]:
                self.engine.set_window(opts["RTA window"] == "Quick")
                self.capture.setEnabled(False)
            self.opts.update(opts)
            self.put("plot", self.opts)
            self.water.update()
            self.rta.update()

    def snap(self):
        if self.engine.avg is None:
            return
        f = self.engine.centers.copy()
        v = db(self.engine.avg)
        name, ok = QInputDialog.getText(
            self, "Capture", "Trace name", text="Trace " + str(len(self.traces) + 1)
        )
        if ok:
            self.addtrace(name, f, v)

    def addtrace(self, name, f, v):
        self.traces.append(
            dict(
                name=name,
                f=list(map(float, f)),
                v=list(map(float, v)),
                show=True,
                shift=0,
                color=["#2c9dff", "#d285ff", "#56dcb4", "#ff6464"][
                    len(self.traces) % 4
                ],
            )
        )
        self.put("traces", self.traces)
        self.update()

    def loadpairs(self):
        path = QFileDialog.getOpenFileName(self, "Frequency (Hz), level (dB)")[0]
        if not path:
            return
        pairs = []
        try:
            for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
                try:
                    f, v = map(float, line.replace(",", " ").split()[:2])
                except ValueError:
                    continue
                if (
                    not np.isfinite(f + v)
                    or f <= 0
                    or abs(v) > 300
                    or pairs
                    and f <= pairs[-1][0]
                ):
                    raise ValueError("Expected ascending positive Hz and finite dB.")
                pairs.append((f, v))
            if len(pairs) < 2:
                raise ValueError("Need two or more frequency and level pairs.")
            return np.array(pairs).T
        except Exception as err:
            self.warn(err)

    def curve(self):
        choices = [
            "Load target",
            "Cinema X · approximate",
            "Clear target",
            "Load mic correction",
            "Clear mic correction",
        ]
        name, ok = QInputDialog.getItem(
            self,
            "Curves",
            "RTA and spectrogram · additive dB correction",
            choices,
            0,
            False,
        )
        if not ok:
            return
        idx = choices.index(name)
        if idx in [0, 3]:
            pairs = self.loadpairs()
            if pairs is None:
                return
        if idx == 0:
            self.target = pairs
        elif idx == 1:
            self.target = np.array([[20, 50, 2000, 10000, 20000], [-8, 0, 0, -7, -13]])
        elif idx == 2:
            self.target = None
        else:
            self.correction = pairs if idx == 3 else None
            if not self.volatile:
                self.put(
                    "mic/" + self.ident,
                    None if self.correction is None else self.correction.tolist(),
                )
            self.configureHistory()
            self.reband()
        self.put("target", None if self.target is None else self.target.tolist())
        self.display()

    def manage(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Trace library")
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.addWidget(label("Trace library", "#f1efec", 18))
        lst = QListWidget()
        lst.setSelectionMode(QAbstractItemView.ExtendedSelection)
        layout.addWidget(lst)

        def redraw():
            lst.clear()
            for i, t in enumerate(self.traces):
                item = QListWidgetItem(
                    ("●  " if t["show"] else "○  ")
                    + t["name"]
                    + f"    {t['shift']:+g} dB"
                )
                item.setForeground(QColor(t["color"]))
                lst.addItem(item)
            self.put("traces", self.traces)
            self.update()

        def action(name):
            ids = sorted([lst.row(it) for it in lst.selectedItems()])
            if name == "Average shown":
                ids = [i for i, t in enumerate(self.traces) if t["show"]]
                if len(ids) < 2:
                    return self.warn("Show two or more traces.")
            if name == "Import":
                vals = self.loadpairs()
                if vals is not None:
                    self.addtrace("Imported", *vals)
            elif ids:
                t = self.traces[ids[0]]
                if name == "Edit":
                    opts = form(
                        dialog,
                        "Trace",
                        {"Name": t["name"], "Offset dB": (t["shift"], -150, 150)},
                    )
                    if opts:
                        t.update(name=opts["Name"], shift=opts["Offset dB"])
                if name == "Toggle":
                    for i in ids:
                        self.traces[i]["show"] = not self.traces[i]["show"]
                if name == "Delete":
                    for i in ids[::-1]:
                        self.traces.pop(i)
                if name == "Average shown":
                    f = t["f"]
                    traces = [self.traces[i] for i in ids]
                    if any(tr["f"] != f for tr in traces):
                        return self.warn("Match banding first.")
                    method, ok = QInputDialog.getItem(
                        dialog,
                        "Spatial average",
                        "Average shown traces",
                        ["Power", "Decibel"],
                        0,
                        False,
                    )
                    if not ok:
                        return
                    vals = np.array([tr["v"] for tr in traces])
                    self.addtrace(
                        method + " mean",
                        f,
                        (
                            db(np.mean(10 ** (vals / 10), axis=0))
                            if method == "Power"
                            else vals.mean(axis=0)
                        ),
                    )
                if name == "Export":
                    path = QFileDialog.getSaveFileName(dialog, "Export", "Trace.csv")[0]
                    if path:
                        try:
                            np.savetxt(
                                path,
                                np.array([t["f"], t["v"]]).T,
                                delimiter=",",
                                header="Hz,dBFS",
                            )
                        except OSError as exc:
                            self.warn(exc)
            redraw()

        row(
            layout,
            *[
                button(n, lambda checked=False, n=n: action(n))
                for n in [
                    "Toggle",
                    "Edit",
                    "Average shown",
                    "Import",
                    "Export",
                    "Delete",
                ]
            ],
        )
        redraw()
        dialog.exec()

    def startlog(self):
        if self.log:
            return self.endlog()
        if not self.timer.isActive():
            return self.warn("Start the input before recording.")
        opts = form(
            self,
            "New session",
            {
                "Event": "Sound check",
                "Venue": "",
                "Operator": "",
                "Alarm dB SPL (0 = off)": (0, 0, 160),
            },
        )
        if not opts:
            return
        path = QFileDialog.getSaveFileName(
            self,
            "New session file",
            time.strftime("Field-%Y%m%d-%H%M%S.field"),
            "Field (*.field)",
        )[0]
        if not path:
            return
        if not path.lower().endswith(".field"):
            path += ".field"
        try:
            self.begin(path, *opts.values())
        except (OSError, ValueError) as exc:
            self.warn(exc)

    def begin(self, path, event, venue, operator, limit):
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
        self.lock(True)
        self.display()

    def lock(self, r):
        for w in [
            self.device,
            self.ch,
            self.refresh,
            self.cal,
            self.count,
            self.resetBtn,
            *[card[1] for card in self.cards],
        ]:
            w.setEnabled(not r)
        self.record.setText("■   End log" if r else "●   Record")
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
        try:
            log.close()
        except OSError as exc:
            self.warn("Session close failed: " + str(exc))
        self.display()

    def reports(self):
        path = (
            self.log.path
            if self.log
            else QFileDialog.getOpenFileName(
                self, "Open session", "", "Field (*.field);;All files (*)"
            )[0]
        )
        if path:
            try:
                Report(self, path).exec()
            except Exception as err:
                self.warn(err)

    def closeEvent(self, event):
        self.stop()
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
    w = Field(smoke or "--demo" in sys.argv)
    if "--spectrogram" in sys.argv:
        w.mode.setCurrentIndex(2)
    w.show()
    if smoke:

        def verify():
            try:
                if use_qt_icon:
                    assert not w.windowIcon().pixmap(32).isNull(), "Missing Field icon"
                if sys.platform == "win32" and app.platformName() == "windows":
                    if not all(w.fontMetrics().inFont(ch) for ch in "Field 0123456789"):
                        raise RuntimeError("Windows UI font cannot render meter labels")
                if getattr(sys, "frozen", False) and "--require-updater" in sys.argv:
                    assert w.updater.meta["version"] and w.updater.channel == "nightly"
                assert w.engine.ticks >= 10 and w.engine.avg is not None
                if "--require-driver" in sys.argv:
                    assert sd is not None, "PortAudio was not bundled"
                    sd.query_devices()
                if "--spectrogram" in sys.argv:
                    assert w.engine.spectrogram.sequence >= 51
                    assert w.grab().save("Field-spectrogram.png")
                    w.mode.setCurrentIndex(0)
                    app.processEvents()
                assert w.grab().save("Field-live.png")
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
