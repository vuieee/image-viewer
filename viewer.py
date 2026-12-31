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
            self.pool = ThreadPoolExecutor(max_workers=1)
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
    Image, ImageOps = pil()
    if ext in RAW:
        import rawpy
        with rawpy.imread(str(path)) as raw:
            Image.fromarray(raw.postprocess(use_camera_wb=True)).save(out, compress_level=1)
    else:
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

    def apply(self):
        s = self.scale_now()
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
        new = max(-2.0, min(5.0, self.tz + e.angleDelta().y() / 480))
        if self.tz * new < 0 or abs(new) < .1:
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
    def paintEvent(self, e):
        font = QFont("Segoe UI Variable Text"); font.setPixelSize(13)
        outlined(self, self.text(), font, QColor("white"), 3)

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

_PREFS_DEFAULT = {"theme": "dark", "transparency": True}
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

_wall = {}
_wall_loading = False

def _wall_cache_files():
    base = Path(os.environ.get("LOCALAPPDATA", os.environ.get("TEMP", "."))) / "Viewer"
    return base / "wall_thumb.png", base / "wall_meta.txt"

def _compute_wallpaper_img(path, size):
    reader = QImageReader(path)
    src = reader.size()
    if not src.isValid():
        return QImage()
    tw, th = max(1, size.width() // 12), max(1, size.height() // 12)
    if src.width() > tw * 4 and src.height() > th * 4:
        scaled = src.scaled(size.width(), size.height(), Qt.KeepAspectRatioByExpanding)
        if path.lower().endswith((".jpg", ".jpeg", ".jfif")):
            reader.setScaledSize(scaled)
    img = reader.read()
    if img.isNull():
        return QImage()
    img = img.scaled(size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    img = img.copy((img.width() - size.width()) // 2, (img.height() - size.height()) // 2,
                   size.width(), size.height())
    small = img.scaled(tw, th, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    for _ in range(2):
        half = small.scaled(max(1, tw // 3), max(1, th // 3), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        small = half.scaled(tw, th, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return small

def _load_wallpaper_async(size, on_ready):
    global _wall_loading
    if _wall_loading:
        return
    _wall_loading = True
    import threading

    def work():
        global _wall_loading
        try:
            path = ""
            if sys.platform == "win32":
                buf = ctypes.create_unicode_buffer(520)
                ctypes.windll.user32.SystemParametersInfoW(0x73, 520, buf, 0)
                path = buf.value
            mtime = os.path.getmtime(path) if (path and os.path.isfile(path)) else 0
            key = (path, mtime, size.width(), size.height())
            if key in _wall:
                return
            thumb_file, meta_file = _wall_cache_files()
            meta_str = f"{path}\n{mtime}\n{size.width()}\n{size.height()}"
            img = QImage()
            try:
                if meta_file.is_file() and thumb_file.is_file() and meta_file.read_text(encoding="utf-8") == meta_str:
                    img = QImage(str(thumb_file))
            except OSError:
                pass
            if img.isNull() and path:
                img = _compute_wallpaper_img(path, size)
                if not img.isNull():
                    try:
                        thumb_file.parent.mkdir(parents=True, exist_ok=True)
                        img.save(str(thumb_file), "PNG")
                        meta_file.write_text(meta_str, encoding="utf-8")
                    except OSError:
                        pass
            on_ready(key, img)
        finally:
            _wall_loading = False

    threading.Thread(target=work, daemon=True).start()

def wallpaper_blur(size, widget=None):
    if _wall:
        return next(iter(_wall.values()))
    if widget is not None:
        win = widget.window()
        if hasattr(win, "request_wallpaper"):
            win.request_wallpaper(size)
    return QPixmap()

def paint_mica(widget, p, lift=0):
    """Paint the part of the blurred wallpaper that lies behind this widget."""
    prefs = load_prefs()
    dark = prefs["theme"] == "dark"
    p.fillRect(widget.rect(), QColor(32, 32, 32) if dark else QColor(243, 243, 243))
    if not prefs["transparency"]:
        return
    screen = widget.screen().geometry()
    back = wallpaper_blur(screen.size(), widget)
    if not back.isNull():
        at = widget.mapToGlobal(QPoint(0, 0)) - screen.topLeft()
        kx, ky = back.width() / screen.width(), back.height() / screen.height()
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(QRectF(widget.rect()), back, QRectF(at.x() * kx, at.y() * ky,
                     widget.width() * kx, widget.height() * ky))
        tint = QColor(10 + lift, 12 + lift, 20 + lift, 165) if dark else QColor(245, 245, 248, 185)
        p.fillRect(widget.rect(), tint)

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

class Pill(QLabel):
    """Floating outlined text toast (no background container) so it reads on any image."""
    def __init__(self, view):
        super().__init__(view, objectName="toast")
        self.view = view
        self._glyph = ""
        self._label = ""

    def set_toast(self, glyph, text):
        self._glyph = glyph
        self._label = text
        gf = QFont("Segoe Fluent Icons"); gf.setPixelSize(14)
        tf = QFont("Segoe UI Variable Text"); tf.setPixelSize(14); tf.setWeight(QFont.DemiBold)
        gm = QFontMetricsF(gf)
        tm = QFontMetricsF(tf)
        gap = 8
        self.setFixedSize(int(gm.horizontalAdvance(glyph) + gap + tm.horizontalAdvance(text) + 16),
                          int(max(gm.height(), tm.height()) + 12))
        self.update()

    def paintEvent(self, e):
        if not self._label:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        gf = QFont("Segoe Fluent Icons"); gf.setPixelSize(14)
        tf = QFont("Segoe UI Variable Text"); tf.setPixelSize(14); tf.setWeight(QFont.DemiBold)
        gm = QFontMetricsF(gf)
        tm = QFontMetricsF(tf)
        gap = 8
        gw = gm.horizontalAdvance(self._glyph)
        tw = tm.horizontalAdvance(self._label)
        start_x = (self.width() - (gw + gap + tw)) / 2
        g_y = (self.height() + gm.ascent() - gm.descent()) / 2
        t_y = (self.height() + tm.ascent() - tm.descent()) / 2
        path = QPainterPath()
        path.addText(start_x, g_y, gf, self._glyph)
        path.addText(start_x + gw + gap, t_y, tf, self._label)
        p.strokePath(path, QPen(QColor(0, 0, 0, 220), 2.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.fillPath(path, QColor("white"))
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

        col.addWidget(make_card("\uE790", "Theme", "Choose light or dark mode for the viewer", [self.theme_box]))
        col.addWidget(make_card("\uE706", "Transparency", "Enable Mica backdrop and Acrylic menus", [self.trans_lbl, self.trans_sw]))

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

    def restyle(self):
        prefs = load_prefs()
        dark = prefs["theme"] == "dark"
        bg = "rgba(43,43,43,210)" if dark else "rgba(255,255,255,220)"
        bd = "rgba(255,255,255,18)" if dark else "rgba(0,0,0,18)"
        fg = "#ffffff" if dark else "#1b1b1b"
        sub = "#b5b5b5" if dark else "#5f5f5f"
        acc = "#4cc2ff" if dark else "#0067c0"
        pop_bg = "#2b2b2b" if dark else "#ffffff"
        hv_bg = "rgba(255,255,255,20)" if dark else "rgba(0,0,0,12)"
        self.trans_sw.setDark(dark)
        self.theme_box.blockSignals(True)
        self.theme_box.setCurrentText("Dark" if dark else "Light")
        self.theme_box.blockSignals(False)
        self.trans_sw.setChecked(prefs["transparency"])
        self.trans_lbl.setText("On" if prefs["transparency"] else "Off")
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
          QComboBox QAbstractItemView{{background:{pop_bg};color:{fg};border:1px solid {bd};border-radius:6px;padding:4px;outline:0}}
          QComboBox QAbstractItemView::item{{padding:6px 10px;border-radius:4px}}
          QComboBox QAbstractItemView::item:selected{{background:{hv_bg};color:{fg}}}
        """)
        self.links_lbl.setText(
            f'<a style="color:{acc};text-decoration:none" href="https://github.com/vuieee/image-viewer">GitHub repository</a>'
            f'<span style="color:{sub}"> &nbsp;&middot;&nbsp; </span>'
            f'<a style="color:{acc};text-decoration:none" href="https://github.com/vuieee/image-viewer/issues">Report an issue</a>'
        )
        self.update()

class Window(QMainWindow):
    _wall_ready = Signal(object, object)
    _dir_ready = Signal(int, object, object)
    _img_ready = Signal(int, object, object)

    def __init__(self, path):
        super().__init__(flags=Qt.Window | Qt.CustomizeWindowHint | Qt.WindowTitleHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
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
        self._wall_ready.connect(self._on_wallpaper_ready)
        self._dir_ready.connect(self._on_dir_ready)
        self._img_ready.connect(self._on_img_ready)

        self.stack = QStackedWidget(self)
        self.setCentralWidget(self.stack)

        self.video = Canvas(self)
        self.stack.addWidget(self.video)

        self.settings_page = SettingsPage(self)
        self.settings_page.backRequested.connect(self.close_settings)
        self.stack.addWidget(self.settings_page)

        area = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1280, int(area.width() * .75)), min(800, int(area.height() * .8)))
        self.move(area.center() - self.rect().center())

        self.top = TitleBar(self, objectName="top")
        head = QHBoxLayout(self.top); head.setContentsMargins(12, 0, 0, 0); head.setSpacing(0)
        self.title = Title("Photos")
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

        self.open_button = QPushButton("Open image", self.video, clicked=self.pick, objectName="open")
        self.settings_button = QPushButton("Open settings", self.video, clicked=self.open_settings, objectName="open")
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
                        ("Space", lambda: self.video.m.toggle_pause()),
                        ("F", self.fullscreen), ("F11", self.fullscreen),
                        ("Esc", self._on_escape),
                        ("Ctrl+O", lambda: self.run(self.pick, "Open…")),
                        ("Ctrl+S", lambda: self.run(self.save_as, "Save as")),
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

    def _on_escape(self):
        if self.stack.currentWidget() is self.settings_page:
            self.close_settings()
        else:
            self.showNormal()

    def request_wallpaper(self, size):
        _load_wallpaper_async(size, lambda key, img: self._wall_ready.emit(key, img))

    def _on_wallpaper_ready(self, key, img):
        if not img.isNull():
            _wall.clear()
            _wall[key] = QPixmap.fromImage(img)
            self.video.viewport().update()
            self.settings_page.update()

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
        if self.stack.currentWidget() is self.settings_page:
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
        dark = 1 if load_prefs()["theme"] == "dark" else 0
        for attr, value in ((20, dark), (33, 2), (34, -2), (38, 2)):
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
        if self.stack.currentWidget() is self.settings_page:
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
        if self.stack.currentWidget() is self.settings_page:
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
        ow, oh = self.open_button.sizeHint().width(), self.open_button.sizeHint().height()
        sw = self.settings_button.sizeHint().width()
        total_h = oh + 10 + self.settings_button.sizeHint().height()
        top_y = (vh - total_h) // 2
        self.open_button.move((vw - ow) // 2, top_y)
        self.settings_button.move((vw - sw) // 2, top_y + oh + 10)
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
        self.title.setText("Settings")
        self.stack.setCurrentWidget(self.settings_page)
        self.slide(True)
        self.place()

    def close_settings(self):
        self.stack.setCurrentWidget(self.video)
        name = self.path.name if self.path else "Photos"
        self.title.setText(name)
        self.setWindowTitle(name)
        self.place()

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
        if self.stack.currentWidget() is self.settings_page:
            return
        self._ensure_menu().popup(e.globalPos())

    def apply_theme(self):
        prefs = load_prefs()
        dark = prefs["theme"] == "dark"
        app = QApplication.instance()
        if hasattr(app.styleHints(), "setColorScheme"):
            app.styleHints().setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
        if sys.platform == "win32" and self.isVisible():
            v = ctypes.c_int(1 if dark else 0)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(int(self.winId())), 20, ctypes.byref(v), ctypes.sizeof(v))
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
        f, _ = QFileDialog.getOpenFileName(self, "Open image", "", f"Images ({images})")
        if f:
            self.close_settings()
            self.open(Path(f).resolve())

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
        f, _ = QFileDialog.getSaveFileName(self, "Save as", str(self.path))
        if f and Path(f).resolve() != self.path:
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
        s = self.path.stat()
        QMessageBox.information(self, "File info",
            f"{self.path}\n{self.real_size()}\n{s.st_size / 1048576:.2f} MB\n"
            f"Modified {QDateTime.fromSecsSinceEpoch(int(s.st_mtime)).toString('yyyy-MM-dd HH:mm')}")

    def edit_image(self):
        """Edit dialog: rotate, flip, aspect-ratio crop presets, and resize."""
        if self.path.suffix.lower() == ".gif":
            return self.error("Editing works on still images only.")
        from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QListView, QSpinBox
        Image, _ = pil()
        src = Image.open(decode(self.path)).convert("RGBA")
        state = {"rot": 0, "fh": False, "fv": False, "preset": "Original"}
        presets = {"Original": None, "1:1": 1.0, "4:3": 4 / 3, "3:2": 3 / 2, "16:9": 16 / 9, "9:16": 9 / 16}

        def apply_ops(im):
            if state["rot"]:
                im = im.rotate(-state["rot"], expand=True)
            if state["fh"]:
                im = im.transpose(Image.FLIP_LEFT_RIGHT)
            if state["fv"]:
                im = im.transpose(Image.FLIP_TOP_BOTTOM)
            ratio = presets.get(state["preset"])
            if ratio:
                iw, ih = im.size
                cur = iw / ih
                if cur > ratio:
                    nw = max(1, round(ih * ratio))
                    x = (iw - nw) // 2
                    im = im.crop((x, 0, x + nw, ih))
                else:
                    nh = max(1, round(iw / ratio))
                    y = (ih - nh) // 2
                    im = im.crop((0, y, iw, y + nh))
            return im

        def to_qpix(im):
            raw = im.tobytes("raw", "RGBA")
            qi = QImage(raw, im.width, im.height, im.width * 4, QImage.Format_RGBA8888)
            return QPixmap.fromImage(qi.copy())

        dlg = QDialog(self)
        dlg.setWindowTitle("Edit image")
        dlg.resize(680, 520)
        ly = QVBoxLayout(dlg)
        ly.setContentsMargins(20, 18, 20, 18)
        ly.setSpacing(12)

        preview = QLabel(dlg)
        preview.setAlignment(Qt.AlignCenter)
        preview.setMinimumHeight(280)
        ly.addWidget(preview, 1)

        # Rotate / Flip / Preset row
        ops = QHBoxLayout(); ops.setSpacing(8)
        rl = QPushButton("Rotate left")
        rr = QPushButton("Rotate right")
        fh = QPushButton("Flip H")
        fv = QPushButton("Flip V")
        preset_box = QComboBox()
        preset_box.setView(QListView())
        preset_box.addItems(list(presets.keys()))
        preset_box.setMaxVisibleItems(len(presets))
        preset_box.view().setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for b in (rl, rr, fh, fv, preset_box):
            ops.addWidget(b)
        ly.addLayout(ops)

        # Resize row
        dims = QHBoxLayout(); dims.setSpacing(10)
        dims.addWidget(QLabel("Width"))
        w_spin = QSpinBox(); w_spin.setRange(1, 30000)
        dims.addWidget(w_spin)
        dims.addWidget(QLabel("Height"))
        h_spin = QSpinBox(); h_spin.setRange(1, 30000)
        dims.addWidget(h_spin)
        lock = QCheckBox("Lock ratio"); lock.setChecked(True)
        dims.addWidget(lock)
        dims.addStretch(1)
        ly.addLayout(dims)

        # Action row
        acts = QHBoxLayout()
        acts.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        save_btn = QPushButton("Save copy"); save_btn.setDefault(True)
        acts.addWidget(cancel_btn); acts.addWidget(save_btn)
        ly.addLayout(acts)

        def refresh(update_dims=True):
            im = apply_ops(src)
            if update_dims:
                w_spin.blockSignals(True); h_spin.blockSignals(True)
                w_spin.setValue(im.width); h_spin.setValue(im.height)
                w_spin.blockSignals(False); h_spin.blockSignals(False)
            thumb = im.copy()
            thumb.thumbnail((620, 320))
            preview.setPixmap(to_qpix(thumb))

        def on_w(val):
            if lock.isChecked():
                im = apply_ops(src)
                h_spin.blockSignals(True)
                h_spin.setValue(max(1, round(im.height * val / max(1, im.width))))
                h_spin.blockSignals(False)

        def on_h(val):
            if lock.isChecked():
                im = apply_ops(src)
                w_spin.blockSignals(True)
                w_spin.setValue(max(1, round(im.width * val / max(1, im.height))))
                w_spin.blockSignals(False)

        rl.clicked.connect(lambda: (state.__setitem__("rot", (state["rot"] - 90) % 360), refresh()))
        rr.clicked.connect(lambda: (state.__setitem__("rot", (state["rot"] + 90) % 360), refresh()))
        fh.clicked.connect(lambda: (state.__setitem__("fh", not state["fh"]), refresh()))
        fv.clicked.connect(lambda: (state.__setitem__("fv", not state["fv"]), refresh()))
        preset_box.currentTextChanged.connect(lambda t: (state.__setitem__("preset", t), refresh()))
        w_spin.valueChanged.connect(on_w)
        h_spin.valueChanged.connect(on_h)
        cancel_btn.clicked.connect(dlg.reject)
        save_btn.clicked.connect(dlg.accept)
        refresh()

        if dlg.exec() != QDialog.Accepted:
            return
        out = apply_ops(src)
        tw, th = w_spin.value(), h_spin.value()
        if (tw, th) != out.size:
            out = out.resize((tw, th), Image.Resampling.LANCZOS)
        f, _ = QFileDialog.getSaveFileName(
            self, "Save edited copy", str(self.path.with_name(self.path.stem + "_edited.png")))
        if f:
            if Path(f).suffix.lower() in (".jpg", ".jpeg", ".bmp"):
                out = out.convert("RGB")
            out.save(f)
            self.toast("\ue73e", "Edited copy saved")

    def delete(self):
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

if __name__ == "__main__":
    app = QApplication(sys.argv)
    if sys.platform == "win32":
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("vuieee.Viewer")
    app.setWindowIcon(QIcon(str(Path(getattr(sys, "_MEIPASS", HERE)) / "viewer.ico")))
    w = Window(sys.argv[1] if len(sys.argv) > 1 else None)
    w.show()
    sys.exit(app.exec())
