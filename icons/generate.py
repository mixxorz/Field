# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate Field's vector foreground and native fallback icon families."""

from pathlib import Path
from struct import pack
from PySide6.QtCore import Qt, QBuffer, QRectF
from PySide6.QtGui import (
    QColor,
    QImage,
    QPainter,
    QLinearGradient,
    QPainterPath,
    QTransform,
)

ROOT = Path(__file__).resolve().parent
BANDS = (234, 440, 708, 500, 328, 188)
WINDOWS = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
MAC = dict(
    icp4=16,
    icp5=32,
    icp6=64,
    ic07=128,
    ic08=256,
    ic09=512,
    ic10=1024,
    ic11=32,
    ic12=64,
    ic13=256,
    ic14=512,
)


def vector():
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">',
        '<defs><linearGradient id="amber" gradientUnits="userSpaceOnUse" x1="512" y1="158" x2="512" y2="866">',
        '<stop stop-color="#ffc34b"/><stop offset=".48" stop-color="#ff931a"/><stop offset="1" stop-color="#ff5a16"/>',
        "</linearGradient></defs>",
    ]
    for i, h in enumerate(BANDS):
        svg.append(
            f'<rect x="{160+122*i}" y="{512-h//2}" width="94" height="{h}" rx="32" fill="url(#amber)"/>'
        )
    svg.append("</svg>")
    return ("\n".join(svg) + "\n").encode()


def raster(n, mac):
    # Only legacy artwork is masked here. The Composer artwork is full bleed.
    scale = 4 if n <= 256 else 2
    img = QImage(n * scale, n * scale, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.scale(scale, scale)
    side = n * (824 / 1024 if mac else 0.94)
    margin = (n - side) / 2
    p.translate(margin, margin)
    p.scale(side / 1024, side / 1024)
    bg = QLinearGradient(0, 0, 0, 1024)
    bg.setColorAt(0, QColor("#363841"))
    bg.setColorAt(1, QColor("#0e0f14"))
    path = QPainterPath()
    path.moveTo(0, 384)
    for _ in range(4):
        path.cubicTo(0, 247, 0, 178, 36, 112)
        path.cubicTo(54, 79, 79, 54, 112, 36)
        path.cubicTo(178, 0, 247, 0, 384, 0)
        path.lineTo(640, 0)
        path = QTransform(0, -1, 1, 0, 0, 1024).map(path)
    path.closeSubpath()
    p.fillPath(path, bg)
    if n <= 32:
        p.resetTransform()
        p.scale(scale, scale)
        pitch = max(2, round(side * 0.12))
        width = pitch - 1
        for i, h in enumerate(BANDS):
            height = 2 * round(side * h / 2048)
            p.fillRect(
                int((n - 5 * pitch - width + 1) / 2) + i * pitch,
                (n - height) // 2,
                width,
                height,
                QColor("#ff951c"),
            )
    else:
        from PySide6.QtSvg import QSvgRenderer

        QSvgRenderer(vector()).render(p, QRectF(0, 0, 1024, 1024))
    p.end()
    return img.scaled(n, n, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def png(img):
    buf = QBuffer()
    buf.open(QBuffer.WriteOnly)
    assert img.save(buf, "PNG")
    return bytes(buf.data())


def generate():
    (ROOT / "Field.icon/Assets/Spectrum.svg").write_bytes(vector())
    chunks = b""
    for name, n in MAC.items():
        data = png(raster(n, True))
        chunks += pack(">4sI", name.encode(), 8 + len(data)) + data
    (ROOT / "Field.icns").write_bytes(pack(">4sI", b"icns", 8 + len(chunks)) + chunks)
    table = pack("<HHH", 0, 1, len(WINDOWS))
    images = b""
    for n in WINDOWS:
        data = png(raster(n, False))
        offset = 6 + 16 * len(WINDOWS) + len(images)
        table += pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(data), offset)
        images += data
    (ROOT / "Field.ico").write_bytes(table + images)


def preview():
    """Show the actual fallback artwork at 1:1 on light and dark surfaces."""
    sheet = QImage(1152, 1392, QImage.Format_RGB32)
    sheet.fill(QColor("#e8e9ee"))
    p = QPainter(sheet)
    p.drawImage(64, 0, raster(1024, True))
    for col, bg in enumerate(("#fafafd", "#1b1c23")):
        x = col * 576
        p.fillRect(x, 1024, 576, 368, QColor(bg))
        for y, mac in ((1120, True), (1296, False)):
            for center, n in zip((124, 268, 380, 472), (128, 64, 32, 16)):
                p.drawImage(x + center - n // 2, y - n // 2, raster(n, mac))
    p.end()
    if not sheet.save(str(ROOT / "Field-icon-preview.png")):
        raise RuntimeError("Could not save icon preview")


if __name__ == "__main__":
    generate()
    preview()
