# SPDX-License-Identifier: GPL-3.0-or-later
import csv, json, time, os, shutil, tempfile
from pathlib import Path
from datetime import datetime, timezone
import numpy as np
from PySide6.QtWidgets import *
from PySide6.QtGui import *
from PySide6.QtCore import *
from controls import DecimalInput
from plots import orange, gray

colors = [orange, "#41bdff", "#71ddaa", "#cba4ff", "#ff9cb2", "#f1d35b"]


def stamp(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="milliseconds")


def title(spec):
    c, m, n = spec
    return (
        f"L{c}eq {n} min"
        if m == "Leq"
        else (f"{c} · {m}" if m in ["Slow", "Fast", "Peak"] else m + " · A Slow")
    )


def session_title(meta):
    fields = (meta.get(k, "").strip() for k in ("event", "venue", "operator"))
    return "    ·    ".join(filter(None, fields)) or "Session report"


def finalize(source, destination, event, venue, operator):
    """Rewrite only the header. Keep the flushed capture until a durable copy exists."""
    source, destination = Path(source), Path(destination)

    def copy(out):
        with source.open("rb") as original:
            meta = json.loads(original.readline())
            meta.update(
                event=event.strip(), venue=venue.strip(), operator=operator.strip()
            )
            out.write((json.dumps(meta, ensure_ascii=False) + "\n").encode())
            shutil.copyfileobj(original, out)
        out.flush()
        os.fsync(out.fileno())

    if destination == source:
        tmp = tempfile.NamedTemporaryFile(dir=source.parent, delete=False)
        path = Path(tmp.name)
        try:
            with tmp:
                copy(tmp)
            path.replace(source)
        finally:
            path.unlink(missing_ok=True)
    else:
        # Exclusive creation also covers a collision after the file picker closes.
        with destination.open("xb") as out:
            try:
                copy(out)
            except Exception:
                out.close()
                destination.unlink(missing_ok=True)
                raise
        source.unlink()


class Log:
    def __init__(self, path, metadata):
        self.path = path
        self.file = open(path, "x", encoding="utf8", buffering=1)
        self.meta = metadata
        self.write(metadata)
        self.hasRows = False

    def write(self, row):
        self.file.write(json.dumps(row, allow_nan=False, ensure_ascii=False) + "\n")
        self.hasRows = True

    def add(self, t, e):
        values = [
            None if m.value is None else round(float(m.value), 5) for m in e.meters
        ]
        warming = [
            m.mode == "Leq" and len(m.window.data) < m.window.capacity for m in e.meters
        ]
        alarm = [
            i + 1
            for i, v in enumerate(values)
            if v is not None
            and not e.over
            and self.meta["limit"] is not None
            and self.meta["units"][i] == "dB SPL"
            and v >= self.meta["limit"]
        ]
        self.write([t, values, warming, bool(e.over), alarm, ""])

    def event(self, t, text):
        self.write([t, [], [], False, [], text])

    def close(self):
        self.file.close()


def read(path):
    with open(path, encoding="utf8") as f:
        meta = json.loads(next(f))
        rows = [json.loads(s) for s in f if s.endswith("\n")]
    if not rows:
        raise ValueError("No samples in session")
    if not 1 <= len(meta["labels"]) <= 6 or not all(
        len(row) == 6 and np.isfinite(row[0]) for row in rows
    ):
        raise ValueError("Invalid session")
    return meta, rows


def safe(v):
    return (
        "'" + v
        if isinstance(v, str) and v.startswith(("=", "+", "-", "@", "\t", "\r"))
        else v
    )


def reduce_points(data, start, span, breaks=()):
    from bisect import bisect_right

    # Plot bucket endpoints and extrema, never bridging missing readings.
    out = []
    group = []
    bucket = -1

    def flush():
        if not group:
            return
        indices = sorted(
            {
                0,
                len(group) - 1,
                min(range(len(group)), key=lambda i: group[i][1]),
                max(range(len(group)), key=lambda i: group[i][1]),
            }
        )
        out.extend(group[i] for i in indices)

    for sample in data:
        k = int((sample[0] - start) * 1500 / span)
        cut = (
            not group
            or not 0 < sample[0] - group[-1][0] < 0.16
            or bisect_right(breaks, sample[0]) != bisect_right(breaks, group[-1][0])
        )
        if k != bucket or cut:
            flush()
            group = []
            bucket = k
        group.append((*sample, cut))
    flush()
    return out


class Chart(QWidget):
    def setRange(self, rows):
        self.rows = rows
        self.start = rows[0][0]
        self.span = max(0.1, rows[-1][0] - self.start)
        self.series = []
        self.markers = [(r[0], r[3], r[5]) for r in rows if r[3] or r[5]]
        self.summary = []
        for i, name in enumerate(self.meta["labels"]):
            data = [
                (t, v[i], warm[i], i + 1 in alarm)
                for t, v, warm, over, alarm, note in rows
                if v and v[i] != None and not over
            ]
            vals = np.asarray([d[1] for d in data])
            if data:
                self.summary.append(
                    (
                        np.percentile(vals, [90, 50, 10, 100]),
                        sum(int(d[3]) for d in data),
                        vals.min(),
                        vals.max(),
                    )
                )
            else:
                self.summary.append(None)
            breaks = [t for t, _, note in self.markers if note.startswith("GAP")]
            self.series.append(reduce_points(data, self.start, self.span, breaks))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            self.draw(p, self.width(), self.height())
        finally:
            p.end()

    def draw(self, p, w, h, indices=None):
        p.fillRect(0, 0, w, h, QColor("#101113"))

        def label(x, y, t, c="#dedbd6", size=14):
            font = p.font()
            font.setPixelSize(size)
            p.setFont(font)
            p.setPen(QColor(c))
            p.drawText(
                int(x),
                int(y),
                p.fontMetrics().elidedText(
                    str(t), Qt.ElideRight, max(1, int(w - x - 4))
                ),
            )

        def line(x, y, X, Y, c="#2a2a2e", width=1):
            p.setPen(QPen(QColor(c), width))
            p.drawLine(QPointF(x, y), QPointF(X, Y))

        m = self.meta
        label(
            20,
            29,
            session_title(m),
            orange,
            18,
        )
        label(20, 55, m["device"] + "    ·    " + m["cal"] + "    ·    " + m["version"])
        label(
            20,
            79,
            stamp(self.start)[:23].replace("T", " ")
            + "    —    "
            + stamp(self.rows[-1][0])[:23].replace("T", " ")
            + "     UTC",
            gray,
        )
        limit = m["limit"]
        overload = sum(bool(r[3]) for r in self.rows)
        gaps = sum(r[5].startswith("GAP") for r in self.rows)
        label(
            20,
            103,
            f"Gaps  {gaps}     ·     Overloads excluded  {overload}     ·     Alarm  "
            + (f"{limit} dB SPL" if limit != None else "off")
            + "     ·     Dotted baseline = Leq filling",
            gray,
            13,
        )
        ids = list(range(len(self.series))) if indices is None else indices
        step = (h - 140) / len(ids)
        x = lambda t: 65 + (w - 110) * (t - self.start) / self.span
        for j, i in enumerate(ids):
            pos = 120 + j * step
            c = colors[i]
            data = self.series[i]
            label(20, pos + 15, m["labels"][i] + "   ·   " + m["units"][i], c, 16)
            if not data:
                label(66, pos + 51, "No valid readings", gray)
                continue
            stats, exceeded, minimum, maximum = self.summary[i]
            fmt = ".3f" if m["units"][i] == "%" else ".1f"
            spacing = (w - 250) / 6
            for n, (key, value) in enumerate(zip(("L10", "L50", "L90", "Max"), stats)):
                left = 240 + n * spacing
                label(left, pos + 15, key, gray, 13)
                label(left + 39, pos + 15, f"{value:{fmt}}")
            if limit is not None and m["units"][i] == "dB SPL":
                label(
                    240 + 4 * spacing,
                    pos + 15,
                    f"Above limit   {exceeded} samples",
                    gray,
                    13,
                )
            pad = max(0.001 if fmt == ".3f" else 1, (maximum - minimum) * 0.1)
            lo, hi = minimum - pad, maximum + pad
            y = lambda v: pos + 33 + (hi - v) / (hi - lo) * (step - 60)
            for v in ([lo, hi] if step < 100 else [lo, (hi + lo) / 2, hi]):
                line(65, y(v), w - 45, y(v))
                label(8, y(v) + 4, f"{v:{fmt}}", gray, 12)
            if limit != None and m["units"][i] == "dB SPL" and lo < limit < hi:
                line(65, y(limit), w - 45, y(limit), "#c45252")
            p.setRenderHint(QPainter.Antialiasing)
            prev = None
            for t, v, b, d, cut in data:
                X, Y = x(t), y(v)
                if prev and not cut:
                    line(prev[1], prev[2], X, Y, "#ff5c5c" if d else c, 2)
                else:
                    line(X - 1, Y, X + 1, Y, c, 3)
                if b and int(X) % 6 < 3:
                    line(X, y(lo), X + 1, y(lo), c, 2)
                prev = t, X, Y
            for t, over, note in self.markers:
                if over or note:
                    line(
                        x(t),
                        pos + 28,
                        x(t),
                        y(lo),
                        "#ad4343" if over or note.startswith("GAP") else "#b8b3ab",
                    )
        for t in np.linspace(self.start, self.start + self.span, 6):
            label(x(t) - 30, h - 13, stamp(t)[11:19], gray, 12)


class Report(QDialog):
    def __init__(self, host, path):
        super().__init__(host)
        self.setWindowTitle("Field    ·    Session report")
        self.resize(
            QSize(1160, 850).boundedTo(self.screen().availableSize() - QSize(8, 40))
        )
        self.path = path
        self.meta, self.all = read(path)
        self.chart = Chart()
        self.chart.setMinimumSize(800, 140 + 96 * len(self.meta["labels"]))
        self.chart.meta = self.meta
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        layout.setContentsMargins(16, 12, 16, 16)
        bar.setSpacing(5)
        self.heading = heading = QLabel("Session report")
        heading.setStyleSheet("font-size:17px;font-weight:600")
        bar.addWidget(heading)
        bar.addSpacing(2)
        bar.addWidget(QLabel("Range (s)"))
        duration = max(0.1, self.all[-1][0] - self.all[0][0])
        self.bounds = []
        for v in [0, duration]:
            spin = DecimalInput()
            if self.bounds:
                bar.addWidget(QLabel("to"))
            spin.setDecimals(3)
            spin.setMinimumWidth(108)
            spin.setRange(0, duration + 0.05)
            spin.setValue(v)
            bar.addWidget(spin)
            self.bounds.append(spin)
        for name, fn in [
            ("Apply", self.apply),
            ("Reload full", self.reload),
            ("CSV", lambda: self.save("csv")),
            ("Chart PNG", lambda: self.save("png")),
            ("Create PDF", lambda: self.save("pdf")),
        ]:
            btn = QPushButton(name)
            if name == "CSV":
                bar.addStretch()
            btn.setObjectName(
                "primary"
                if name == "Create PDF"
                else "quiet" if name == "Reload full" else ""
            )
            bar.addWidget(btn)
            btn.clicked.connect(fn)
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.chart)
        layout.addWidget(scroll, 1)
        self.events = QPlainTextEdit()
        self.events.setReadOnly(True)
        self.events.setMinimumHeight(40)
        self.events.setMaximumHeight(74)
        layout.addWidget(self.events)
        self.apply()
        self.follow = QTimer(self)
        if getattr(host, "log", None):
            self.follow.timeout.connect(self.refreshLive)
            self.follow.start(2000)
            self.setWindowTitle("Field    ·    Live history · change range to pause")
            for control in self.bounds:
                control.valueChanged.connect(self.pause)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.heading.setVisible(self.width() >= 1100)
        self.events.setMaximumHeight(46 if self.height() < 630 else 86)

    def pause(self):
        self.follow.stop()
        self.setWindowTitle("Field    ·    History snapshot")

    def refreshLive(self):
        if getattr(self.parent(), "log", None) is None:
            self.pause()
            return
        with QSignalBlocker(self.bounds[0]), QSignalBlocker(self.bounds[1]):
            self.reload()

    def reload(self):
        try:
            meta, rows = read(self.path)
            if meta != self.meta:
                raise ValueError("Session changed")
            self.all = rows
            span = max(0.1, rows[-1][0] - rows[0][0])
            for control, value in zip(self.bounds, [0, span]):
                control.setMaximum(span + 0.01)
                control.setValue(value)
            self.apply()
        except Exception as err:
            QMessageBox.warning(self, "Session", str(err))

    def apply(self):
        l, r = [v.value() for v in self.bounds]
        rows = [
            row
            for row in self.all
            if l - 0.00051 <= row[0] - self.all[0][0] <= r + 0.00051
        ]
        if not rows:
            return QMessageBox.warning(self, "Range", "Select a range with samples.")
        self.chart.setRange(rows)
        self.notes = []
        prior = []
        for t, v, b, over, alarm, note in rows:
            if note:
                self.notes.append(stamp(t) + "    " + note)
            if note.startswith("GAP"):
                prior = []
            if not v:
                continue
            flags = ["Overload"] if over else ["Alarm " + str(i) for i in alarm]
            for k in set(flags) ^ set(prior):
                self.notes.append(
                    stamp(t) + "    " + k + (" started" if k in flags else " ended")
                )
            prior = flags
        self.events.setPlainText("\n".join(self.notes) or "No notes or alarm events")
        return True

    def save(self, ext):
        self.pause()
        if not self.apply():
            return
        path = QFileDialog.getSaveFileName(
            self, "Export report", "Field." + ext, "Report (*." + ext + ")"
        )[0]
        if path:
            try:
                self.export(path, ext)
            except Exception as exc:
                QMessageBox.warning(self, "Export failed", str(exc))

    def export(self, path, ext):
        m = self.meta
        if ext == "csv":
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                keys = [
                    "event",
                    "venue",
                    "operator",
                    "device",
                    "cal",
                    "limit",
                    "version",
                    "channel",
                    "rate",
                    "offset",
                    "calibration",
                    "preRollSeconds",
                ]
                writer.writerow(
                    [
                        "UTC",
                        *[
                            f"{n+1} {k} ({u})"
                            for n, (k, u) in enumerate(zip(m["labels"], m["units"]))
                        ],
                        "warming slots",
                        "overload",
                        "alarm slots",
                        "note",
                        *keys,
                    ]
                )
                for t, v, b, o, a, note in self.chart.rows:
                    writer.writerow(
                        [
                            stamp(t),
                            *(v or [""] * len(m["labels"])),
                            " ".join(str(i + 1) for i, k in enumerate(b) if k),
                            o,
                            str(a),
                            safe(note),
                            *[safe(m.get(k, "")) for k in keys],
                        ]
                    )
            return
        if ext == "png":
            image = QImage(2400, 1600, QImage.Format_RGB32)
            p = QPainter(image)
            p.scale(2, 2)
            self.chart.draw(p, 1200, 800)
            p.end()
            if not image.save(path):
                raise IOError(path)
            return
        pdf = QPdfWriter(path)
        pdf.setPageOrientation(QPageLayout.Landscape)
        pdf.setResolution(144)
        p = QPainter(pdf)
        if not p.isActive():
            raise IOError(path)
        p.scale(pdf.width() / 1200, pdf.height() / 800)
        self.chart.draw(p, 1200, 800)
        for i in range(len(m["labels"])):
            pdf.newPage()
            self.chart.draw(p, 1200, 800, [i])
        font = p.font()
        font.setPixelSize(15)
        p.setFont(font)
        p.setPen(QColor("black"))
        for i, note in enumerate(self.notes):
            if i % 29 == 0:
                pdf.newPage()
                p.drawText(20, 30, "FIELD    ·    EVENTS     ·     UTC")
            p.drawText(20, 65 + i % 29 * 25, note)
        p.end()
