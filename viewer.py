"""Image viewer for Windows 11 (PySide6, supports still images and animated GIF/WebP/APNG).
pip install PySide6 pillow pillow-heif rawpy send2trash winrt-runtime winrt-Windows.Foundation winrt-Windows.Storage winrt-Windows.System.UserProfile
"""
import ctypes, os, sys
from pathlib import Path
from ctypes import wintypes

HERE = Path(__file__).resolve().parent
os.environ["PATH"] = f"{HERE}{os.pathsep}{os.environ['PATH']}"

from PySide6.QtCore import (
    QDateTime, QEasingCurve, QEvent, QMimeData, QPoint, QPointF,
    QPropertyAnimation, QRect, QRectF, QSize, QTimer, QUrl, Qt, Signal,
)
from PySide6.QtGui import (
    QAction, QColor, QCursor, QFont, QFontMetricsF, QIcon, QImage,
    QImageIOHandler, QImageReader, QKeySequence, QMovie, QPainter,
    QPainterPath, QPen, QPixmap, QShortcut,
)
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QGraphicsOpacityEffect,
    QGraphicsPixmapItem, QGraphicsScene, QGraphicsView, QHBoxLayout,
    QLabel, QMainWindow, QMenu, QMessageBox, QPushButton,
    QStackedWidget, QVBoxLayout, QWidget,
)

def pil():
    from PIL import Image, ImageOps
    from pillow_heif import register_heif_opener
    register_heif_opener()
    return Image, ImageOps

RAW = {".cr2", ".cr3", ".nef", ".arw", ".dng", ".orf", ".rw2", ".raf"}
CONVERT = RAW | {".avif", ".heic", ".heif", ".psd", ".svg", ".tif", ".tiff"}
ANIMATED = {".gif", ".webp", ".apng"}
MEDIA = CONVERT | {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".ico", ".jfif"}
_TMP = None

def tmp_dir():
    global _TMP
    if _TMP is None:
        import tempfile
        _TMP = Path(tempfile.mkdtemp(prefix="viewer_"))
    return _TMP

def scan_media_dir(folder):
    """Fast directory scan using os.scandir instead of Path.iterdir()."""
    exts = MEDIA
    found = []
    with os.scandir(folder) as it:
        for entry in it:
            name = entry.name
            dot = name.rfind(".")
            if dot != -1 and name[dot:].lower() in exts:
                found.append(entry.path)
    found.sort(key=lambda s: os.path.basename(s).lower())
    return [Path(s) for s in found]

def screen_cap(widget):
    screen = widget.screen()
    return int(max(screen.size().width(), screen.size().height()) * screen.devicePixelRatio())

def read_image(file, cap):
    """Decode at screen size: (image, real size, was reduced, file)."""
    reader = QImageReader(file)
    reader.setAutoTransform(True)
    reader.setAllocationLimit(1024)
    size = reader.size()
    turned = reader.transformation() & QImageIOHandler.TransformationRotate90
    real = size.transposed() if turned else size
    reduced = size.isValid() and max(size.width(), size.height()) > cap
    if reduced:
        reader.setScaledSize(size.scaled(cap, cap, Qt.KeepAspectRatio))
    return reader.read(), real, reduced, file

class Prefetch:
    """Decodes the neighbouring photos on a background thread."""
    def __init__(self):
        self.pool, self.jobs = None, {}

    def _get_pool(self):
        if self.pool is None:
            from concurrent.futures import ThreadPoolExecutor
            self.pool = ThreadPoolExecutor(max_workers=2)
        return self.pool

    def key(self, path):
        return str(path), path.stat().st_mtime_ns

    def want(self, paths, cap):
        keep = {}
        for path in paths:
            if path.suffix.lower() in {".gif", ".webp"}:
                continue
            try:
                key = self.key(path)
            except OSError:
                continue
            keep[key] = self.jobs.get(key) or self._get_pool().submit(
                lambda p=path: read_image(str(decode(p)), cap))
        for key, job in self.jobs.items():
            if key not in keep:
                job.cancel()
        self.jobs = keep

    def take(self, path):
        if not self.jobs:
            return None
        try:
            job = self.jobs.get(self.key(path))
            if job is None or job.cancel():
                return None
            ready = job.result()
            return None if ready[0].isNull() else ready
        except Exception:
            return None

    def shutdown(self):
        if self.pool is not None:
            self.pool.shutdown(cancel_futures=True)

_decoding = None

def decode(path):
    if path.suffix.lower() not in CONVERT:
        return path
    global _decoding
    if _decoding is None:
        from threading import Lock
        _decoding = Lock()
    with _decoding:
        return convert(path)

def convert(path):
    """Return a file that Qt can read."""
    ext = path.suffix.lower()
    if ext not in CONVERT:
        return path
    out = tmp_dir() / f"{path.stem}_{abs(hash(str(path)))}.png"
    if ext == ".svg":
        from PySide6.QtSvg import QSvgRenderer
        r = QSvgRenderer(str(path))
        img = QImage(r.defaultSize().scaled(3000, 3000, Qt.KeepAspectRatio), QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img); r.render(p); p.end()
        img.save(str(out))
        return out
    if ext in RAW:
        import rawpy
        with rawpy.imread(str(path)) as raw:
            try:
                thumb = raw.extract_thumb()
                if thumb.format == rawpy.ThumbFormat.JPEG:
                    jpg = out.with_suffix(".jpg")
                    jpg.write_bytes(thumb.data)
                    return jpg
                elif thumb.format == rawpy.ThumbFormat.BITMAP:
                    Image, _ = pil()
                    Image.fromarray(thumb.data).save(out, compress_level=1)
                    return out
            except Exception:
                pass
            Image, _ = pil()
            Image.fromarray(raw.postprocess(use_camera_wb=True)).save(out, compress_level=1)
        return out
    Image, ImageOps = pil()
    ImageOps.exif_transpose(Image.open(path)).save(out, compress_level=1)
    return out

class Player:
    """Still images and animated GIF/WebP/APNG."""
    def __init__(self, view):
        self.view, self.movie = view, None
        self.width = self.height = 0
        self.still = QGraphicsPixmapItem()
        self.still.setTransformationMode(Qt.SmoothTransformation)
        view.scene().addItem(self.still)
        self.source, self.full_file = None, None
        self.real = QSize()

    def show(self, w, h):
        self.width, self.height = int(w), int(h)
        self.view.win.fit_window()
        self.view.reset()

    def play(self, file, ready=None):
        self.stop()
        movie = QMovie(file) if (ready is None and Path(file).suffix.lower() in ANIMATED) else None
        if movie and movie.isValid() and movie.frameCount() != 1:
            self.movie = movie
            movie.jumpToFrame(0)
            movie.frameChanged.connect(lambda _: self.still.setPixmap(movie.currentPixmap()))
            movie.finished.connect(movie.start)
            pix = movie.currentPixmap()
            self.real = pix.size()
            movie.start()
        else:
            img, self.real, reduced, _ = ready or read_image(file, screen_cap(self.view))
            self.full_file = file if reduced else None
            pix = QPixmap.fromImage(img)
            if pix.isNull():
                raise ValueError("This image could not be read.")
        self.source = pix
        self.still.setPixmap(pix)
        self.show(pix.width(), pix.height())

    def load_full(self):
        """Fetch every pixel once the user zooms in. Returns how much bigger it got."""
        reader = QImageReader(self.full_file)
        reader.setAutoTransform(True)
        reader.setAllocationLimit(1024)
        self.full_file = None
        pix = QPixmap.fromImage(reader.read())
        if pix.isNull():
            return 1
        ratio = pix.width() / max(1, self.width)
        self.source, self.width, self.height = pix, pix.width(), pix.height()
        self.still.setScale(1)
        self.still.setPixmap(pix)
        return ratio

    def stop(self):
        if self.movie:
            self.movie.stop()
            self.movie = None
        self.source = self.full_file = None
        self.still.setScale(1)

    @property
    def paused(self):
        return bool(self.movie and self.movie.state() == QMovie.Paused)

    def toggle_pause(self):
        if self.movie:
            self.movie.setPaused(not self.paused)

class Canvas(QGraphicsView):
    def __init__(self, win):
        super().__init__(win)
        self.win, self.drag = win, None
        self.setScene(QGraphicsScene(-100000, -100000, 200000, 200000, self))
        self.setStyleSheet("background:transparent")
        self.viewport().setAutoFillBackground(False)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setTransformationAnchor(QGraphicsView.NoAnchor)
        self.setRenderHint(QPainter.SmoothPixmapTransform)
        self.setFocusPolicy(Qt.NoFocus)
        self.setMouseTracking(True)
        self.z = self.tz = 0.0
        self.c, self.anchor = QPointF(), None
        self.m = Player(self)
        self.timer = QTimer(self, interval=16, timeout=self.ease)

    def drawBackground(self, p, rect):
        p.save(); p.resetTransform()
        paint_mica(self.viewport(), p)
        p.restore()

    def scale_now(self):
        x = self.viewport().width() / max(1, self.m.width)
        y = self.viewport().height() / max(1, self.m.height)
        fit = min(x, y)
        if max(x, y) - fit < fit * .01:
            fit = max(x, y)
        if self.win.isMaximized() or self.win.isFullScreen():
            fit = min(fit, 1.0)
        return fit * 2 ** self.z

    def reset(self):
        self.z = self.tz = 0.0
        self.anchor = None
        self.c = QPointF(self.m.width / 2, self.m.height / 2)
        self.apply()

    def clamp_center(self, s):
        if s <= 0 or not self.m.width or not self.m.height:
            return
        half_w = self.viewport().width() / (2 * s)
        half_h = self.viewport().height() / (2 * s)
        if self.m.width > half_w * 2:
            cx = max(half_w, min(self.m.width - half_w, self.c.x()))
        else:
            cx = self.m.width / 2
        if self.m.height > half_h * 2:
            cy = max(half_h, min(self.m.height - half_h, self.c.y()))
        else:
            cy = self.m.height / 2
        self.c = QPointF(cx, cy)

    def apply(self):
        s = self.scale_now()
        self.clamp_center(s)
        self.resetTransform(); self.scale(s, s); self.centerOn(self.c)
        self.sharpen(s)

    def sharpen(self, s):
        src = self.m.source
        if src is None:
            return
        k = s * self.devicePixelRatioF()
        if k < 1 and abs(self.z - self.tz) < 1e-3:
            size = QSize(max(1, round(src.width() * k)), max(1, round(src.height() * k)))
        else:
            size = src.size()
        if self.m.still.pixmap().size() != size:
            pix = src if size == src.size() else src.scaled(size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            self.m.still.setPixmap(pix)
            self.m.still.setScale(src.width() / pix.width())

    def ease(self):
        home = QPointF(self.m.width / 2, self.m.height / 2)
        off = self.tz == 0 and (self.c - home).manhattanLength() > .5
        if abs(self.tz - self.z) < 1e-3 and not off:
            if self.z != self.tz:
                self.z = self.tz; self.apply()
            self.sharpen(self.scale_now())
            self.timer.stop()
            return
        self.z += (self.tz - self.z) * .25
        if self.tz == 0:
            self.c += (home - self.c) * .25
        elif self.anchor:
            point, offset = self.anchor
            self.c = point - offset / self.scale_now()
        self.apply()

    def wheelEvent(self, e):
        if not self.win.path:
            return
        if e.angleDelta().y() > 0 and self.m.full_file:
            self.c *= self.m.load_full()
            self.apply()
        pos = e.position()
        offset = pos - QPointF(self.viewport().width() / 2, self.viewport().height() / 2)
        self.anchor = (self.mapToScene(pos.toPoint()), offset)
        new = max(0.0, min(5.0, self.tz + e.angleDelta().y() / 480))
        if abs(new) < .1:
            new = 0.0
        self.tz = new
        if not self.timer.isActive():
            self.timer.start()
        self.win.toast("\ue71e", "Original view" if new == 0 else f"{2 ** new:.0%} of original")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "m"):
            self.apply()
        if hasattr(self.win, "place_pill") and self.win.pill is not None and self.win.pill.isVisible():
            self.win.place_pill()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.drag = e.position()

    def mouseReleaseEvent(self, e):
        self.drag = None

    def mouseMoveEvent(self, e):
        self.win.wake()
        if self.drag:
            if self.tz == 0:
                return
            d = e.position() - self.drag
            self.drag = e.position()
            self.anchor = None
            self.c -= d / self.scale_now()
            self.apply()

    def mouseDoubleClickEvent(self, e):
        self.reset()

# Segoe Fluent Icons glyphs (Windows 11)
MIN, MAX, RESTORE, CLOSE = "\ue921", "\ue922", "\ue923", "\ue8bb"

def outlined(widget, text, font, color, x=None):
    """White text with a dark edge, like subtitles, so it reads on any picture."""
    p = QPainter(widget)
    p.setRenderHint(QPainter.Antialiasing)
    m = QFontMetricsF(font)
    x = (widget.width() - m.horizontalAdvance(text)) / 2 if x is None else x
    path = QPainterPath()
    path.addText(x, (widget.height() + m.ascent() - m.descent()) / 2, font, text)
    p.strokePath(path, QPen(QColor(0, 0, 0, 210), 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.fillPath(path, color)

class Title(QLabel):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._meta = ""

    def set_meta(self, meta):
        self._meta = meta
        self.update()

    def paintEvent(self, e):
        font = QFont("Segoe UI Variable Text"); font.setPixelSize(13)
        outlined(self, self.text(), font, QColor("white"), 3)
        if self._meta:
            m = QFontMetricsF(font)
            tw = m.horizontalAdvance(self.text())
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            mf = QFont("Segoe UI Variable Text"); mf.setPixelSize(11)
            mm = QFontMetricsF(mf)
            path = QPainterPath()
            path.addText(3 + tw + 12, (self.height() + mm.ascent() - mm.descent()) / 2, mf, self._meta)
            p.strokePath(path, QPen(QColor(0, 0, 0, 170), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.fillPath(path, QColor(255, 255, 255, 185))
            p.end()

class CaptionButton(QPushButton):
    def __init__(self, glyph, fn, hover):
        super().__init__(glyph, clicked=fn, focusPolicy=Qt.NoFocus)
        self.hover = QColor(hover)

    def paintEvent(self, e):
        font = QFont("Segoe Fluent Icons"); font.setPixelSize(11)
        outlined(self, self.text(), font, self.hover if self.underMouse() else QColor("white"))

class TitleBar(QFrame):
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.window().windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self, e):
        self.window().maximize()

def glyph_icon(glyph, color="#ffffff"):
    pix = QPixmap(64, 64); pix.setDevicePixelRatio(4); pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    f = QFont("Segoe Fluent Icons"); f.setPixelSize(16); f.setHintingPreference(QFont.PreferNoHinting)
    p.setFont(f); p.setPen(QColor(color))
    p.drawText(QRectF(0, 0, 16, 16), Qt.AlignCenter, glyph); p.end()
    return QIcon(pix)

ICONS = {
    "Open…": 0xE8E5, "Save as": 0xE792, "Print": 0xE749, "Copy": 0xE8C8,
    "Copy as path": 0xE71B, "Lock screen": 0xE72E, "Background": 0xE91B,
    "File info": 0xE946, "Edit": 0xE70F, "Open with": 0xE7AC,
    "Open in File Explorer": 0xEC50, "Settings": 0xE713, "Delete": 0xE74D,
}

_PREFS_DEFAULT = {"theme": "dark", "transparency": True, "confirm_delete": True, "last_dir": ""}
_prefs = None

def _prefs_file():
    return Path(os.environ.get("LOCALAPPDATA", os.environ.get("TEMP", "."))) / "Viewer" / "settings.json"

def load_prefs():
    global _prefs
    if _prefs is None:
        _prefs = dict(_PREFS_DEFAULT)
        try:
            import json
            p = _prefs_file()
            if p.is_file():
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    if data.get("theme") in ("dark", "light"):
                        _prefs["theme"] = data["theme"]
                    if isinstance(data.get("transparency"), bool):
                        _prefs["transparency"] = data["transparency"]
                    if isinstance(data.get("confirm_delete"), bool):
                        _prefs["confirm_delete"] = data["confirm_delete"]
                    if isinstance(data.get("last_dir"), str):
                        _prefs["last_dir"] = data["last_dir"]
        except Exception:
            pass
    return _prefs

def save_prefs(prefs):
    global _prefs
    _prefs = dict(prefs)
    try:
        import json
        p = _prefs_file()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(_prefs, indent=2), encoding="utf-8")
    except Exception:
        pass

def app_version():
    try:
        vfile = Path(getattr(sys, "_MEIPASS", HERE)) / "version.txt"
        if vfile.is_file():
            import re
            m = re.search(r"(?:ProductVersion|FileVersion)['\"]?\s*,\s*['\"]([^'\"]+)['\"]",
                          vfile.read_text(encoding="utf-8", errors="ignore"))
            if m:
                return m.group(1)
    except Exception:
        pass
    return "1.0"

def paint_mica(widget, p, lift=0):
    """Let native Windows 11 GPU Mica show through when Transparency is On."""
    prefs = load_prefs()
    dark = prefs["theme"] == "dark"
    if prefs["transparency"]:
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(widget.rect(), QColor(0, 0, 0, 0))
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
    else:
        p.fillRect(widget.rect(), QColor(32, 32, 32) if dark else QColor(243, 243, 243))

def apply_dwm_acrylic(hwnd):
    """Enable native Windows 11 GPU Acrylic blur on a popup/menu window."""
    if sys.platform != "win32":
        return False
    try:
        hwnd = wintypes.HWND(int(hwnd))
        dwm = ctypes.windll.dwmapi
        for attr, value in ((20, 1 if load_prefs()["theme"] == "dark" else 0), (33, 2)):
            v = ctypes.c_int(value)
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
        class ACCENT_POLICY(ctypes.Structure):
            _fields_ = [
                ("AccentState", ctypes.c_int),
                ("AccentFlags", ctypes.c_int),
                ("GradientColor", ctypes.c_uint),
                ("AnimationId", ctypes.c_int),
            ]
        class WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
            _fields_ = [
                ("Attribute", ctypes.c_int),
                ("Data", ctypes.POINTER(ACCENT_POLICY)),
                ("SizeOfData", ctypes.c_size_t),
            ]
        tint = 0x8F242020 if load_prefs()["theme"] == "dark" else 0xCCF5F5F5
        accent = ACCENT_POLICY(4, 2, tint, 0)
        data = WINDOWCOMPOSITIONATTRIBDATA(19, ctypes.pointer(accent), ctypes.sizeof(accent))
        return bool(ctypes.windll.user32.SetWindowCompositionAttribute(hwnd, ctypes.byref(data)))
    except Exception:
        return False

class AcrylicMenu(QMenu):
    def __init__(self, *args):
        super().__init__(*args)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._native_acrylic = False

    def showEvent(self, e):
        self._native_acrylic = load_prefs()["transparency"] and apply_dwm_acrylic(self.winId())
        super().showEvent(e)

    def paintEvent(self, e):
        dark = load_prefs()["theme"] == "dark"
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        border = QColor(255, 255, 255, 36) if dark else QColor(0, 0, 0, 28)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 8, 8)
        if self._native_acrylic:
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.fillRect(self.rect(), QColor(0, 0, 0, 0))
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        else:
            p.setClipPath(path)
            p.fillRect(self.rect(), QColor(34, 34, 38, 245) if dark else QColor(249, 249, 249, 245))
        p.setPen(border)
        p.drawPath(path)
        p.end()
        super().paintEvent(e)

def edit_tool_icon(kind, color="#ffffff"):
    """Crisp vector icons for rotate/flip so we never hit mismatched font glyphs."""
    pix = QPixmap(64, 64); pix.setDevicePixelRatio(4); pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    if kind in ("rl", "rr"):
        r = QRectF(3.2, 3.2, 9.6, 9.6)
        if kind == "rl":
            p.drawArc(r, 90 * 16, 260 * 16)
            p.drawLine(QPointF(8.0, 3.2), QPointF(5.5, 1.4))
            p.drawLine(QPointF(8.0, 3.2), QPointF(5.5, 5.0))
        else:
            p.drawArc(r, 90 * 16, -260 * 16)
            p.drawLine(QPointF(8.0, 3.2), QPointF(10.5, 1.4))
            p.drawLine(QPointF(8.0, 3.2), QPointF(10.5, 5.0))
    elif kind == "fh":
        # Horizontal flip (two opposing horizontal arrows)
        p.drawLine(QPointF(2.5, 5.5), QPointF(13.5, 5.5))
        p.drawLine(QPointF(13.5, 5.5), QPointF(11.0, 3.2))
        p.drawLine(QPointF(13.5, 5.5), QPointF(11.0, 7.8))
        p.drawLine(QPointF(13.5, 10.5), QPointF(2.5, 10.5))
        p.drawLine(QPointF(2.5, 10.5), QPointF(5.0, 8.2))
        p.drawLine(QPointF(2.5, 10.5), QPointF(5.0, 12.8))
    elif kind == "fv":
        # Vertical flip (two opposing vertical arrows)
        p.drawLine(QPointF(5.5, 2.5), QPointF(5.5, 13.5))
        p.drawLine(QPointF(5.5, 13.5), QPointF(3.2, 11.0))
        p.drawLine(QPointF(5.5, 13.5), QPointF(7.8, 11.0))
        p.drawLine(QPointF(10.5, 13.5), QPointF(10.5, 2.5))
        p.drawLine(QPointF(10.5, 2.5), QPointF(8.2, 5.0))
        p.drawLine(QPointF(10.5, 2.5), QPointF(12.8, 5.0))
    p.end()
    return QIcon(pix)

class HomeLinkButton(QPushButton):
    """Frameless left-aligned icon + label link button; underlines only on hover."""
    def __init__(self, glyph, label, fn, parent=None):
        super().__init__(parent)
        self._glyph = glyph
        self._label = label
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFlat(True)
        self.clicked.connect(fn)
        self.setFixedSize(self.sizeHint())

    def sizeHint(self):
        gf = QFont("Segoe Fluent Icons"); gf.setPixelSize(15)
        tf = QFont("Segoe UI Variable Text"); tf.setPixelSize(14); tf.setWeight(QFont.Normal)
        gm = QFontMetricsF(gf)
        tm = QFontMetricsF(tf)
        w = int(20 + 10 + tm.horizontalAdvance(self._label) + 12)
        h = int(max(gm.height(), tm.height()) + 12)
        return QSize(w, h)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        gf = QFont("Segoe Fluent Icons"); gf.setPixelSize(15)
        tf = QFont("Segoe UI Variable Text"); tf.setPixelSize(14); tf.setWeight(QFont.Normal)
        gm = QFontMetricsF(gf)
        tm = QFontMetricsF(tf)
        icon_col = 20
        gap = 10
        x = 4
        gy = (self.height() + gm.ascent() - gm.descent()) / 2 - 1
        ty = (self.height() + tm.ascent() - tm.descent()) / 2 - 1
        dark = load_prefs()["theme"] == "dark"
        hovered = self.underMouse()
        fg = (QColor("#4cc2ff") if dark else QColor("#0067c0")) if hovered else (QColor("white") if dark else QColor("#1b1b1b"))
        p.setPen(fg)
        p.setFont(gf)
        p.drawText(QRectF(x, 0, icon_col, self.height()), Qt.AlignCenter, self._glyph)
        p.setFont(tf)
        p.drawText(QPointF(x + icon_col + gap, ty), self._label)
        if hovered:
            uy = int(ty + 4)
            tx = x + icon_col + gap
            p.setPen(QPen(fg, 1.2))
            p.drawLine(int(tx), uy, int(tx + tm.horizontalAdvance(self._label)), uy)
        p.end()

class Pill(QLabel):
    """Floating outlined icon + text toast (no background container)."""
    def __init__(self, view):
        super().__init__(view, objectName="toast")
        self.view = view
        self._glyph = ""
        self._label = ""

    def set_toast(self, glyph, text):
        self._glyph = glyph
        self._label = text
        gf = QFont("Segoe Fluent Icons"); gf.setPixelSize(15)
        tf = QFont("Segoe UI Variable Text"); tf.setPixelSize(14); tf.setWeight(QFont.DemiBold)
        gm = QFontMetricsF(gf)
        tm = QFontMetricsF(tf)
        gap = 8
        self.setFixedSize(int(gm.horizontalAdvance(glyph) + gap + tm.horizontalAdvance(text) + 24),
                          int(max(gm.height(), tm.height()) + 16))
        self.update()

    def paintEvent(self, e):
        if not self._label:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        gf = QFont("Segoe Fluent Icons"); gf.setPixelSize(15)
        tf = QFont("Segoe UI Variable Text"); tf.setPixelSize(14); tf.setWeight(QFont.DemiBold)
        gm = QFontMetricsF(gf)
        tm = QFontMetricsF(tf)
        gap = 8
        gw = gm.horizontalAdvance(self._glyph)
        tw = tm.horizontalAdvance(self._label)
        start_x = (self.width() - (gw + gap + tw)) / 2
        g_y = (self.height() + gm.ascent() - gm.descent()) / 2
        t_y = (self.height() + tm.ascent() - tm.descent()) / 2
        # Draw icon outline and text outline separately for crisp raised/depressed contrast on both
        gpath = QPainterPath(); gpath.addText(start_x, g_y, gf, self._glyph)
        tpath = QPainterPath(); tpath.addText(start_x + gw + gap, t_y, tf, self._label)
        p.strokePath(gpath, QPen(QColor(0, 0, 0, 230), 3.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.fillPath(gpath, QColor("white"))
        p.strokePath(tpath, QPen(QColor(0, 0, 0, 220), 2.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.fillPath(tpath, QColor("white"))
        p.end()

class FluentCheckBox(QWidget):
    """Windows 11 style rounded checkbox with crisp vector checkmark."""
    toggled = Signal(bool)

    def __init__(self, text="", checked=False, parent=None):
        super().__init__(parent)
        self._text = text
        self._checked = bool(checked)
        self._dark = True
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(24)

    def isChecked(self):
        return self._checked

    def setChecked(self, val):
        val = bool(val)
        if val != self._checked:
            self._checked = val
            self.update()

    def setDark(self, dark):
        self._dark = bool(dark)
        self.update()

    def sizeHint(self):
        f = QFont("Segoe UI Variable Text"); f.setPixelSize(12)
        tw = QFontMetricsF(f).horizontalAdvance(self._text)
        return QSize(int(18 + 8 + tw + 4), 24)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self._checked = not self._checked
            self.update()
            self.toggled.emit(self._checked)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(1, (self.height() - 16) / 2, 16, 16)
        acc = QColor("#4cc2ff") if self._dark else QColor("#0067c0")
        fg = QColor("#ffffff") if self._dark else QColor("#1b1b1b")
        sub = QColor("#a0a0a0") if self._dark else QColor("#666666")
        if self._checked:
            p.setPen(Qt.NoPen)
            p.setBrush(acc)
            p.drawRoundedRect(box, 4, 4)
            chk = QColor("#000000") if self._dark else QColor("#ffffff")
            p.setPen(QPen(chk, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawLine(QPointF(box.left() + 3.8, box.top() + 8.3), QPointF(box.left() + 6.8, box.top() + 11.4))
            p.drawLine(QPointF(box.left() + 6.8, box.top() + 11.4), QPointF(box.left() + 12.2, box.top() + 5.0))
        else:
            p.setPen(QPen(acc if self.underMouse() else sub, 1.4))
            p.setBrush(QColor(255, 255, 255, 16) if (self._dark and self.underMouse()) else Qt.transparent)
            p.drawRoundedRect(box, 4, 4)
        f = QFont("Segoe UI Variable Text"); f.setPixelSize(12)
        p.setFont(f); p.setPen(fg)
        m = QFontMetricsF(f)
        ty = (self.height() + m.ascent() - m.descent()) / 2
        p.drawText(QPointF(box.right() + 8, ty), self._text)
        p.end()

class ToggleSwitch(QWidget):
    """Fluent Windows 11 pill toggle switch with smooth rounded track and thumb."""
    toggled = Signal(bool)

    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self._checked = bool(checked)
        self._dark = True
        self.setFixedSize(44, 22)
        self.setCursor(Qt.PointingHandCursor)

    def isChecked(self):
        return self._checked

    def setChecked(self, val):
        val = bool(val)
        if val != self._checked:
            self._checked = val
            self.update()

    def setDark(self, dark):
        self._dark = bool(dark)
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self._checked = not self._checked
            self.update()
            self.toggled.emit(self._checked)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self._checked:
            accent = QColor("#4cc2ff") if self._dark else QColor("#0067c0")
            p.setPen(Qt.NoPen)
            p.setBrush(accent)
            p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
            p.setBrush(QColor("#000000") if self._dark else QColor("#ffffff"))
            p.drawEllipse(QRectF(r.right() - 16, r.center().y() - 6.5, 13, 13))
        else:
            p.setPen(QPen(QColor("#999999") if self._dark else QColor("#666666"), 1.2))
            p.setBrush(Qt.transparent)
            p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#cccccc") if self._dark else QColor("#555555"))
            p.drawEllipse(QRectF(r.left() + 4, r.center().y() - 6.5, 13, 13))
        p.end()

class SettingsPage(QWidget):
    """In-window Fluent Settings page (not a floating dialog)."""
    backRequested = Signal()

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self._built = False

    def paintEvent(self, e):
        p = QPainter(self)
        paint_mica(self, p)
        p.end()

    def ensure_built(self):
        if self._built:
            self.restyle()
            return
        self._built = True
        from PySide6.QtWidgets import QComboBox, QListView
        prefs = load_prefs()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Top navigation row (below titlebar drag region)
        nav = QHBoxLayout()
        nav.setContentsMargins(20, 40, 24, 8)
        nav.setSpacing(10)
        self.back_btn = QPushButton("\uE72B")
        self.back_btn.setObjectName("back_btn")
        self.back_btn.setFixedSize(36, 36)
        self.back_btn.setCursor(Qt.PointingHandCursor)
        self.back_btn.clicked.connect(self.backRequested.emit)
        nav.addWidget(self.back_btn)
        self.header = QLabel("Settings")
        self.header.setObjectName("header")
        nav.addWidget(self.header, 1)
        outer.addLayout(nav)

        # Centered content column
        body_wrap = QHBoxLayout()
        body_wrap.setContentsMargins(24, 8, 24, 24)
        col = QVBoxLayout()
        col.setSpacing(10)
        container = QWidget()
        container.setMaximumWidth(720)
        container.setLayout(col)
        body_wrap.addStretch(1)
        body_wrap.addWidget(container, 10)
        body_wrap.addStretch(1)
        outer.addLayout(body_wrap, 1)

        def make_card(glyph, title, subtitle, controls):
            c = QFrame(container)
            c.setObjectName("card")
            ly = QHBoxLayout(c)
            ly.setContentsMargins(18, 14, 18, 14)
            ly.setSpacing(14)
            ic = QLabel(glyph)
            ic.setObjectName("card_icon")
            ic.setFixedWidth(24)
            ic.setAlignment(Qt.AlignCenter)
            ly.addWidget(ic)
            txt = QVBoxLayout(); txt.setSpacing(2)
            t = QLabel(title); t.setObjectName("card_title")
            s = QLabel(subtitle); s.setObjectName("card_sub"); s.setWordWrap(True)
            txt.addWidget(t); txt.addWidget(s)
            ly.addLayout(txt, 1)
            for ctrl in controls:
                ly.addWidget(ctrl)
            return c

        sec1 = QLabel("Personalization"); sec1.setObjectName("sec")
        col.addWidget(sec1)

        self.theme_box = QComboBox()
        self.theme_box.setView(QListView())
        self.theme_box.addItems(["Dark", "Light"])
        self.theme_box.setMaxVisibleItems(2)
        self.theme_box.view().setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.theme_box.view().setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.theme_box.setCurrentText("Dark" if prefs["theme"] == "dark" else "Light")
        self.theme_box.setFixedSize(112, 32)
        self.theme_box.currentTextChanged.connect(self._on_theme)

        self.trans_lbl = QLabel("On" if prefs["transparency"] else "Off")
        self.trans_lbl.setObjectName("card_sub")
        self.trans_lbl.setFixedWidth(26)
        self.trans_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.trans_sw = ToggleSwitch(prefs["transparency"])
        self.trans_sw.toggled.connect(self._on_trans)

        self.del_lbl = QLabel("On" if prefs["confirm_delete"] else "Off")
        self.del_lbl.setObjectName("card_sub")
        self.del_lbl.setFixedWidth(26)
        self.del_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.del_sw = ToggleSwitch(prefs["confirm_delete"])
        self.del_sw.toggled.connect(self._on_del)

        col.addWidget(make_card("\uE790", "Theme", "Choose light or dark mode for the viewer", [self.theme_box]))
        col.addWidget(make_card("\uE706", "Transparency", "Enable Mica backdrop and Acrylic menus", [self.trans_lbl, self.trans_sw]))
        col.addWidget(make_card("\uE74D", "Ask before deleting", "Show a confirmation dialog when moving images to Recycle Bin", [self.del_lbl, self.del_sw]))

        sec2 = QLabel("About"); sec2.setObjectName("sec")
        col.addWidget(sec2)

        about = QFrame(container)
        about.setObjectName("card")
        aly = QVBoxLayout(about)
        aly.setContentsMargins(18, 16, 18, 16)
        aly.setSpacing(6)
        top_row = QHBoxLayout()
        app_lbl = QLabel("Viewer"); app_lbl.setObjectName("card_title")
        self.ver_lbl = QLabel(f"Version {app_version()}"); self.ver_lbl.setObjectName("card_sub")
        top_row.addWidget(app_lbl, 1); top_row.addWidget(self.ver_lbl)
        aly.addLayout(top_row)
        creator = QLabel("Created by vuieee"); creator.setObjectName("card_sub")
        aly.addWidget(creator)
        self.links_lbl = QLabel()
        self.links_lbl.setOpenExternalLinks(True)
        aly.addWidget(self.links_lbl)
        col.addWidget(about)
        col.addStretch(1)

        self.restyle()

    def _on_theme(self, text):
        prefs = load_prefs()
        prefs["theme"] = text.lower()
        save_prefs(prefs)
        self.win.apply_theme()
        self.restyle()

    def _on_trans(self, checked):
        prefs = load_prefs()
        prefs["transparency"] = bool(checked)
        self.trans_lbl.setText("On" if checked else "Off")
        save_prefs(prefs)
        self.win.apply_theme()
        self.restyle()

    def _on_del(self, checked):
        prefs = load_prefs()
        prefs["confirm_delete"] = bool(checked)
        self.del_lbl.setText("On" if checked else "Off")
        save_prefs(prefs)

    def restyle(self):
        prefs = load_prefs()
        dark = prefs["theme"] == "dark"
        trans = prefs["transparency"]
        bg = ("rgba(255,255,255,14)" if trans else "#2b2b2b") if dark else ("rgba(255,255,255,165)" if trans else "#ffffff")
        bd = "rgba(255,255,255,14)" if dark else "rgba(0,0,0,12)"
        fg = "#ffffff" if dark else "#1b1b1b"
        sub = "#b5b5b5" if dark else "#5f5f5f"
        acc = "#4cc2ff" if dark else "#0067c0"
        pop_bg = "rgba(255,255,255,16)" if (dark and trans) else ("#2b2b2b" if dark else "#ffffff")
        pop_list_bg = "#2b2b2b" if dark else "#ffffff"
        hv_bg = "rgba(255,255,255,20)" if dark else "rgba(0,0,0,12)"
        self.trans_sw.setDark(dark)
        self.del_sw.setDark(dark)
        self.theme_box.blockSignals(True)
        self.theme_box.setCurrentText("Dark" if dark else "Light")
        self.theme_box.blockSignals(False)
        self.trans_sw.setChecked(prefs["transparency"])
        self.trans_lbl.setText("On" if prefs["transparency"] else "Off")
        self.del_sw.setChecked(prefs["confirm_delete"])
        self.del_lbl.setText("On" if prefs["confirm_delete"] else "Off")
        self.ver_lbl.setText(f"Version {app_version()}")
        self.setStyleSheet(f"""
          QPushButton#back_btn{{font-family:"Segoe Fluent Icons";font-size:14px;color:{fg};background:transparent;border:0;border-radius:6px}}
          QPushButton#back_btn:hover{{background:{hv_bg}}}
          QLabel#header{{font-family:"Segoe UI Variable Display","Segoe UI";font-size:24px;font-weight:600;color:{fg};background:transparent}}
          QLabel#sec{{font-size:13px;font-weight:600;color:{fg};padding-top:10px;background:transparent}}
          QFrame#card{{background:{bg};border:1px solid {bd};border-radius:8px}}
          QLabel#card_icon{{font-family:"Segoe Fluent Icons";font-size:16px;color:{fg};background:transparent}}
          QLabel#card_title{{font-size:13px;font-weight:600;color:{fg};background:transparent}}
          QLabel#card_sub{{font-size:12px;color:{sub};background:transparent}}
          QComboBox{{background:{pop_bg};color:{fg};border:1px solid {bd};border-radius:6px;padding:4px 10px;font-size:13px}}
          QComboBox:hover{{border-color:{acc}}}
          QComboBox::drop-down{{border:0;width:22px}}
          QComboBox QAbstractItemView{{background:{pop_list_bg};color:{fg};border:1px solid {bd};border-radius:6px;padding:4px;outline:0}}
          QComboBox QAbstractItemView::item{{padding:6px 10px;border-radius:4px}}
          QComboBox QAbstractItemView::item:selected{{background:{hv_bg};color:{fg}}}
        """)
        self.links_lbl.setText(
            f'<a style="color:{acc};text-decoration:none" href="https://github.com/vuieee/image-viewer">GitHub repository</a>'
            f'<span style="color:{sub}"> &nbsp;&middot;&nbsp; </span>'
            f'<a style="color:{acc};text-decoration:none" href="https://github.com/vuieee/image-viewer/issues">Report an issue</a>'
        )
        self.update()

class FitStack(QStackedWidget):
    """Stacked widget whose size hints follow only the active page."""
    def sizeHint(self):
        w = self.currentWidget()
        return w.sizeHint() if w else super().sizeHint()

    def minimumSizeHint(self):
        w = self.currentWidget()
        return w.minimumSizeHint() if w else QSize(0, 0)

class CropPreview(QWidget):
    """Interactive live preview with draggable white corner crop brackets."""
    cropChanged = Signal(tuple)  # normalized (x1, y1, x2, y2)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pix = None
        self._crop = (0.0, 0.0, 1.0, 1.0)
        self._img_rect = QRectF()
        self._drag = None
        self._aspect = None  # optional locked width/height ratio
        self.setMinimumHeight(0)
        self.setMouseTracking(True)

    def set_pixmap(self, pix, reset_crop=True):
        self._pix = pix
        if reset_crop:
            self._crop = (0.0, 0.0, 1.0, 1.0)
        self.update()

    def set_crop(self, crop):
        self._crop = crop
        self.update()

    def set_aspect(self, ratio):
        self._aspect = ratio
        self.update()

    def crop_rect_norm(self):
        return self._crop

    def _compute_img_rect(self):
        if self._pix is None or self._pix.isNull():
            return QRectF()
        pad = 24
        avail = self.rect().adjusted(pad, pad, -pad, -pad)
        scaled = self._pix.size().scaled(avail.size(), Qt.KeepAspectRatio)
        x = avail.x() + (avail.width() - scaled.width()) // 2
        y = avail.y() + (avail.height() - scaled.height()) // 2
        return QRectF(x, y, scaled.width(), scaled.height())

    def _crop_screen_rect(self):
        r = self._img_rect
        x1, y1, x2, y2 = self._crop
        return QRectF(r.left() + x1 * r.width(), r.top() + y1 * r.height(),
                      (x2 - x1) * r.width(), (y2 - y1) * r.height())

    def _hit_corner(self, pos):
        c = self._crop_screen_rect()
        if c.isEmpty():
            return None
        tol = 18.0
        for name, pt in (("tl", c.topLeft()), ("tr", c.topRight()),
                         ("bl", c.bottomLeft()), ("br", c.bottomRight())):
            if abs(pos.x() - pt.x()) <= tol and abs(pos.y() - pt.y()) <= tol:
                return name
        return None

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._img_rect = self._compute_img_rect()
            corner = self._hit_corner(e.position())
            if corner:
                self._drag = corner
                e.accept()
                return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        self._img_rect = self._compute_img_rect()
        if not self._drag:
            corner = self._hit_corner(e.position())
            if corner in ("tl", "br"):
                self.setCursor(Qt.SizeFDiagCursor)
            elif corner in ("tr", "bl"):
                self.setCursor(Qt.SizeBDiagCursor)
            else:
                self.unsetCursor()
            return
        r = self._img_rect
        if r.width() <= 1 or r.height() <= 1:
            return
        nx = max(0.0, min(1.0, (e.position().x() - r.left()) / r.width()))
        ny = max(0.0, min(1.0, (e.position().y() - r.top()) / r.height()))
        x1, y1, x2, y2 = self._crop
        min_sz = 0.05
        if self._drag == "tl":
            x1 = min(nx, x2 - min_sz)
            y1 = min(ny, y2 - min_sz)
        elif self._drag == "tr":
            x2 = max(nx, x1 + min_sz)
            y1 = min(ny, y2 - min_sz)
        elif self._drag == "bl":
            x1 = min(nx, x2 - min_sz)
            y2 = max(ny, y1 + min_sz)
        elif self._drag == "br":
            x2 = max(nx, x1 + min_sz)
            y2 = max(ny, y1 + min_sz)
        if self._aspect and self._pix and self._pix.height() > 0:
            # Keep preset aspect ratio in pixel coordinates while dragging
            iw, ih = self._pix.width(), self._pix.height()
            px_w = (x2 - x1) * iw
            px_h = px_w / self._aspect
            nh = px_h / ih
            if self._drag in ("tl", "tr"):
                if y2 - nh < 0:
                    nh = y2
                    nw = nh * ih * self._aspect / iw
                    if self._drag == "tl":
                        x1 = x2 - nw
                    else:
                        x2 = x1 + nw
                y1 = max(0.0, y2 - nh)
            else:
                if y1 + nh > 1:
                    nh = 1.0 - y1
                    nw = nh * ih * self._aspect / iw
                    if self._drag == "bl":
                        x1 = x2 - nw
                    else:
                        x2 = x1 + nw
                y2 = min(1.0, y1 + nh)
        self._crop = (max(0.0, x1), max(0.0, y1), min(1.0, x2), min(1.0, y2))
        self.update()
        self.cropChanged.emit(self._crop)

    def mouseReleaseEvent(self, e):
        if self._drag:
            self._drag = None
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        if self._pix is None or self._pix.isNull():
            return
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        r = self._img_rect = self._compute_img_rect()
        p.drawPixmap(r, self._pix, QRectF(self._pix.rect()))
        c = self._crop_screen_rect()
        # Dim cropped-out region when user drags or selects a preset
        if self._crop != (0.0, 0.0, 1.0, 1.0):
            dim = QColor(0, 0, 0, 135)
            p.fillRect(QRectF(r.left(), r.top(), r.width(), c.top() - r.top()), dim)
            p.fillRect(QRectF(r.left(), c.bottom(), r.width(), r.bottom() - c.bottom()), dim)
            p.fillRect(QRectF(r.left(), c.top(), c.left() - r.left(), c.height()), dim)
            p.fillRect(QRectF(c.right(), c.top(), r.right() - c.right(), c.height()), dim)
            p.setPen(QPen(QColor(255, 255, 255, 110), 1.0))
            p.drawRect(c)
        # Crisp white L-shaped corner crop brackets
        blen = min(22.0, c.width() * 0.22, c.height() * 0.22)
        p.setPen(QPen(QColor("white"), 2.8, Qt.SolidLine, Qt.SquareCap))
        p.drawLine(QPointF(c.left(), c.top()), QPointF(c.left() + blen, c.top()))
        p.drawLine(QPointF(c.left(), c.top()), QPointF(c.left(), c.top() + blen))
        p.drawLine(QPointF(c.right(), c.top()), QPointF(c.right() - blen, c.top()))
        p.drawLine(QPointF(c.right(), c.top()), QPointF(c.right(), c.top() + blen))
        p.drawLine(QPointF(c.left(), c.bottom()), QPointF(c.left() + blen, c.bottom()))
        p.drawLine(QPointF(c.left(), c.bottom()), QPointF(c.left(), c.bottom() - blen))
        p.drawLine(QPointF(c.right(), c.bottom()), QPointF(c.right() - blen, c.bottom()))
        p.drawLine(QPointF(c.right(), c.bottom()), QPointF(c.right(), c.bottom() - blen))
        p.end()

class EditPage(QWidget):
    """In-window MS-Photos-inspired edit page (rotate, flip, aspect-ratio crop, resize)."""
    closed = Signal()
    saved = Signal(str)

    PRESETS = {"Original": None, "1:1": 1.0, "4:3": 4 / 3, "3:2": 3 / 2, "16:9": 16 / 9, "9:16": 9 / 16}

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self._built = False
        self._src = None
        self._path = None
        self._pil_mod = None
        self._state = {"rot": 0, "fh": False, "fv": False, "preset": "Original"}

    def paintEvent(self, e):
        p = QPainter(self)
        paint_mica(self, p)
        p.end()

    def _ensure_built(self):
        if self._built:
            return
        self._built = True
        from PySide6.QtWidgets import QCheckBox, QComboBox, QListView, QSpinBox

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 36, 0, 0)
        root.setSpacing(0)

        # Top toolbar: Save copy / Cancel on the right
        top = QFrame(self); top.setObjectName("edit_top")
        tly = QHBoxLayout(top)
        tly.setContentsMargins(20, 10, 20, 10)
        tly.setSpacing(10)
        tly.addStretch(1)

        self.save_btn = QPushButton("Save copy")
        self.save_btn.setObjectName("edit_primary")
        self.save_btn.setCursor(Qt.PointingHandCursor)
        self.save_btn.clicked.connect(self._save)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setObjectName("edit_btn")
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.clicked.connect(self.closed.emit)
        tly.addWidget(self.save_btn)
        tly.addWidget(self.cancel_btn)
        root.addWidget(top)

        # Live preview with draggable crop corner brackets
        self.preview = CropPreview(self)
        self.preview.cropChanged.connect(self._on_crop_drag)
        root.addWidget(self.preview, 1)

        # Bottom controls: rotate, aspect-ratio preset, flip, reset, and clean resize inputs
        bot = QFrame(self); bot.setObjectName("edit_bot")
        bly = QVBoxLayout(bot)
        bly.setContentsMargins(24, 12, 24, 18)
        bly.setSpacing(10)

        row1 = QHBoxLayout(); row1.setSpacing(10)
        self.rl_btn = QPushButton(); self.rl_btn.setObjectName("edit_icon"); self.rl_btn.setToolTip("Rotate left")
        self.rr_btn = QPushButton(); self.rr_btn.setObjectName("edit_icon"); self.rr_btn.setToolTip("Rotate right")
        self.preset_box = QComboBox()
        self.preset_box.setView(QListView())
        self.preset_box.addItems(list(self.PRESETS.keys()))
        self.preset_box.setEditable(True)
        self.preset_box.lineEdit().setReadOnly(True)
        self.preset_box.lineEdit().setAlignment(Qt.AlignCenter)
        self.preset_box.lineEdit().setCursor(Qt.PointingHandCursor)
        self.preset_box.lineEdit().installEventFilter(self)
        for idx in range(self.preset_box.count()):
            self.preset_box.setItemData(idx, Qt.AlignCenter, Qt.TextAlignmentRole)
        self.preset_box.setMaxVisibleItems(len(self.PRESETS))
        self.preset_box.view().setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.preset_box.view().setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.preset_box.setFixedSize(116, 32)
        self.fh_btn = QPushButton(); self.fh_btn.setObjectName("edit_icon"); self.fh_btn.setToolTip("Flip horizontal")
        self.fv_btn = QPushButton(); self.fv_btn.setObjectName("edit_icon"); self.fv_btn.setToolTip("Flip vertical")
        self.reset_btn = QPushButton("Reset")
        self.reset_btn.setObjectName("edit_ghost")
        self.reset_btn.setCursor(Qt.PointingHandCursor)
        self.reset_btn.clicked.connect(self._reset)

        for b in (self.rl_btn, self.rr_btn, self.fh_btn, self.fv_btn):
            b.setFixedSize(34, 34)
            b.setIconSize(QSize(16, 16))
            b.setCursor(Qt.PointingHandCursor)

        row1.addStretch(1)
        row1.addWidget(self.rl_btn)
        row1.addWidget(self.rr_btn)
        row1.addSpacing(8)
        row1.addWidget(self.preset_box)
        row1.addSpacing(8)
        row1.addWidget(self.fh_btn)
        row1.addWidget(self.fv_btn)
        row1.addSpacing(12)
        row1.addWidget(self.reset_btn)
        row1.addStretch(1)
        bly.addLayout(row1)

        row2 = QHBoxLayout(); row2.setSpacing(10)
        row2.addStretch(1)
        row2.addWidget(QLabel("Width"))
        self.w_spin = QSpinBox(); self.w_spin.setRange(1, 30000); self.w_spin.setFixedWidth(84)
        self.w_spin.setButtonSymbols(QSpinBox.NoButtons)
        self.w_spin.setAlignment(Qt.AlignCenter)
        row2.addWidget(self.w_spin)
        row2.addWidget(QLabel("Height"))
        self.h_spin = QSpinBox(); self.h_spin.setRange(1, 30000); self.h_spin.setFixedWidth(84)
        self.h_spin.setButtonSymbols(QSpinBox.NoButtons)
        self.h_spin.setAlignment(Qt.AlignCenter)
        row2.addWidget(self.h_spin)
        self.lock_box = FluentCheckBox("Lock ratio", checked=True)
        row2.addWidget(self.lock_box)
        row2.addStretch(1)
        bly.addLayout(row2)

        root.addWidget(bot)

        self.rl_btn.clicked.connect(lambda: self._rotate(-90))
        self.rr_btn.clicked.connect(lambda: self._rotate(90))
        self.fh_btn.clicked.connect(lambda: self._flip("fh"))
        self.fv_btn.clicked.connect(lambda: self._flip("fv"))
        self.preset_box.currentTextChanged.connect(self._set_preset)
        self.w_spin.valueChanged.connect(self._on_w)
        self.h_spin.valueChanged.connect(self._on_h)

    def eventFilter(self, obj, e):
        if self._built and obj is self.preset_box.lineEdit() and e.type() == QEvent.MouseButtonRelease:
            self.preset_box.showPopup()
            return True
        return super().eventFilter(obj, e)

    def open_file(self, path):
        self._ensure_built()
        Image, _ = pil()
        self._pil_mod = Image
        self._path = path
        self._src = Image.open(decode(path)).convert("RGBA")
        self._state = {"rot": 0, "fh": False, "fv": False, "preset": "Original"}
        self.preset_box.blockSignals(True)
        self.preset_box.setCurrentText("Original")
        self.preset_box.blockSignals(False)
        self.restyle()
        self._refresh()

    def _oriented_src(self):
        Image = self._pil_mod
        im = self._src
        if self._state["rot"]:
            im = im.rotate(-self._state["rot"], expand=True)
        if self._state["fh"]:
            im = im.transpose(Image.FLIP_LEFT_RIGHT)
        if self._state["fv"]:
            im = im.transpose(Image.FLIP_TOP_BOTTOM)
        return im

    def _apply_ops(self):
        im = self._oriented_src()
        x1, y1, x2, y2 = self.preview.crop_rect_norm()
        if (x1, y1, x2, y2) != (0.0, 0.0, 1.0, 1.0):
            iw, ih = im.size
            cx1 = max(0, min(iw - 1, round(x1 * iw)))
            cy1 = max(0, min(ih - 1, round(y1 * ih)))
            cx2 = max(cx1 + 1, min(iw, round(x2 * iw)))
            cy2 = max(cy1 + 1, min(ih, round(y2 * ih)))
            im = im.crop((cx1, cy1, cx2, cy2))
        return im

    def _on_crop_drag(self, crop):
        if self._src is None:
            return
        im = self._apply_ops()
        self.w_spin.blockSignals(True); self.h_spin.blockSignals(True)
        self.w_spin.setValue(im.width); self.h_spin.setValue(im.height)
        self.w_spin.blockSignals(False); self.h_spin.blockSignals(False)

    def _refresh(self, reset_crop=True):
        oriented = self._oriented_src()
        thumb = oriented.copy()
        thumb.thumbnail((1280, 900))
        raw = thumb.tobytes("raw", "RGBA")
        qi = QImage(raw, thumb.width, thumb.height, thumb.width * 4, QImage.Format_RGBA8888)
        self.preview.set_pixmap(QPixmap.fromImage(qi.copy()), reset_crop=reset_crop)
        im = self._apply_ops()
        self.w_spin.blockSignals(True); self.h_spin.blockSignals(True)
        self.w_spin.setValue(im.width); self.h_spin.setValue(im.height)
        self.w_spin.blockSignals(False); self.h_spin.blockSignals(False)

    def _reset(self):
        self._state = {"rot": 0, "fh": False, "fv": False, "preset": "Original"}
        self.preset_box.blockSignals(True)
        self.preset_box.setCurrentText("Original")
        self.preset_box.blockSignals(False)
        self.preview.set_aspect(None)
        self._refresh(reset_crop=True)

    def _rotate(self, deg):
        self._state["rot"] = (self._state["rot"] + deg) % 360
        self._refresh(reset_crop=True)

    def _flip(self, key):
        self._state[key] = not self._state[key]
        self._refresh(reset_crop=False)

    def _set_preset(self, text):
        self._state["preset"] = text
        ratio = self.PRESETS.get(text)
        self.preview.set_aspect(ratio)
        if ratio and self._src is not None:
            iw, ih = self._oriented_src().size
            if iw / ih > ratio:
                nw = (ih * ratio) / iw
                x = (1.0 - nw) / 2
                self.preview.set_crop((x, 0.0, x + nw, 1.0))
            else:
                nh = (iw / ratio) / ih
                y = (1.0 - nh) / 2
                self.preview.set_crop((0.0, y, 1.0, y + nh))
        else:
            self.preview.set_crop((0.0, 0.0, 1.0, 1.0))
        self._on_crop_drag(self.preview.crop_rect_norm())

    def _on_w(self, val):
        if self.lock_box.isChecked() and self._src is not None:
            im = self._apply_ops()
            self.h_spin.blockSignals(True)
            self.h_spin.setValue(max(1, round(im.height * val / max(1, im.width))))
            self.h_spin.blockSignals(False)

    def _on_h(self, val):
        if self.lock_box.isChecked() and self._src is not None:
            im = self._apply_ops()
            self.w_spin.blockSignals(True)
            self.w_spin.setValue(max(1, round(im.width * val / max(1, im.height))))
            self.w_spin.blockSignals(False)

    def _save(self):
        if self._src is None or self._path is None:
            return
        out = self._apply_ops()
        tw, th = self.w_spin.value(), self.h_spin.value()
        if (tw, th) != out.size:
            out = out.resize((tw, th), self._pil_mod.Resampling.LANCZOS)
        f, _ = QFileDialog.getSaveFileName(
            self, "Save edited copy", str(self._path.with_name(self._path.stem + "_edited.png")))
        if not f:
            return
        if Path(f).suffix.lower() in (".jpg", ".jpeg", ".bmp"):
            out = out.convert("RGB")
        out.save(f)
        self.saved.emit(f)

    def restyle(self):
        if not self._built:
            return
        dark = load_prefs()["theme"] == "dark"
        fg = "#ffffff" if dark else "#1b1b1b"
        sub = "#b5b5b5" if dark else "#5f5f5f"
        bg = "#2b2b2b" if dark else "#ffffff"
        bd = "rgba(255,255,255,24)" if dark else "rgba(0,0,0,22)"
        hv = "rgba(255,255,255,22)" if dark else "rgba(0,0,0,14)"
        acc = "#4cc2ff" if dark else "#0067c0"
        acc_fg = "#000000" if dark else "#ffffff"
        self.rl_btn.setIcon(edit_tool_icon("rl", fg))
        self.rr_btn.setIcon(edit_tool_icon("rr", fg))
        self.fh_btn.setIcon(edit_tool_icon("fh", fg))
        self.fv_btn.setIcon(edit_tool_icon("fv", fg))
        self.lock_box.setDark(dark)
        trans = load_prefs()["transparency"]
        ctrl_bg = ("rgba(255,255,255,14)" if trans else "#2b2b2b") if dark else ("rgba(255,255,255,175)" if trans else "#ffffff")
        list_bg = "#2b2b2b" if dark else "#ffffff"
        self.setStyleSheet(f"""
          QFrame#edit_top,QFrame#edit_bot{{background:transparent;border:0}}
          QLabel{{color:{fg};font-size:12px;font-weight:400;background:transparent}}
          QLabel#edit_tab{{font-family:"Segoe Fluent Icons","Segoe UI Variable Text","Segoe UI";font-size:13px;font-weight:400;color:{fg};border-bottom:2px solid {acc};padding:4px 8px 6px 8px}}
          QPushButton#edit_icon{{background:transparent;border:0;border-radius:6px}}
          QPushButton#edit_icon:hover{{background:{hv}}}
          QPushButton#edit_ghost{{color:{sub};background:transparent;border:1px solid {bd};padding:5px 12px;border-radius:6px;font-size:12px;font-weight:400}}
          QPushButton#edit_ghost:hover{{background:{hv};color:{fg}}}
          QPushButton#edit_btn{{color:{fg};background:{ctrl_bg};border:1px solid {bd};border-radius:6px;padding:6px 16px;font-size:13px;font-weight:400}}
          QPushButton#edit_btn:hover{{background:{hv}}}
          QPushButton#edit_primary{{color:{acc_fg};background:{acc};border:0;border-radius:6px;padding:6px 16px;font-size:13px;font-weight:500}}
          QComboBox,QSpinBox{{background:{ctrl_bg};color:{fg};border:1px solid {bd};border-radius:6px;padding:5px 8px;font-size:13px;font-weight:400}}
          QComboBox QLineEdit{{background:transparent;color:{fg};border:0;padding:0;font-size:13px}}
          QComboBox:hover,QSpinBox:hover{{border-color:{acc}}}
          QComboBox::drop-down{{border:0;width:0px}}
          QComboBox::down-arrow{{image:none;width:0px;height:0px}}
          QComboBox QAbstractItemView{{background:{list_bg};color:{fg};border:1px solid {bd};border-radius:6px;padding:4px;outline:0}}
          QComboBox QAbstractItemView::item{{padding:6px 10px;border-radius:4px}}
          QComboBox QAbstractItemView::item:selected{{background:{hv};color:{fg}}}
        """)
        self.update()

class Window(QMainWindow):
    _dir_ready = Signal(int, object, object)
    _img_ready = Signal(int, object, object)

    def __init__(self, path):
        super().__init__(flags=Qt.Window | Qt.CustomizeWindowHint | Qt.WindowTitleHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAcceptDrops(True)
        self.ahead = Prefetch()
        self.files, self.i = [], 0
        self._scan_gen = 0
        self._load_gen = 0
        self.menu = None
        self._deferred_ready = False
        self.pill = None
        self.anims = []
        self.idle = None
        self.watch = None
        self._dir_ready.connect(self._on_dir_ready)
        self._img_ready.connect(self._on_img_ready)

        self.stack = FitStack(self)
        self.setCentralWidget(self.stack)

        self.video = Canvas(self)
        self.stack.addWidget(self.video)

        self.settings_page = SettingsPage(self)
        self.settings_page.backRequested.connect(self.close_settings)
        self.stack.addWidget(self.settings_page)

        self.edit_page = EditPage(self)
        self.edit_page.closed.connect(self.close_edit)
        self.edit_page.saved.connect(self._on_edit_saved)
        self.stack.addWidget(self.edit_page)

        area = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1280, int(area.width() * .75)), min(800, int(area.height() * .8)))
        self.move(area.center() - self.rect().center())

        self.top = TitleBar(self, objectName="top")
        head = QHBoxLayout(self.top); head.setContentsMargins(12, 0, 0, 0); head.setSpacing(0)
        self.title = Title("Viewer")
        self.title.setFixedHeight(32)
        self.title.setAttribute(Qt.WA_TransparentForMouseEvents)
        head.addWidget(self.title, 1, Qt.AlignTop)
        self.max_button = CaptionButton(MAX, self.maximize, "#4cc2ff")
        close = CaptionButton(CLOSE, self.close, "#ff4d57")
        for w, name in ((CaptionButton(MIN, self.showMinimized, "#4cc2ff"), "win"),
                        (self.max_button, "win"), (close, "close")):
            w.setObjectName(name); w.setFixedSize(46, 32)
            head.addWidget(w, 0, Qt.AlignTop)
        self.top.raise_()

        self.shown, self.last_cursor = False, QCursor.pos()
        self.inside = False
        self.video.viewport().setMouseTracking(True)
        self.edge_cursor = False

        self.open_button = HomeLinkButton("\uE8E5", "Open image", self.pick, self.video)
        self.settings_button = HomeLinkButton("\uE713", "Open settings", self.open_settings, self.video)
        shared_w = max(self.open_button.sizeHint().width(), self.settings_button.sizeHint().width())
        self.open_button.setFixedWidth(shared_w)
        self.settings_button.setFixedWidth(shared_w)
        self.open_button.setVisible(not path)
        self.settings_button.setVisible(not path)

        self.apply_theme()
        if path:
            self.open(Path(path).resolve(), launched=True)
        QTimer.singleShot(0, self._init_deferred)

    def _init_deferred(self):
        """Create non-critical animations, timers, and shortcuts after first frame."""
        if self._deferred_ready:
            return
        self._deferred_ready = True
        anim = QPropertyAnimation(self.top, b"pos", self)
        anim.setDuration(120); anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anims.append(anim)
        self.pill = Pill(self.video)
        self.pill.setAttribute(Qt.WA_TransparentForMouseEvents)
        effect = QGraphicsOpacityEffect(self.pill); self.pill.setGraphicsEffect(effect)
        self.fade = QPropertyAnimation(effect, b"opacity", self)
        self.fade.setDuration(180)
        self.fade.finished.connect(lambda: self.fade.endValue() == 0 and self.pill.hide())
        self.pill.hide()
        self.pill_timer = QTimer(self, singleShot=True, interval=1200, timeout=lambda: self.fade_to(0))
        self.watch = QTimer(self, interval=30, timeout=self.watch_cursor); self.watch.start()
        QApplication.instance().installEventFilter(self)
        for key, fn in (("Left", lambda: self.step(-1)), ("Right", lambda: self.step(1)),
                        ("Space", self._toggle_gif),
                        ("F", self.fullscreen), ("F11", self.fullscreen),
                        ("Esc", self._on_escape),
                        ("Ctrl+O", lambda: self.run(self.pick, "Open…")),
                        ("Ctrl+S", self._on_ctrl_s),
                        ("Ctrl+R", self._on_ctrl_r),
                        ("Ctrl+P", lambda: self.run(self.print_, "Print")),
                        ("Ctrl+C", lambda: self.run(self.copy, "Copy")),
                        ("Ctrl+Shift+C", lambda: self.run(lambda: QApplication.clipboard().setText(f'"{self.path}"'), "Copy as path")),
                        ("Ctrl+E", lambda: self.run(self.edit_image, "Edit")),
                        ("Ctrl+L", lambda: self.run(self.lock_screen, "Lock screen")),
                        ("Ctrl+B", lambda: self.run(self.wallpaper, "Background")),
                        ("Alt+Return", lambda: self.run(self.file_info, "File info")),
                        ("Delete", lambda: self.run(self.delete, "Delete"))):
            QShortcut(QKeySequence(key), self, activated=fn)
        self.idle = QTimer(self, singleShot=True, interval=2000, timeout=self.hide_bars)
        self.place()

    def _toggle_gif(self):
        if self.stack.currentWidget() is self.video and self.video.m.movie is not None:
            self.video.m.toggle_pause()
            self.toast("\ue768" if self.video.m.paused else "\ue769",
                       "Paused" if self.video.m.paused else "Playing")

    def _on_ctrl_s(self):
        if self.stack.currentWidget() is self.edit_page:
            self.edit_page._save()
        else:
            self.run(self.save_as, "Save as")

    def _on_ctrl_r(self):
        if self.stack.currentWidget() is self.edit_page:
            self.edit_page._rotate(90)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            for u in e.mimeData().urls():
                if u.isLocalFile() and Path(u.toLocalFile()).suffix.lower() in MEDIA:
                    e.acceptProposedAction()
                    return
        e.ignore()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            p = Path(u.toLocalFile())
            if p.is_file() and p.suffix.lower() in MEDIA:
                self.close_settings()
                self.close_edit()
                self.open(p.resolve())
                e.acceptProposedAction()
                return

    def _on_escape(self):
        if self.stack.currentWidget() is self.settings_page:
            self.close_settings()
        elif self.stack.currentWidget() is self.edit_page:
            self.close_edit()
        else:
            self.showNormal()

    # ---- window frame ----
    def maximize(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.WindowStateChange and hasattr(self, "max_button"):
            self.max_button.setText(RESTORE if self.isMaximized() else MAX)

    def showEvent(self, e):
        super().showEvent(e)
        if sys.platform == "win32":
            self.acrylic()
        QTimer.singleShot(0, self.fit_window)

    def fit_window(self):
        """Shrink or grow the window to the photo so there is no frame around it."""
        m = self.video.m
        if self.stack.currentWidget() is not self.video:
            return
        if not m.width or self.isMaximized() or self.isFullScreen():
            return
        screen = self.screen()
        area, g = screen.availableGeometry(), screen.geometry()
        most = min(area.width() * .85 / m.width, area.height() * .85 / m.height)
        least = max(320 / m.width, 200 / m.height)
        k = min(most, max(1.0, least))
        w, h = round(m.width * k), round(m.height * k)
        x = area.x() + (area.width() - w) // 2
        y = area.y() + (area.height() - h) // 2
        if sys.platform == "win32" and self.isVisible():
            r = screen.devicePixelRatio()
            ctypes.windll.user32.SetWindowPos(wintypes.HWND(int(self.winId())), None,
                g.x() + round((x - g.x()) * r), g.y() + round((y - g.y()) * r),
                round(w * r), round(h * r), 0x14)
        else:
            self.setGeometry(x, y, w, h)

    def acrylic(self):
        dwm, hwnd = ctypes.windll.dwmapi, wintypes.HWND(int(self.winId()))
        prefs = load_prefs()
        dark = 1 if prefs["theme"] == "dark" else 0
        backdrop = 2 if prefs["transparency"] else 1  # 2=DWMSBT_MAINWINDOW (True Mica), 1=None
        for attr, value in ((20, dark), (33, 2), (34, -2), (38, backdrop)):
            v = ctypes.c_int(value)
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
        margins = (ctypes.c_int * 4)(-1, -1, -1, -1)
        dwm.DwmExtendFrameIntoClientArea(hwnd, margins)
        ctypes.windll.user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x27)

    def nativeEvent(self, kind, message):
        if sys.platform == "win32":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x83 and msg.wParam:
                user32 = ctypes.windll.user32
                if user32.IsZoomed(msg.hWnd):
                    class MonitorInfo(ctypes.Structure):
                        _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                                    ("work", wintypes.RECT), ("flags", wintypes.DWORD)]
                    info = MonitorInfo(size=40)
                    user32.MonitorFromWindow.restype = wintypes.HMONITOR
                    screen = user32.MonitorFromWindow(wintypes.HWND(msg.hWnd), 2)
                    user32.GetMonitorInfoW(wintypes.HMONITOR(screen), ctypes.byref(info))
                    r, work = wintypes.RECT.from_address(msg.lParam), info.work
                    r.left, r.top = work.left, work.top
                    r.right, r.bottom = work.right, work.bottom
                return True, 0
        return False, 0

    def cursor_inside(self):
        if sys.platform != "win32":
            return self.frameGeometry().contains(QCursor.pos())
        point, r = wintypes.POINT(), wintypes.RECT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
        ctypes.windll.user32.GetWindowRect(wintypes.HWND(int(self.winId())), ctypes.byref(r))
        return r.left <= point.x < r.right and r.top <= point.y < r.bottom

    def watch_cursor(self):
        if not self.isVisible() or QApplication.mouseButtons() != Qt.NoButton:
            return
        if self.stack.currentWidget() is not self.video:
            if not self.shown:
                self.slide(True)
            return
        inside = (self.menu is not None and self.menu.isVisible()) or self.cursor_inside()
        if inside != self.inside:
            self.inside = inside
            self.slide(inside)
            if inside and self.idle is not None:
                self.idle.start()

    def moveEvent(self, e):
        super().moveEvent(e)
        self.video.viewport().update()

    def hide_bars(self):
        if self.stack.currentWidget() is not self.video:
            return
        if not (self.isMaximized() or self.isFullScreen()) and self.cursor_inside():
            return
        if self.top.underMouse():
            if self.idle is not None:
                self.idle.start()
        else:
            self.slide(False)

    def eventFilter(self, obj, e):
        kind = e.type()
        if (kind in (QEvent.MouseMove, QEvent.MouseButtonPress)
                and isinstance(obj, QWidget) and obj.window() is self):
            edges = Qt.Edge(0)
            if not (self.isMaximized() or self.isFullScreen()):
                p = self.mapFromGlobal(e.globalPosition().toPoint())
                if p.x() < 6: edges |= Qt.LeftEdge
                if p.x() > self.width() - 7: edges |= Qt.RightEdge
                if p.y() < 6: edges |= Qt.TopEdge
                if p.y() > self.height() - 7: edges |= Qt.BottomEdge
            if self.edge_cursor:
                QApplication.restoreOverrideCursor(); self.edge_cursor = False
            if edges:
                if edges in (Qt.LeftEdge | Qt.TopEdge, Qt.RightEdge | Qt.BottomEdge):
                    shape = Qt.SizeFDiagCursor
                elif edges in (Qt.RightEdge | Qt.TopEdge, Qt.LeftEdge | Qt.BottomEdge):
                    shape = Qt.SizeBDiagCursor
                else:
                    shape = Qt.SizeHorCursor if edges & (Qt.LeftEdge | Qt.RightEdge) else Qt.SizeVerCursor
                QApplication.setOverrideCursor(shape); self.edge_cursor = True
                if kind == QEvent.MouseButtonPress and e.button() == Qt.LeftButton:
                    self.windowHandle().startSystemResize(edges)
                    return True
        return super().eventFilter(obj, e)

    # ---- files ----
    def open(self, path, launched=False):
        self._scan_gen += 1
        self.files = [path]
        self.i = 0
        gen = self._scan_gen
        self.reload()
        QTimer.singleShot(0, lambda p=path, g=gen: self._scan_siblings(p, g))

    def _scan_siblings(self, path, gen):
        import threading
        def work():
            try:
                files = scan_media_dir(path.parent)
            except OSError:
                return
            self._dir_ready.emit(gen, path, files)
        threading.Thread(target=work, daemon=True).start()

    def _update_title_meta(self):
        if len(self.files) > 1 and self.stack.currentWidget() is self.video:
            self.title.set_meta(f"{self.i + 1}/{len(self.files)}")
        else:
            self.title.set_meta("")

    def _on_dir_ready(self, gen, path, files):
        if gen != self._scan_gen or not files:
            return
        current = self.path
        self.files = files
        if current in files:
            self.i = files.index(current)
        elif path in files:
            self.i = files.index(path)
        else:
            self.i = 0
        self._update_title_meta()
        self.prefetch()

    @property
    def path(self):
        return self.files[self.i] if self.files else None

    def _on_img_ready(self, gen, ready, err):
        if gen != self._load_gen:
            return
        if err is not None:
            return self.error(err)
        try:
            self.video.m.play(ready[3], ready)
        except Exception as e:
            self.error(e)
        self.place()
        QTimer.singleShot(50, self.prefetch)

    def reload(self):
        self._load_gen += 1
        if not self.path:
            self.video.m.stop()
            self.video.m.still.setPixmap(QPixmap())
            self.open_button.setVisible(True)
            self.settings_button.setVisible(True)
            return
        self.open_button.setVisible(False)
        self.settings_button.setVisible(False)
        self.video.reset()
        path = self.path
        self.setWindowTitle(path.name)
        self.title.setText(path.name)
        self._update_title_meta()
        ready = self.ahead.take(path)
        ext = path.suffix.lower()
        if ready is None and ext not in ANIMATED:
            try:
                large = ext in CONVERT or path.stat().st_size > 4 * 1024 * 1024
            except OSError:
                large = False
            if large:
                gen = self._load_gen
                cap = screen_cap(self.video)
                import threading
                def work():
                    try:
                        res = read_image(str(decode(path)), cap)
                        self._img_ready.emit(gen, res, None)
                    except Exception as ex:
                        self._img_ready.emit(gen, None, ex)
                threading.Thread(target=work, daemon=True).start()
                self.place()
                return
        try:
            self.video.m.play(ready[3] if ready else str(decode(path)), ready)
        except Exception as e:
            self.error(e)
        self.place()
        QTimer.singleShot(50, self.prefetch)

    def prefetch(self):
        n = len(self.files)
        if n > 1:
            near = {(self.i + d) % n for d in (1, 2, -1)} - {self.i}
            order = sorted(near, key=lambda j: (j - self.i) % n)
            self.ahead.want([self.files[j] for j in order], screen_cap(self.video))

    def step(self, d):
        if self.files and self.stack.currentWidget() is self.video:
            self.i = (self.i + d) % len(self.files)
            self.reload()

    def fullscreen(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    # ---- overlay ----
    def wake(self):
        if QCursor.pos() != self.last_cursor:
            self.last_cursor = QCursor.pos()
            self.slide(True)
            if self.idle is not None:
                self.idle.start()

    def slide(self, show):
        if show == self.shown or not self._deferred_ready:
            return
        self.shown = show
        for anim in self.anims:
            anim.stop()
            anim.setStartValue(anim.targetObject().pos())
            anim.setEndValue(QPoint(0, 0 if show else -52))
            anim.start()

    def place_pill(self):
        self.pill.move((self.video.width() - self.pill.width()) // 2, self.video.height() - 64)

    def toast(self, glyph, text):
        self._init_deferred()
        self.pill.set_toast(glyph, text)
        self.place_pill()
        if self.pill.isHidden():
            self.pill.graphicsEffect().setOpacity(0)
            self.pill.show()
        self.fade_to(1)
        self.pill_timer.start()

    def fade_to(self, value):
        self.fade.stop()
        self.fade.setStartValue(self.pill.graphicsEffect().opacity())
        self.fade.setEndValue(float(value))
        self.fade.start()

    def place(self):
        w, h = self.width(), self.height()
        vw, vh = self.video.width(), self.video.height()
        ow, oh = self.open_button.width(), self.open_button.height()
        sh = self.settings_button.height()
        total_h = oh + 8 + sh
        top_y = (vh - total_h) // 2
        x = (vw - ow) // 2
        self.open_button.move(x, top_y)
        self.settings_button.move(x, top_y + oh + 8)
        self.top.setGeometry(0, 0 if self.shown else -52, w, 52)
        self.top.raise_()
        if self.pill is not None and self.pill.isVisible():
            self.place_pill()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.place()

    # ---- settings page ----
    def open_settings(self):
        self._init_deferred()
        self.settings_page.ensure_built()
        self.stack.setCurrentWidget(self.settings_page)
        self.slide(True)
        self.place()

    def close_settings(self):
        self.stack.setCurrentWidget(self.video)
        name = self.path.name if self.path else "Viewer"
        self.title.setText(name)
        self.setWindowTitle(name)
        self.fit_window()
        self.video.reset()
        self.place()

    def close_edit(self):
        self.stack.setCurrentWidget(self.video)
        name = self.path.name if self.path else "Viewer"
        self.title.setText(name)
        self.setWindowTitle(name)
        self.fit_window()
        self.video.reset()
        self.place()

    def _on_edit_saved(self, out_path):
        self.close_edit()
        self.toast("\ue73e", "Edited copy saved")

    # ---- menu & theme ----
    def _ensure_menu(self):
        if self.menu is None:
            self.build_menu()
        return self.menu

    def build_menu(self):
        dark = load_prefs()["theme"] == "dark"
        icon_fg = "#ffffff" if dark else "#1b1b1b"
        self.menu = AcrylicMenu(self)
        def add(menu, text, fn):
            act = QAction(text, self)
            if text in ICONS:
                act.setIcon(glyph_icon(chr(ICONS[text]), "#ff99a4" if text == "Delete" else icon_fg))
            act.triggered.connect(lambda: self.run(fn, text))
            menu.addAction(act)
            return act
        def open_with():
            import subprocess
            subprocess.Popen(["rundll32", "shell32.dll,OpenAs_RunDLL", str(self.path)])
        def open_explorer():
            import subprocess
            subprocess.Popen(f'explorer /select,"{self.path}"')
        add(self.menu, "Open…", self.pick)
        add(self.menu, "Save as", self.save_as)
        add(self.menu, "Print", self.print_)
        add(self.menu, "Copy", self.copy)
        add(self.menu, "Copy as path", lambda: QApplication.clipboard().setText(f'"{self.path}"'))
        sub = AcrylicMenu("Set as", self.menu)
        sub.setIcon(glyph_icon(chr(0xEB9F), icon_fg)); self.menu.addMenu(sub)
        add(sub, "Lock screen", self.lock_screen)
        add(sub, "Background", self.wallpaper)
        add(self.menu, "File info", self.file_info)
        add(self.menu, "Edit", self.edit_image)
        self.menu.addSeparator()
        add(self.menu, "Open with", open_with)
        add(self.menu, "Open in File Explorer", open_explorer)
        add(self.menu, "Settings", self.open_settings)
        self.menu.addSeparator()
        add(self.menu, "Delete", self.delete)

    def contextMenuEvent(self, e):
        if self.stack.currentWidget() is not self.video:
            return
        self._ensure_menu().popup(e.globalPos())

    def apply_theme(self):
        prefs = load_prefs()
        dark = prefs["theme"] == "dark"
        app = QApplication.instance()
        if hasattr(app.styleHints(), "setColorScheme"):
            app.styleHints().setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
        if sys.platform == "win32" and self.isVisible():
            self.acrylic()
        menu_text = "white" if dark else "#1b1b1b"
        menu_sep = "rgba(255,255,255,24)" if dark else "rgba(0,0,0,22)"
        menu_hover = "rgba(255,255,255,22)" if dark else "rgba(0,0,0,16)"
        menu_dis = "rgba(255,255,255,110)" if dark else "rgba(0,0,0,90)"
        btn_bg = "#2c2c2c" if dark else "#ffffff"
        btn_fg = "white" if dark else "#1b1b1b"
        btn_bd = "#454545" if dark else "#d1d1d1"
        btn_hv = "#383838" if dark else "#f2f2f2"
        dlg_bg = "#202020" if dark else "#f3f3f3"
        self.setStyleSheet(f"""
          QMainWindow,QGraphicsView{{background:transparent;border:0}}
          *{{font-family:"Segoe UI Variable Text","Segoe UI"}}
          #toast{{background:transparent;color:white;border:0;font-size:13px}}
          #open{{background:{btn_bg};color:{btn_fg};border:1px solid {btn_bd};border-radius:8px;padding:8px 16px;font-size:13px}}
          #open:hover{{background:{btn_hv};color:{btn_fg}}}
          QDialog{{background:{dlg_bg}}} QDialog QLabel{{color:{btn_fg};font-size:13px}}
          QDialog QPushButton,QDialog QSpinBox,QDialog QComboBox{{background:{btn_bg};color:{btn_fg};border:1px solid {btn_bd};border-radius:6px;padding:6px 14px;font-size:13px}}
          QDialog QPushButton:hover,QDialog QComboBox:hover{{background:{btn_hv}}} QDialog QPushButton:default{{border-color:#4cc2ff}}
          QPushButton#win,QPushButton#close{{font-family:"Segoe Fluent Icons","Segoe MDL2 Assets";font-size:10px;color:white;border:0;padding:0;background:transparent}}
          QPushButton#win:hover{{color:#4cc2ff;background:transparent}}
          QPushButton#close:hover{{color:#ff4d57;background:transparent}}
          #top QLabel{{font-size:12px;color:white}}
          #top{{background:transparent}}
          QMenu{{background:transparent;color:{menu_text};padding:4px;border:0}}
          QMenu::separator{{height:1px;background:{menu_sep};margin:4px 8px}}
          QMenu::item{{padding:8px 24px 8px 10px;margin:1px 2px;border-radius:4px;background:transparent}}
          QMenu::icon{{padding-left:10px}} QMenu::item:selected{{background:{menu_hover}}}
          QMenu::item:disabled{{color:{menu_dis}}}""")
        self.menu = None
        self.video.viewport().update()
        self.settings_page.update()

    def run(self, fn, name):
        if not self.path and name not in ("Open…", "Settings"):
            return
        try:
            fn()
        except Exception as e:
            return self.error(e)
        done = {"Copy": "Copied", "Copy as path": "Path copied",
                "Background": "Background set", "Lock screen": "Lock screen set"}
        if name in done:
            self.toast("\ue73e", done[name])

    def error(self, msg):
        QMessageBox.warning(self, "Viewer", str(msg))

    def pick(self):
        images = " ".join(f"*{x}" for x in sorted(MEDIA))
        prefs = load_prefs()
        start = prefs["last_dir"] if (prefs["last_dir"] and os.path.isdir(prefs["last_dir"])) else ""
        f, _ = QFileDialog.getOpenFileName(self, "Open image", start, f"Images ({images})")
        if f:
            p = Path(f).resolve()
            prefs["last_dir"] = str(p.parent)
            save_prefs(prefs)
            self.close_settings()
            self.open(p)

    def still(self):
        """Current picture; for animated GIFs, the current frame."""
        if self.path.suffix.lower() == ".gif":
            out = tmp_dir() / "frame.png"
            self.video.m.movie.currentImage().save(str(out))
            return out
        return decode(self.path)

    def save_as(self):
        import shutil
        Image, _ = pil()
        prefs = load_prefs()
        start = str(self.path)
        f, _ = QFileDialog.getSaveFileName(self, "Save as", start)
        if f and Path(f).resolve() != self.path:
            prefs["last_dir"] = str(Path(f).resolve().parent)
            save_prefs(prefs)
            if Path(f).suffix.lower() == self.path.suffix.lower():
                shutil.copy2(self.path, f)
            else:
                Image.open(self.still()).convert("RGB").save(f)

    def print_(self):
        from PySide6.QtPrintSupport import QPrinter, QPrintDialog
        printer = QPrinter(QPrinter.HighResolution)
        if QPrintDialog(printer, self).exec():
            img = QImage(str(self.still()))
            p = QPainter(printer)
            r = p.viewport()
            s = img.size().scaled(r.size(), Qt.KeepAspectRatio)
            p.drawImage(QRect(r.topLeft(), s), img)
            p.end()

    def copy(self):
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(self.path))])
        data.setImageData(QImage(str(self.still())))
        QApplication.clipboard().setMimeData(data)

    def picture_for_windows(self):
        if self.path.suffix.lower() in {".jpg", ".jpeg", ".jfif", ".png", ".bmp"}:
            return str(self.path)
        Image, _ = pil()
        out = Path(os.environ.get("LOCALAPPDATA") or tmp_dir()) / "Viewer" / "wallpaper.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        Image.open(self.still()).convert("RGB").save(out)
        return str(out)

    def wallpaper(self):
        if not ctypes.windll.user32.SystemParametersInfoW(20, 0, self.picture_for_windows(), 3):
            raise OSError("Windows did not accept the background.")

    def lock_screen(self):
        import asyncio
        from winrt.windows.storage import StorageFile
        from winrt.windows.system.userprofile import LockScreen
        path = self.picture_for_windows()
        async def go():
            f = await StorageFile.get_file_from_path_async(path)
            await LockScreen.set_image_file_async(f)
        asyncio.run(go())

    def real_size(self):
        m = self.video.m
        if m.movie is None and m.real.isValid():
            return f"{m.real.width()} × {m.real.height()}"
        return f"{m.width} × {m.height}"

    def file_info(self):
        import math
        from PySide6.QtWidgets import QDialog, QFormLayout, QScrollArea
        path = self.path
        s = path.stat()
        m = self.video.m
        w = m.real.width() if (m.movie is None and m.real.isValid()) else m.width
        h = m.real.height() if (m.movie is None and m.real.isValid()) else m.height

        # File rows
        if s.st_size >= 1048576:
            size_str = f"{s.st_size / 1048576:.2f} MB ({s.st_size:,} bytes)"
        else:
            size_str = f"{s.st_size / 1024:.1f} KB ({s.st_size:,} bytes)"
        ext = path.suffix.lower().lstrip(".").upper() or "Unknown"
        file_rows = [
            ("Name", path.name),
            ("Type", f"{ext} image"),
            ("Location", str(path.parent)),
            ("Size", size_str),
            ("Created", QDateTime.fromSecsSinceEpoch(int(s.st_ctime)).toString("yyyy-MM-dd  HH:mm:ss")),
            ("Modified", QDateTime.fromSecsSinceEpoch(int(s.st_mtime)).toString("yyyy-MM-dd  HH:mm:ss")),
            ("Accessed", QDateTime.fromSecsSinceEpoch(int(s.st_atime)).toString("yyyy-MM-dd  HH:mm:ss")),
        ]

        # Image rows
        img_rows = []
        if w > 0 and h > 0:
            g = math.gcd(w, h)
            mp = (w * h) / 1_000_000
            img_rows.append(("Dimensions", f"{w} × {h} px"))
            img_rows.append(("Megapixels", f"{mp:.2f} MP"))
            img_rows.append(("Aspect ratio", f"{w // g}:{h // g}"))
        if m.movie is not None and m.movie.frameCount() > 1:
            img_rows.append(("Frames", str(m.movie.frameCount())))

        # Extended metadata & EXIF via Pillow (lazy-loaded)
        exif_rows = []
        try:
            Image, _ = pil()
            from PIL import ExifTags
            with Image.open(path) as im:
                if im.format and im.format.upper() != ext:
                    file_rows[1] = ("Type", f"{im.format} ({ext})")
                img_rows.append(("Color mode", im.mode))
                dpi = im.info.get("dpi")
                if dpi and isinstance(dpi, tuple) and len(dpi) >= 2:
                    try:
                        img_rows.append(("DPI", f"{round(float(dpi[0]))} × {round(float(dpi[1]))}"))
                    except Exception:
                        pass
                raw_exif = im.getexif()
                if raw_exif:
                    tag_map = {v: k for k, v in ExifTags.TAGS.items()}
                    def get_tag(name, src=raw_exif):
                        tid = tag_map.get(name)
                        return src.get(tid) if tid is not None else None
                    # Also pull SubIFD (Exif offset)
                    sub_exif = {}
                    try:
                        sub_exif = raw_exif.get_ifd(0x8769) or {}
                    except Exception:
                        pass
                    def get_sub(name):
                        tid = tag_map.get(name)
                        return sub_exif.get(tid) if tid is not None else None
                    make = str(get_tag("Make") or "").strip()
                    model = str(get_tag("Model") or "").strip()
                    if make or model:
                        cam = model if (make and model.lower().startswith(make.lower())) else f"{make} {model}".strip()
                        exif_rows.append(("Camera", cam))
                    lens = get_sub("LensModel")
                    if lens:
                        exif_rows.append(("Lens", str(lens).strip()))
                    dt = get_sub("DateTimeOriginal") or get_tag("DateTime")
                    if dt:
                        exif_rows.append(("Date taken", str(dt).strip()))
                    exp = get_sub("ExposureTime")
                    if exp:
                        try:
                            val = float(exp)
                            exif_rows.append(("Exposure", f"1/{round(1/val)} s" if 0 < val < 1 else f"{val:.2f} s"))
                        except Exception:
                            exif_rows.append(("Exposure", str(exp)))
                    fnum = get_sub("FNumber")
                    if fnum:
                        try:
                            exif_rows.append(("Aperture", f"f/{float(fnum):.1f}"))
                        except Exception:
                            exif_rows.append(("Aperture", f"f/{fnum}"))
                    iso = get_sub("ISOSpeedRatings") or get_sub("PhotographicSensitivity")
                    if iso:
                        exif_rows.append(("ISO", str(iso)))
                    fl = get_sub("FocalLength")
                    if fl:
                        try:
                            exif_rows.append(("Focal length", f"{float(fl):.1f} mm"))
                        except Exception:
                            exif_rows.append(("Focal length", f"{fl} mm"))
                    flash = get_sub("Flash")
                    if flash is not None:
                        try:
                            exif_rows.append(("Flash", "Fired" if (int(flash) & 1) else "Did not fire"))
                        except Exception:
                            pass
                    sw = get_tag("Software")
                    if sw:
                        exif_rows.append(("Software", str(sw).strip()))
                    # GPS info if present
                    try:
                        gps = raw_exif.get_ifd(0x8825) or {}
                        if 2 in gps and 4 in gps:
                            def dms(vals, ref):
                                d = float(vals[0]) + float(vals[1]) / 60 + float(vals[2]) / 3600
                                return -d if ref in ("S", "W") else d
                            lat = dms(gps[2], gps.get(1, "N"))
                            lon = dms(gps[4], gps.get(3, "E"))
                            exif_rows.append(("GPS", f"{lat:.5f}, {lon:.5f}"))
                    except Exception:
                        pass
        except Exception:
            pass

        dark = load_prefs()["theme"] == "dark"
        trans = load_prefs()["transparency"]
        dlg_bg = "#202020" if dark else "#f3f3f3"
        card_bg = ("rgba(255,255,255,14)" if trans else "#2b2b2b") if dark else ("rgba(255,255,255,165)" if trans else "#ffffff")
        bd = "rgba(255,255,255,14)" if dark else "rgba(0,0,0,12)"
        fg = "#ffffff" if dark else "#1b1b1b"
        sub = "#a8a8a8" if dark else "#5f5f5f"
        sb_bg = "rgba(255,255,255,65)" if dark else "rgba(0,0,0,55)"
        sb_hv = "rgba(255,255,255,110)" if dark else "rgba(0,0,0,95)"

        class InfoDialog(QDialog):
            def showEvent(self, e):
                if sys.platform == "win32":
                    dwm, hwnd = ctypes.windll.dwmapi, wintypes.HWND(int(self.winId()))
                    backdrop = 2 if trans else 1
                    for attr, val in ((20, 1 if dark else 0), (33, 2), (38, backdrop)):
                        v = ctypes.c_int(val)
                        dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
                    margins = (ctypes.c_int * 4)(-1, -1, -1, -1)
                    dwm.DwmExtendFrameIntoClientArea(hwnd, margins)
                super().showEvent(e)

            def paintEvent(self, e):
                p = QPainter(self)
                paint_mica(self, p)
                p.end()

        dlg = InfoDialog(self)
        dlg.setWindowTitle("File info")
        dlg.setMinimumWidth(460)
        dlg.setStyleSheet(f"""
          QDialog{{background:{dlg_bg}}}
          QScrollArea{{background:transparent;border:0}}
          QWidget#info_inner{{background:transparent}}
          QFrame#info_card{{background:{card_bg};border:1px solid {bd};border-radius:8px}}
          QLabel#info_sec{{font-size:12px;font-weight:600;color:{fg};padding-top:4px;background:transparent}}
          QLabel#info_k{{font-size:12px;color:{sub};background:transparent}}
          QLabel#info_v{{font-size:12px;color:{fg};background:transparent}}
          QScrollBar:vertical{{background:transparent;width:6px;margin:2px 0}}
          QScrollBar::handle:vertical{{background:{sb_bg};border-radius:3px;min-height:28px}}
          QScrollBar::handle:vertical:hover{{background:{sb_hv}}}
          QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical,QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{{background:transparent;height:0}}
          QPushButton{{background:{card_bg};color:{fg};border:1px solid {bd};border-radius:6px;padding:6px 20px;font-size:13px}}
          QPushButton:hover{{border-color:{"#4cc2ff" if dark else "#0067c0"}}}
        """)

        outer = QVBoxLayout(dlg)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(10)

        scroll = QScrollArea(dlg)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget(); inner.setObjectName("info_inner")
        ily = QVBoxLayout(inner)
        ily.setContentsMargins(0, 0, 6, 0)
        ily.setSpacing(8)

        def add_section(title, rows):
            if not rows:
                return
            sec = QLabel(title); sec.setObjectName("info_sec")
            ily.addWidget(sec)
            card = QFrame(); card.setObjectName("info_card")
            form = QFormLayout(card)
            form.setContentsMargins(14, 10, 14, 10)
            form.setHorizontalSpacing(16)
            form.setVerticalSpacing(6)
            form.setLabelAlignment(Qt.AlignLeft | Qt.AlignTop)
            for k, v in rows:
                kl = QLabel(k); kl.setObjectName("info_k")
                vl = QLabel(str(v)); vl.setObjectName("info_v")
                vl.setWordWrap(True)
                vl.setTextInteractionFlags(Qt.TextSelectableByMouse)
                form.addRow(kl, vl)
            ily.addWidget(card)

        add_section("File", file_rows)
        add_section("Image", img_rows)
        add_section("Camera & EXIF", exif_rows)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

        btn_row = QHBoxLayout()
        copy_all_btn = QPushButton("Copy all")
        def copy_all():
            lines = []
            for sec, rows in (("File", file_rows), ("Image", img_rows), ("Camera & EXIF", exif_rows)):
                if rows:
                    lines.append(f"[{sec}]")
                    lines.extend(f"{k}: {v}" for k, v in rows)
                    lines.append("")
            QApplication.clipboard().setText("\n".join(lines).strip())
            self.toast("\ue73e", "Info copied")
        copy_all_btn.clicked.connect(copy_all)
        btn_row.addWidget(copy_all_btn)
        btn_row.addStretch(1)
        ok_btn = QPushButton("Close"); ok_btn.setDefault(True)
        ok_btn.clicked.connect(dlg.accept)
        btn_row.addWidget(ok_btn)
        outer.addLayout(btn_row)

        # Auto-size vertically so normal images show everything without needing a scrollbar
        inner.adjustSize()
        max_h = int(self.screen().availableGeometry().height() * 0.8)
        want_h = inner.sizeHint().height() + 86
        dlg.resize(480, min(want_h, max_h))
        dlg.exec()

    def edit_image(self):
        """Open the in-window Edit page (no floating dialog)."""
        if self.path.suffix.lower() == ".gif":
            return self.error("Editing works on still images only.")
        self._init_deferred()
        self.edit_page.open_file(self.path)
        self.stack.setCurrentWidget(self.edit_page)
        self.slide(True)
        self.place()

    def delete(self):
        if load_prefs()["confirm_delete"]:
            if QMessageBox.question(self, "Delete", f"Move {self.path.name} to the Recycle Bin?") != QMessageBox.Yes:
                return
        from send2trash import send2trash
        self.video.m.stop()
        send2trash(str(self.path))
        del self.files[self.i]
        self.i = min(self.i, max(0, len(self.files) - 1))
        self.reload()

    def closeEvent(self, e):
        self.video.m.stop()
        self.hide()
        self.ahead.shutdown()
        if _TMP is not None:
            import shutil
            shutil.rmtree(_TMP, ignore_errors=True)
        e.accept()

_IPC_NAME = "vuieee_Viewer_SingleInstance"

if __name__ == "__main__":
    app = QApplication(sys.argv)
    arg = str(Path(sys.argv[1]).resolve()) if len(sys.argv) > 1 else ""
    # Single-instance forwarding (no background process; exits immediately if forwarded)
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    sock = QLocalSocket()
    sock.connectToServer(_IPC_NAME)
    if sock.waitForConnected(80):
        if arg:
            sock.write(arg.encode("utf-8"))
            sock.flush()
            sock.waitForBytesWritten(200)
        sock.disconnectFromServer()
        sys.exit(0)
    if sys.platform == "win32":
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("vuieee.Viewer")
    app.setWindowIcon(QIcon(str(Path(getattr(sys, "_MEIPASS", HERE)) / "viewer.ico")))
    w = Window(arg or None)
    server = QLocalServer(app)
    QLocalServer.removeServer(_IPC_NAME)
    if server.listen(_IPC_NAME):
        def _on_ipc():
            conn = server.nextPendingConnection()
            if conn and conn.waitForReadyRead(200):
                incoming = bytes(conn.readAll()).decode("utf-8", errors="ignore").strip()
                if incoming and Path(incoming).is_file():
                    w.close_settings()
                    w.close_edit()
                    w.open(Path(incoming).resolve())
                w.raise_()
                w.activateWindow()
            if conn:
                conn.disconnectFromServer()
        server.newConnection.connect(_on_ipc)
    w.show()
    sys.exit(app.exec())
