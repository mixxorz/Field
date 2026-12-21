# SPDX-License-Identifier: GPL-3.0-or-later
import math
import numpy as np
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QPainter, QColor, QPen, QImage, QPolygonF
from PySide6.QtWidgets import QWidget, QSlider, QInputDialog, QLabel
from engine import db

orange = "#ff8a00"
gray = "#99999f"
from spectrogram import BandPixels, color_rows, HOP_SECONDS, HOP_MS, frame_count


def rta_range(options, offset):
    """The graph and its open settings panel always use the same coordinate system."""
    if options["Scale"] == "Calibrated" and offset is not None and 30 <= offset <= 210:
        if "SPL range" in options:
            return "dB SPL", *options["SPL range"]
        # Legacy SPL axes followed the input offset until explicitly customized.
        high, low = options["SPL baseline"]
        return "dB SPL", round(high + offset, 2), round(low + offset, 2)
    return "dBFS", options["Top dBFS"], options["Bottom dBFS"]


def level_ticks(high, low, height):
    """Anchor interior lines to round levels and reserve both endpoint labels."""
    span = high - low
    target = span / max(1, min(12, height // 25))
    decade = 10 ** math.floor(math.log10(target))
    step = next(n * decade for n in (1, 2, 5, 10) if n * decade >= target)
    yield high
    interior = False
    for i in range(math.floor(high / step), math.floor(low / step), -1):
        value = round(i * step, 2)
        if min(high - value, value - low) * height >= 20 * span:
            interior = True
            yield value
    if not interior and height >= 50:
        # A compact split plot can fit a single label between awkward endpoints.
        unit = decade / 10
        yield round(round((high + low) / (2 * unit)) * unit, 2)
    yield low


def plot_area(widget):
    # Leave half the 28 px arrow target above the grid and align both plots.
    bottom = 22 if widget.height() < 180 else 30
    return QRectF(
        72, 14, max(1, widget.width() - 105), max(1, widget.height() - 14 - bottom)
    )


def plot_caption(p, area, text, *, right=False, status=""):
    """Anchor the ink as well as the box to the same corner margins."""
    p.save()
    font = p.font()
    font.setPixelSize(12)
    font.setBold(False)
    p.setFont(font)
    metrics = p.fontMetrics()
    ink = metrics.tightBoundingRect(text)
    height = metrics.tightBoundingRect("0").height()
    margin, padding = 9, 6
    # Allow for antialiasing at the horizontal glyph edges.
    width = ink.width() + 2 * (padding - 1)
    left = area.right() - margin - width if right else area.left() + margin
    box = QRectF(left, area.top() + margin, width, height + 2 * padding)
    baseline = box.top() + padding + height
    p.fillRect(box, QColor("#101113"))
    p.setPen(QColor("#dedbd6"))
    p.drawText(QPointF(left + padding - 1 - ink.left(), baseline), text)
    if status:
        font.setBold(True)
        p.setFont(font)
        box.moveLeft(box.right())
        box.setWidth(p.fontMetrics().horizontalAdvance(status) + 2 * padding)
        p.fillRect(box, QColor("#101113"))
        p.setPen(QColor(orange))
        p.drawText(QPointF(box.left() + padding, baseline), status)
    p.restore()


class Plot(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setMinimumHeight(96)
        self.setCursor(Qt.CrossCursor)

    def mouseMoveEvent(self, event):
        self.host.cursor = (event.position().x() - 72) / max(1, self.width() - 105)
        self.host.update()

    def leaveEvent(self, event):
        self.host.cursor = None
        self.host.update()

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            self.renderPlot(p)
        finally:
            p.end()

    def renderPlot(self, p):
        a = self.host
        e = a.engine
        o = a.opts
        compact = self.height() < 180
        area = plot_area(self)
        w, h = area.width(), area.height()
        p.fillRect(self.rect(), QColor("#101113"))
        p.translate(area.topLeft())
        font = p.font()
        font.setPixelSize(12)
        p.setFont(font)

        def line(x, y, x2, y2, c="#2a2a2e", weight=1):
            p.setPen(QPen(QColor(c), weight))
            p.drawLine(QPointF(x, y), QPointF(x2, y2))

        def label(x, y, t, c=gray, align=Qt.AlignCenter):
            p.setPen(QColor(c))
            p.drawText(QRectF(x - 55, y - 10, 110, 20), align, str(t))

        f = e.centers
        top = min(20000, e.rate / 2)

        def scale(v):
            return (
                (v - 20) / (top - 20)
                if o["Axis"] == "Linear"
                else np.log(v / 20) / np.log(top / 20)
            )

        x = scale(f) * w
        ticks = [
            20,
            31.5,
            50,
            80,
            125,
            200,
            315,
            500,
            800,
            1000,
            1250,
            2000,
            3150,
            5000,
            8000,
            12500,
            20000,
        ]
        if o["Axis"] == "Linear":
            ticks = [20, *range(2000, int(top) + 1, 2000)]
        if o["Axis"] == "Third octave":
            ticks = 1000 * 2 ** (np.arange(-16, 14) / 3)
        if w < 940:
            ticks = ticks[::2]
        units, high, low = rta_range(o, e.offset)
        cal = e.offset if units == "dB SPL" else 0
        span = high - low

        def y(v):
            return (high - v) * h / span

        for level in level_ticks(high, low, h):
            pos = y(level)
            line(0, pos, w, pos)
            label(-39, pos, f"{level:.2f}".rstrip("0").rstrip("."))
        label(-39, h + (13 if compact else 15), "Hz", gray)
        for t in ticks:
            if t > top:
                continue
            u = w * scale(t)
            line(u, 0, u, h, "#242428")
            label(
                u,
                h + (13 if compact else 15),
                f"{t/1000:.3g}k" if t >= 1000 else f"{t:.3g}",
            )
        p.save()
        p.setClipRect(QRectF(0, 0, w, h))

        def trace(freq, val, color, width=2):
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor(color), width))
            p.drawPolyline(
                QPolygonF(
                    [
                        QPointF(u, v)
                        for u, v in zip(scale(np.asarray(freq)) * w, y(np.asarray(val)))
                    ]
                )
            )

        if e.avg is not None:
            v = db(e.avg) + cal
            edges = np.r_[0, (x[1:] + x[:-1]) / 2, w]
            if o["Style"] == "Bars":
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(orange))
                bars = [
                    QRectF(l, j, max(1, r - l - 1), h - j)
                    for l, r, j in zip(edges, edges[1:], y(v))
                    if j < h
                ]
                if bars:
                    p.drawRects(bars)
            else:
                trace(f, v, orange)
            if e.peaks is not None:
                p.setRenderHint(QPainter.Antialiasing, False)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#95dbef"))
                caps = [
                    QRectF(l, j - 1, max(1, r - l - 1), 2)
                    for l, r, j in zip(edges, edges[1:], y(db(e.peaks) + cal))
                    if 0 <= j < h
                ]
                if caps:
                    p.drawRects(caps)
        p.restore()
        grid = QRectF(0, 0, w, h)
        if a.cursor is not None and 0 <= a.cursor <= 1 and e.avg is not None:
            u = a.cursor * w
            i = np.argmin(abs(x - u))
            line(u, 0, u, h, "#dedbd6")
            plot_caption(
                p,
                grid,
                f"{f[i]:,.1f} Hz   ·   {db(e.avg[i])+cal:.1f} {units}",
                right=True,
            )
        plot_caption(p, grid, units)


class LevelArrow(QSlider):
    """An accessible slider with a small outline and a larger transparent target."""

    def __init__(self, plot, name):
        super().__init__(Qt.Vertical, plot)
        self.plot = plot
        self.name = name
        self.dragging = False
        self.keyboard = False
        self.hover = False
        self.setAccessibleName(name + " (dBFS)")
        self.setAccessibleDescription(
            "Up and down change by one decibel. Enter sets an exact value."
        )
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSingleStep(1)
        self.setPageStep(5)
        self.setCursor(Qt.SizeVerCursor)
        self.setFixedSize(28, 28)
        self.setStyleSheet("background:transparent;border:0")
        self.tip = QLabel(plot)
        self.tip.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.tip.setStyleSheet(
            "background:rgba(13,13,15,225);color:#dedbd6;padding:3px 7px;font-size:12px;border-radius:3px"
        )
        self.tip.hide()
        self.setRange(-150, 10)
        self.setValue(plot.host.opts[name])

    def arrange(self):
        area = self.plot.region()
        # Fixed 28 px separation at equal values keeps both targets reachable.
        delta = 0 if self.name == "Ceiling" else self.height()
        cy = area.top() + 7 + delta + (10 - self.value()) * self.plot.travel() / 160
        # The tip at local x=8 sits 4 px inside the grid. Its base clears
        # the unit text (15 px inset), even at the compact view's ceiling.
        self.move(round(area.left()) - 4, round(cy) - 14)
        self.feedback()

    def feedback(self):
        active = self.dragging or self.hover or self.keyboard
        if active:
            self.tip.setText(f"{self.name}   {self.value()} dBFS")
            self.tip.adjustSize()
            area = self.plot.region()
            y = self.y() + (self.height() - self.tip.height()) // 2
            # Clear the unit and pause/rewind captions near the top edge.
            x = area.left() + 150 if y < area.top() + 34 else self.x() + self.width()
            self.tip.move(round(x), y)
            self.tip.raise_()
        self.tip.setVisible(active)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(
            QPen(
                QColor(
                    orange
                    if self.dragging or self.keyboard
                    else "#e0ddd7" if self.hover else "#aaa9a7"
                ),
                1.5,
                Qt.SolidLine,
                Qt.RoundCap,
                Qt.RoundJoin,
            )
        )
        p.setBrush(QColor(10, 11, 17, 130))
        p.drawPolygon(QPolygonF([QPointF(16, 8.5), QPointF(8, 14), QPointF(16, 19.5)]))
        p.end()

    def enterEvent(self, event):
        self.plot.pointer = None
        self.plot.update()
        self.hover = True
        self.feedback()

    def leaveEvent(self, event):
        self.hover = False
        self.feedback()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.keyboard = event.reason() in (
            Qt.TabFocusReason,
            Qt.BacktabFocusReason,
            Qt.ShortcutFocusReason,
        )
        self.feedback()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.keyboard = False
        self.feedback()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.keyboard = False
            self.dragging = True
            self.anchor = event.globalPosition().y()
            self.initial = self.value()
            self.feedback()
            event.accept()

    def mouseMoveEvent(self, event):
        if self.dragging:
            delta = (
                (self.anchor - event.globalPosition().y()) * 160 / self.plot.travel()
            )
            self.setValue(round(self.initial + delta))

    def mouseReleaseEvent(self, event):
        if self.dragging and event.button() == Qt.LeftButton:
            self.mouseMoveEvent(event)
            self.dragging = False
            self.hover = self.rect().contains(event.position().toPoint())
            self.plot.host.put("plot", self.plot.host.opts)
            self.feedback()

    def precise(self):
        self.dragging = False
        value, ok = QInputDialog.getInt(
            self.plot,
            "Spectrogram",
            self.name + " (dBFS)",
            self.value(),
            self.minimum(),
            self.maximum(),
        )
        if ok:
            self.setValue(value)
        self.feedback()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.precise()

    def wheelEvent(self, event):
        event.ignore()

    def keyPressEvent(self, event):
        self.keyboard = True
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.precise()
        elif event.key() == Qt.Key_Escape:
            self.clearFocus()
        else:
            super().keyPressEvent(event)
        self.feedback()


class HistoryPlot(QWidget):
    """Log-frequency spectrogram. The lower edge is the newest visible frame."""

    def __init__(self, host):
        super().__init__()
        self.host = host
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setMinimumHeight(106)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)
        self.pointer = None
        self.cacheKey = None
        self.color_cache = None
        self.frozen = None
        self.bounds = {name: LevelArrow(self, name) for name in ("Ceiling", "Floor")}
        self.constrain()
        for arrow in self.bounds.values():
            arrow.valueChanged.connect(self.updateRange)

    def travel(self):
        # Reserve the target separation plus 7 px at each vertical extreme.
        return max(1, self.region().height() - 28 - 2 * 7)

    def constrain(self):
        floor, ceiling = self.bounds["Floor"], self.bounds["Ceiling"]
        floor.setMaximum(ceiling.value() - 1)
        ceiling.setMinimum(floor.value() + 1)
        for arrow in self.bounds.values():
            arrow.arrange()

    def updateRange(self):
        self.constrain()
        self.host.opts.update(
            {name: arrow.value() for name, arrow in self.bounds.items()}
        )
        if not any(a.dragging for a in self.bounds.values()):
            self.host.put("plot", self.host.opts)
        self.update()

    def resizeEvent(self, event):
        self.constrain()
        super().resizeEvent(event)

    def region(self):
        return plot_area(self)

    def mouseMoveEvent(self, event):
        self.pointer = (
            event.position() if self.region().contains(event.position()) else None
        )
        self.update()

    def leaveEvent(self, event):
        self.pointer = None
        self.update()

    def visible(self):
        a = self.host
        seconds = a.opts["History s"]
        if self.frozen is not None:
            spec, back, history, seq = self.frozen
            return spec, back, seconds, history[-frame_count(seconds) :], seq
        spec = a.engine.spectrogram
        back = a.seek.value()
        end = max(0, len(spec.frames) - back)
        rows = list(spec.frames)[max(0, end - frame_count(seconds)) : end]
        return spec, back, seconds, rows, spec.sequence - back

    def freeze(self, enabled):
        self.frozen = None
        if enabled:
            # Keep immutable frames up to the selected endpoint. A later zoom
            # can reveal earlier frames even after the live ring has wrapped.
            spec = self.host.engine.spectrogram
            back = self.host.seek.value()
            end = max(0, len(spec.frames) - back)
            self.frozen = spec, back, tuple(spec.frames)[:end], spec.sequence - back
        self.host.seek.setEnabled(not enabled)
        self.host.hold.setText("Resume" if enabled else "Pause")
        self.update()

    @staticmethod
    def row_bins(count, height, seconds):
        # At a pixel boundary use the same half-open row as int(pointer.y()).
        bins = np.maximum(0, np.arange(count) * HOP_MS * int(height) - 1) // (
            1000 * seconds
        )
        return np.minimum(bins, int(height) - 1)

    def sample(self, pos):
        spec, back, seconds, rows, _ = self.visible()
        area = self.region()
        if not area.contains(pos) or not len(rows):
            return None
        width, height = self.pixel_size(area, self.devicePixelRatioF())
        top = min(20000, spec.rate / 2)
        x = (pos.x() - area.left()) / area.width()
        hz = 20 * (top / 20) ** x
        mapping = BandPixels(spec.centers, width, top)
        band, end = mapping.bands_at(min(width - 1, int(x * width)), hz, spec.centers)
        fraction = (pos.y() - area.top()) / area.height()
        pixel = max(0, height - 1 - int(fraction * height))
        bins = self.row_bins(len(rows), height, seconds)
        first, last = np.searchsorted(bins, [pixel, pixel + 1])
        if first == last:
            if HOP_MS * height <= 1000 * seconds:
                return None
            if 0 < first < len(rows) and (
                np.isnan(rows[-first][0]) or np.isnan(rows[-first - 1][0])
            ):
                return None
            # Interpolated time rows resolve to the nearest measured frame.
            age = (1 - fraction) * seconds
            first = max(0, int(np.ceil(age / HOP_SECONDS - 0.5 - 1e-9)))
            if first >= len(rows):
                return None
            last = first + 1
        block = np.asarray(rows[::-1][first:last])[:, band:end]
        if np.isnan(block[:, 0]).any():
            return None
        dt, df = np.unravel_index(block.argmax(), block.shape)
        return spec.centers[band + df], (back + first + dt) * HOP_SECONDS, block[dt, df]

    @staticmethod
    def pixel_size(area, dpr):
        return max(1, round(area.width() * dpr)), max(1, round(area.height() * dpr))

    def scrolling_colors(self, levels, positions, seq, advance):
        """Reuse exact dB blends for adjacent frames moving across the raster."""
        n, width = self.projected.shape
        if self.color_cache is None:
            # Physical row spacing can alternate (e.g. 4 and 5 pixels). Cache
            # each distinct interpolation fraction used by color_rows.
            first = positions.astype(np.intp)
            fractions, slots = np.unique(
                (positions - first).astype(np.float32), return_inverse=True
            )
            count = n * len(fractions)
            if count > 3 * len(positions) or count * width * 4 > 32 * 1024**2:
                return color_rows(self.projected, levels, positions)
            colors = np.empty((count, width), dtype=np.uint32)
            self.color_cache = first, fractions, slots, colors
            advance = n

        first, fractions, slots, colors = self.color_cache
        # Index by absolute frame number modulo the visible frame count.
        # Refresh the former endpoint too, since it now has a successor.
        changed = np.arange(max(0, n - advance - 1), n)
        phases = len(fractions)
        indices = ((seq + changed) % n)[:, None] * phases + np.arange(phases)
        samples = changed[:, None] + fractions
        colors[indices.ravel()] = color_rows(self.projected, levels, samples.ravel())
        return colors[((seq + first) % n) * phases + slots]

    def render_history(self, spec, rows, seq, seconds, levels, dpr, area):
        width, height = self.pixel_size(area, dpr)
        geometry = (spec, spec.ppo, width, height, levels, seconds, dpr)
        key = geometry, seq, len(rows)
        if key == self.cacheKey:
            return
        prior = self.cacheKey
        same = prior and prior[0] == geometry
        if not same:
            self.mapping = BandPixels(spec.centers, width, min(20000, spec.rate / 2))
        step = HOP_MS * height / (1000 * seconds)
        rows = np.asarray(rows)
        bins = self.row_bins(len(rows), height, seconds)
        if step <= 1:
            # Frame groups move with the endpoint. Reduce in measured dBFS.
            starts = np.r_[0, np.flatnonzero(np.diff(bins)) + 1]
            if len(starts) * 2 < len(rows):
                groups = np.split(rows[::-1], starts[1:])
                rows = np.stack([g.max(axis=0) for g in groups[::-1]])
            else:
                rows = np.maximum.reduceat(rows[::-1], starts, axis=0)[::-1]
        # A missing frame invalidates its whole compressed pixel. Keep the
        # mask separate so the color cache never interpolates NaN values.
        gaps = np.isnan(rows[:, 0])
        if gaps.any():
            rows[gaps] = 0
        advance = seq - prior[1] if same else 0
        overlap = len(rows) - advance
        if step > 1 and advance > 0 and 0 < overlap <= prior[2]:
            tail = self.mapping.project(rows[-advance:])
            self.projected = np.concatenate((self.projected[-overlap:], tail))
        else:
            self.projected = self.mapping.project(rows)
        positions = None
        if step > 1:
            # Anchor each measured frame to its own physical row, as in sample().
            used = min(height, max(1, round((len(rows) - 0.5) * step)))
            positions = np.interp(
                np.arange(used)[::-1], bins, np.arange(len(rows))[::-1]
            )
        # Only a full, scrolling view reuses the same time grid. A change
        # of source, geometry, levels or duration already sets advance to 0.
        if (
            positions is not None
            and len(rows) == frame_count(seconds)
            and 0 < advance < len(rows)
        ):
            self.rgb = self.scrolling_colors(levels, positions, seq, advance)
        else:
            self.color_cache = None
            self.rgb = color_rows(self.projected, levels, positions)
        if gaps.any():
            if positions is not None:
                gaps = (
                    gaps[positions.astype(int)] | gaps[np.ceil(positions).astype(int)]
                )
            self.rgb[gaps] = 0xFF343438
        self.image = QImage(
            self.rgb.data,
            width,
            len(self.rgb),
            self.rgb.strides[0],
            QImage.Format_RGB32,
        )
        self.cacheKey = key

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            self.draw(painter)
        finally:
            painter.end()

    def draw(self, p):
        a = self.host
        spec, back, seconds, rows, seq = self.visible()
        levels = tuple(a.opts[k] for k in ("Floor", "Ceiling"))
        w = self.width()
        area = self.region()
        top = min(20000, spec.rate / 2)
        p.fillRect(self.rect(), QColor("#101113"))
        p.fillRect(area, QColor("#080809"))

        def text(
            x, y, s, col="#b8b3ab", size=13, align=Qt.AlignCenter, width=100, bold=False
        ):
            font = p.font()
            font.setPixelSize(size)
            font.setBold(bold)
            p.setFont(font)
            p.setPen(QColor(col))
            p.drawText(
                QRectF(x - width / 2, y - 11, width, 22), align | Qt.AlignVCenter, s
            )

        def line(x, y, u, v, col):
            p.setPen(QPen(QColor(col), 1))
            p.drawLine(QPointF(x, y), QPointF(u, v))

        if len(rows):
            dpr = p.device().devicePixelRatioF()
            self.render_history(spec, rows, seq, seconds, levels, dpr, area)
            p.save()
            p.setClipRect(area)
            p.setRenderHint(QPainter.SmoothPixmapTransform, False)
            p.drawImage(
                QRectF(
                    area.left(),
                    area.bottom() - self.image.height() / dpr,
                    self.image.width() / dpr,
                    self.image.height() / dpr,
                ),
                self.image,
            )
            p.restore()
        else:
            text(w / 2, area.center().y(), "Waiting for audio", gray, width=240)
        status = (
            "PAUSED"
            if self.frozen is not None
            else (
                "REWIND"
                if back
                else (
                    ("LIVE" if a.index is not None else "DEMO")
                    if a.timer.isActive()
                    else "STOPPED"
                )
            )
        )
        for hz in [
            20,
            31.5,
            50,
            80,
            125,
            200,
            315,
            500,
            800,
            1000,
            1250,
            2000,
            3150,
            5000,
            8000,
            12500,
            16000,
            20000,
        ]:
            if hz > top or hz == 16000 and top > 16000:
                continue
            if area.width() < 975 and hz in (800, 1250):
                continue
            x = area.left() + area.width() * np.log(hz / 20) / np.log(top / 20)
            line(x, area.top(), x, area.bottom(), "#40c2c2c2")
            text(
                x,
                area.bottom() + (13 if self.height() < 180 else 15),
                f"{hz/1000:g}k" if hz >= 1000 else f"{hz:g}",
                size=12,
            )
        text(33, area.bottom() + (13 if self.height() < 180 else 15), "Hz", gray, 12)
        steps = 8 if area.height() > 360 else 4 if area.height() >= 80 else 2
        for i in range(steps + 1):
            y = area.bottom() - area.height() * i / steps
            age = back * HOP_SECONDS + seconds * i / steps
            newest = not i and not back
            caption = (
                ("Now" if status in ("DEMO", "LIVE") else "0 s")
                if newest
                else f"−{age:.3f}".rstrip("0").rstrip(".") + " s"
            )
            text(
                33,
                y,
                caption,
                orange if newest else "#b8b3ab",
                11 if age >= 100 else 12,
                width=70,
                bold=newest,
            )
            line(area.left(), y, area.right(), y, "#4ad6d6d6")
        if self.pointer is not None:
            reading = self.sample(self.pointer)
            if reading is not None:
                freq, age, dbfs = reading
                x, y = self.pointer.x(), self.pointer.y()
                line(x, area.top(), x, area.bottom(), "#deffffff")
                line(area.left(), y, area.right(), y, "#deffffff")
                plot_caption(
                    p,
                    area,
                    f"{freq:,.1f} Hz   ·   −{age:.2f} s   ·   {dbfs:.1f} dBFS",
                    right=True,
                )
        plot_caption(
            p, area, "dBFS", status=status if status in ("PAUSED", "REWIND") else ""
        )
