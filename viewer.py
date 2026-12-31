"""Photo/video viewer: PySide6 (Qt Multimedia).
pip install PySide6 pillow pillow-heif rawpy send2trash winrt-runtime winrt-Windows.Foundation winrt-Windows.Storage winrt-Windows.System.UserProfile
Put ffmpeg.exe on PATH (only needed for trimming).
"""
import ctypes, json, os, sys
from pathlib import Path
from ctypes import wintypes


HERE = Path(__file__).resolve().parent
os.environ["PATH"] = f"{HERE}{os.pathsep}{os.environ['PATH']}"

from PySide6.QtCore import (
    QDateTime, QEasingCurve, QEvent, QMimeData, QPoint, QPointF, QProcess,
    QPropertyAnimation, QRect, QRectF, QSize, QTimer, QUrl, Qt, Signal,
)
from PySide6.QtGui import (
    QAction, QColor, QCursor, QDesktopServices, QFont, QFontMetricsF, QIcon,
    QImage, QImageIOHandler, QImageReader, QKeySequence, QMovie, QPainter,
    QPainterPath, QPen, QPixmap, QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QComboBox, QDialog, QFileDialog, QFrame,
    QGraphicsOpacityEffect, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView,
    QHBoxLayout, QInputDialog, QLabel, QMainWindow, QMenu, QMessageBox,
    QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget,
)

APP_VERSION = "1.0.0"
DEFAULT_SETTINGS = {
    "theme": "Dark",
    "confirm_delete": True,
    "mouse_wheel": "zoom",
    "zoom_pref": "actual",
}

def _settings_file():
    base = Path(os.environ.get("LOCALAPPDATA", os.environ.get("TEMP", "."))) / "Viewer"
    return base / "settings.json"

def load_settings():
    data = dict(DEFAULT_SETTINGS)
    try:
        p = _settings_file()
        if p.is_file():
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data.update({k: raw[k] for k in DEFAULT_SETTINGS if k in raw})
    except Exception:
        pass
    return data

def save_settings(data):
    try:
        p = _settings_file()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        pass

def is_dark_theme(theme):
    if theme == "Light":
        return False
    if theme == "System":
        hints = QApplication.styleHints()
        if hasattr(hints, "colorScheme"):
            return hints.colorScheme() != Qt.ColorScheme.Light
    return True

def pil():
    from PIL import Image, ImageOps
    from pillow_heif import register_heif_opener
    register_heif_opener()
    return Image, ImageOps

RAW = {".cr2", ".cr3", ".nef", ".arw", ".dng", ".orf", ".rw2", ".raf"}
CONVERT = RAW | {".avif", ".heic", ".heif", ".psd", ".svg", ".tif", ".tiff"}
VIDEO = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".wmv", ".m4v", ".ts"}
ANIMATED = {".gif", ".webp", ".apng"}
STATIC_MEDIA = (CONVERT | {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".ico", ".jfif"}) - VIDEO
MEDIA = VIDEO | STATIC_MEDIA
_TMP = None

def tmp_dir():
    global _TMP
    if _TMP is None:
        import tempfile
        _TMP = Path(tempfile.mkdtemp(prefix="viewer_"))
    return _TMP

def scan_media_dir(folder):
    """Fast directory scan using os.scandir instead of Path.iterdir()."""
    exts = STATIC_MEDIA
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
    reader = QImageReader(file); reader.setAutoTransform(True)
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
            if path.suffix.lower() in VIDEO | {".gif", ".webp"}:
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
        self.jobs = keep  # nothing else stays in memory

    def take(self, path):
        if not self.jobs:
            return None
        try:
            job = self.jobs.get(self.key(path))
            if job is None or job.cancel():  # not started yet: just load it now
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
    """Return a file that Qt can both read."""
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
    """Qt's built-in media player plus still images and GIFs."""
    def __init__(self, view):
        self.view, self.movie = view, None
        self.width = self.height = 0
        self.still = QGraphicsPixmapItem()
        self.still.setTransformationMode(Qt.SmoothTransformation)
        self.clip = None
        view.scene().addItem(self.still)
        self.qp, self.source, self.full_file = None, None, None
        self.real = QSize()

    def make_player(self):
        if self.qp:
            return
        global QMediaPlayer
        from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
        from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
        self.clip = QGraphicsVideoItem()
        self.view.scene().addItem(self.clip)
        self.clip.nativeSizeChanged.connect(self.sized)
        self.qp, self.audio = QMediaPlayer(self.view), QAudioOutput(self.view)
        self.qp.setAudioOutput(self.audio)
        self.qp.setVideoOutput(self.clip)
        self.qp.setLoops(QMediaPlayer.Infinite)

    def sized(self, size):
        if not size.isEmpty():
            self.clip.setSize(size); self.show(self.clip, size.width(), size.height())

    def show(self, item, w, h):
        self.width, self.height = int(w), int(h)
        self.item = item
        self.view.win.fit_window()
        self.view.reset()

    def play(self, file, ready=None):
        self.command("stop")
        video = Path(file).suffix.lower() in VIDEO
        if video:
            self.make_player()
        if self.clip:
            self.clip.setVisible(video)
        self.still.setVisible(not video)
        if video:
            self.qp.setSource(QUrl.fromLocalFile(file)); self.qp.play()
            return
        movie = QMovie(file) if (ready is None and Path(file).suffix.lower() in ANIMATED) else None
        if movie and movie.isValid() and movie.frameCount() != 1:
            self.movie = movie
            movie.jumpToFrame(0)
            movie.frameChanged.connect(lambda _: self.still.setPixmap(movie.currentPixmap()))
            movie.finished.connect(movie.start)
            pix = movie.currentPixmap()
            movie.start()
        else:
            img, self.real, reduced, _ = ready or read_image(file, screen_cap(self.view))
            self.full_file = file if reduced else None
            pix = QPixmap.fromImage(img)
            if pix.isNull():
                raise ValueError("This image could not be read.")
        self.source = pix
        self.still.setPixmap(pix)
        self.show(self.still, pix.width(), pix.height())

    def load_full(self):
        """Fetch every pixel once the user zooms in. Returns how much bigger it got."""
        reader = QImageReader(self.full_file); reader.setAutoTransform(True)
        reader.setAllocationLimit(1024)
        self.full_file = None
        pix = QPixmap.fromImage(reader.read())
        if pix.isNull():
            return 1
        ratio = pix.width() / self.width
        self.source, self.width, self.height = pix, pix.width(), pix.height()
        self.still.setScale(1); self.still.setPixmap(pix)
        return ratio

    def command(self, name, *args):
        if name == "stop":
            if self.movie:
                self.movie.stop(); self.movie = None
            self.source = self.full_file = None
            self.still.setScale(1)
            if self.qp:
                self.qp.stop(); self.qp.setSource(QUrl())
        elif name == "seek" and self.qp:
            self.qp.setPosition(int(self.qp.duration() * args[0] / 100))
        elif name == "screenshot-to-file":
            img = (self.movie.currentImage() if self.movie
                   else self.clip.videoSink().videoFrame().toImage())
            img.save(args[0])

    @property
    def pause(self):
        if self.movie:
            return self.movie.state() == QMovie.Paused
        return not self.qp or self.qp.playbackState() != QMediaPlayer.PlayingState

    @pause.setter
    def pause(self, value):
        if self.movie:
            self.movie.setPaused(value)
        elif self.qp:
            self.qp.pause() if value else self.qp.play()

    @property
    def time_pos(self):
        return self.qp.position() / 1000 if self.qp and self.qp.source().isValid() else None

    @property
    def duration(self):
        return self.qp.duration() / 1000 if self.qp and self.qp.source().isValid() else None

class Video(QGraphicsView):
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
        paint_mica(self.viewport(), p, dark=self.win.is_dark())
        p.restore()

    def scale_now(self):
        x = self.viewport().width() / max(1, self.m.width)
        y = self.viewport().height() / max(1, self.m.height)
        fit = min(x, y)
        if max(x, y) - fit < fit * .01:
            fit = max(x, y)  # no hairline gap from rounding
        if (self.win.settings.get("zoom_pref", "actual") == "actual"
                and not self.win.video_mode
                and (self.win.isMaximized() or self.win.isFullScreen())):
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
        dy = e.angleDelta().y()
        if not dy:
            return
        if self.win.settings.get("mouse_wheel", "zoom") == "navigate" and not (e.modifiers() & Qt.ControlModifier):
            self.win.step(-1 if dy > 0 else 1)
            return
        if dy > 0 and self.m.full_file:
            self.c *= self.m.load_full()
            self.apply()
        pos = e.position()
        offset = pos - QPointF(self.viewport().width() / 2, self.viewport().height() / 2)
        self.anchor = (self.mapToScene(pos.toPoint()), offset)
        low = 0.0 if self.win.video_mode else -2.0
        new = max(low, min(5.0, self.tz + dy / 480))
        # always stop at the original view when passing it
        if self.tz * new < 0 or abs(new) < .1:
            new = 0.0
        self.tz = new
        if not self.timer.isActive():
            self.timer.start()
        self.win.toast("", "Original view" if new == 0 else f"{2 ** new:.0%} of original", plain=True)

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

# Segoe Fluent Icons ships with Windows 11
PREV, NEXT, PLAY, PAUSE, FULL, CUT = "\ue892", "\ue893", "\ue768", "\ue769", "\ue740", "\ue8c6"
MIN, MAX, RESTORE, CLOSE = "\ue921", "\ue922", "\ue923", "\ue8bb"

def button(glyph, fn, icon=True):
    b = QPushButton(glyph, clicked=fn, focusPolicy=Qt.NoFocus)
    if icon:
        b.setObjectName("icon")
    return b

def draw_outlined_text(p, text, font, color, rect, x=None):
    """White text with a raised/depressed dark edge so it reads on any picture."""
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    m = QFontMetricsF(font)
    if x is not None:
        text = m.elidedText(text, Qt.ElideRight, max(0.0, rect.width() - x - 3.0))
        tx = rect.left() + x
    else:
        tx = rect.left() + (rect.width() - m.horizontalAdvance(text)) / 2
    ty = rect.top() + (rect.height() + m.ascent() - m.descent()) / 2
    path = QPainterPath()
    path.addText(tx, ty, font, text)
    p.strokePath(path, QPen(QColor(0, 0, 0, 110), 3.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.strokePath(path, QPen(QColor(0, 0, 0, 220), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.fillPath(path, color)

def outlined(widget, text, font, color, x=None):
    p = QPainter(widget)
    draw_outlined_text(p, text, font, color, QRectF(widget.rect()), x=x)

class Title(QLabel):
    def paintEvent(self, e):
        font = QFont("Segoe UI Variable Text"); font.setPixelSize(13)
        outlined(self, self.text(), font, QColor("white"), x=3)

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

class TrimSlider(QSlider):
    """Seek bar that shows the kept range and lets you drag its two ends."""
    def __init__(self, win):
        super().__init__(Qt.Horizontal, focusPolicy=Qt.NoFocus)
        self.win, self.dragging = win, None
        self.setRange(0, 1000)
        self.setFixedHeight(28)

    def x_of(self, t):
        return 6 + t / self.win.video.m.duration * (self.width() - 12)

    def ends(self):
        w = self.win
        return (w.a or 0, w.b if w.b is not None else w.video.m.duration or 0)

    def paintEvent(self, e):
        super().paintEvent(e)
        if not self.win.video.m.duration:
            return
        a, b = map(self.x_of, self.ends())
        p = QPainter(self)
        p.fillRect(QRectF(a, 6, b - a, 16), QColor(255, 196, 0, 70))
        for x in (a, b):
            p.fillRect(QRectF(x - 3, 2, 6, 24), QColor("#ffc400"))

    def mousePressEvent(self, e):
        if self.win.video.m.duration:
            x = e.position().x()
            near = min((abs(x - self.x_of(t)), k) for k, t in zip("ab", self.ends()))
            self.dragging = near[1] if near[0] <= 8 else "seek"
            self.mouseMoveEvent(e)

    def mouseMoveEvent(self, e):
        d = self.win.video.m.duration
        if not (self.dragging and d):
            return
        t = max(0, min(d, (e.position().x() - 6) / (self.width() - 12) * d))
        a, b = self.ends()
        if self.dragging == "a":
            self.win.a = t = min(t, b - .1)
        elif self.dragging == "b":
            self.win.b = t = max(t, a + .1)
        self.win.video.m.command("seek", t / d * 100)
        self.win.wake(); self.update()

    def mouseReleaseEvent(self, e):
        self.dragging = None

def glyph_icon(glyph, color="#ffffff"):
    pix = QPixmap(64, 64); pix.setDevicePixelRatio(4); pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    f = QFont("Segoe Fluent Icons"); f.setPixelSize(16); f.setHintingPreference(QFont.PreferNoHinting)
    p.setFont(f); p.setPen(QColor(color))
    p.drawText(QRectF(0, 0, 16, 16), Qt.AlignCenter, glyph); p.end()
    return QIcon(pix)

ICONS = {"Open…": 0xE8E5, "Save as": 0xE792, "Print": 0xE749, "Copy": 0xE8C8, "Copy as path": 0xE71B,
         "Share": 0xE72D, "Lock screen": 0xE72E, "Background": 0xE91B, "File info": 0xE946,
         "Resize image": 0xE740, "Add or remove favorite": 0xEB51, "Show filmstrip": 0xE8A9,
         "Open with": 0xE7AC, "Open in File Explorer": 0xEC50, "Delete": 0xE74D, "Settings": 0xE713}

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
    # Keep enough resolution (~1/12 screen) so upscaling looks silky smooth, not blocky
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
    # Soft multi-pass blur via halve/grow steps for smooth Mica gradients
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

def paint_mica(widget, p, lift=0, dark=True):
    """Paint the part of the blurred wallpaper that lies behind this widget."""
    screen = widget.screen().geometry()
    back = wallpaper_blur(screen.size(), widget)
    p.fillRect(widget.rect(), QColor(32, 32, 32) if dark else QColor(243, 243, 243))
    if not back.isNull():
        at = widget.mapToGlobal(QPoint(0, 0)) - screen.topLeft()
        kx, ky = back.width() / screen.width(), back.height() / screen.height()
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(QRectF(widget.rect()), back, QRectF(at.x() * kx, at.y() * ky,
                     widget.width() * kx, widget.height() * ky))
        if dark:
            p.fillRect(widget.rect(), QColor(10 + lift, 12 + lift, 20 + lift, 165))
        else:
            p.fillRect(widget.rect(), QColor(243, 243, 245, 190))

_grain = []

def grain():
    if not _grain:
        img = QImage(os.urandom(64 * 64), 64, 64, 64, QImage.Format_Grayscale8).copy()
        out = QImage(64, 64, QImage.Format_ARGB32); out.fill(Qt.transparent)
        p = QPainter(out); p.setOpacity(.025); p.drawImage(0, 0, img); p.end()
        _grain.append(QPixmap.fromImage(out))
    return _grain[0]

def blurred(pix):
    """Smooth frosted-glass blur without blocky nearest-neighbor/over-downscale artifacts."""
    if pix.isNull():
        return pix
    w, h = pix.width(), pix.height()
    img = pix.toImage()
    for factor in (2, 4, 3):
        sw, sh = max(1, w // factor), max(1, h // factor)
        img = img.scaled(sw, sh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        img = img.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return QPixmap.fromImage(img)

def apply_dwm_acrylic(hwnd, dark=True):
    """Enable native Windows 11 GPU Acrylic blur on a popup/menu window."""
    if sys.platform != "win32":
        return False
    try:
        hwnd = wintypes.HWND(int(hwnd))
        dwm = ctypes.windll.dwmapi
        for attr, value in ((20, 1 if dark else 0), (33, 2)):
            v = ctypes.c_int(value)
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
        class ACCENT_POLICY(ctypes.Structure):
            _fields_ = [
                ("AccentState", ctypes.c_int),
                ("AccentFlags", ctypes.c_int),
                ("GradientColor", ctypes.c_uint),  # ABGR
                ("AnimationId", ctypes.c_int),
            ]
        class WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
            _fields_ = [
                ("Attribute", ctypes.c_int),
                ("Data", ctypes.POINTER(ACCENT_POLICY)),
                ("SizeOfData", ctypes.c_size_t),
            ]
        tint = 0x8F242020 if dark else 0xCCF5F5F5
        accent = ACCENT_POLICY(4, 2, tint, 0)
        data = WINDOWCOMPOSITIONATTRIBDATA(19, ctypes.pointer(accent), ctypes.sizeof(accent))
        ok = bool(ctypes.windll.user32.SetWindowCompositionAttribute(hwnd, ctypes.byref(data)))
        return ok
    except Exception:
        return False

def paint_acrylic(widget, p, back):
    if back.isNull():
        paint_mica(widget, p, 14)
    else:
        p.drawPixmap(widget.rect(), back)
        p.fillRect(widget.rect(), QColor(30, 30, 34, 140))
    p.drawTiledPixmap(widget.rect(), grain())

class AcrylicMenu(QMenu):
    def __init__(self, *args):
        super().__init__(*args)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._native_acrylic = False
        self._dark = True

    def set_dark(self, dark):
        self._dark = dark
        if dark:
            self.setStyleSheet("""
                QMenu{background:transparent;color:white;padding:4px;border:0}
                QMenu::separator{height:1px;background:rgba(255,255,255,24);margin:4px 8px}
                QMenu::item{padding:8px 24px 8px 10px;margin:1px 2px;border-radius:4px;background:transparent}
                QMenu::icon{padding-left:10px} QMenu::item:selected{background:rgba(255,255,255,22)}
                QMenu::item:disabled{color:rgba(255,255,255,110)}""")
        else:
            self.setStyleSheet("""
                QMenu{background:transparent;color:#1a1a1a;padding:4px;border:0}
                QMenu::separator{height:1px;background:rgba(0,0,0,22);margin:4px 8px}
                QMenu::item{padding:8px 24px 8px 10px;margin:1px 2px;border-radius:4px;background:transparent}
                QMenu::icon{padding-left:10px} QMenu::item:selected{background:rgba(0,0,0,14)}
                QMenu::item:disabled{color:rgba(0,0,0,90)}""")

    def showEvent(self, e):
        self._native_acrylic = apply_dwm_acrylic(self.winId(), self._dark)
        super().showEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        border = QColor(255, 255, 255, 36) if self._dark else QColor(0, 0, 0, 28)
        if self._native_acrylic:
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.fillRect(self.rect(), QColor(0, 0, 0, 0))
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            path = QPainterPath(); path.addRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 8, 8)
            p.setPen(border); p.drawPath(path); p.end()
        else:
            path = QPainterPath(); path.addRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 8, 8)
            p.setClipPath(path)
            p.fillRect(self.rect(), QColor(34, 34, 38, 225) if self._dark else QColor(246, 246, 248, 235))
            p.setPen(border); p.drawPath(path); p.end()
        super().paintEvent(e)

class Pill(QLabel):
    """Toast notification: acrylic pill for actions, outlined floating text for zoom."""
    def __init__(self, view):
        super().__init__(view, objectName="toast")
        self.view = view
        self._plain = False
        self._plain_text = ""
        self._plain_font = QFont("Segoe UI Variable Text")
        self._plain_font.setPixelSize(14)
        self._plain_font.setWeight(QFont.Medium)

    def set_plain(self, text):
        self._plain = True
        self._plain_text = text
        self.setText("")
        m = QFontMetricsF(self._plain_font)
        self.setFixedSize(max(1, int(m.horizontalAdvance(text)) + 16), max(1, int(m.height()) + 12))

    def set_boxed(self, html):
        self._plain = False
        self.setMinimumSize(0, 0)
        self.setMaximumSize(16777215, 16777215)
        self.setText(html)
        self.adjustSize()

    def snapshot(self):
        if self._plain:
            self.update()
            return
        area = self.geometry().translated(-self.view.viewport().pos())
        self.back = blurred(self.view.viewport().grab(area))
        self.update()

    def paintEvent(self, e):
        if self._plain:
            p = QPainter(self)
            draw_outlined_text(p, self._plain_text, self._plain_font, QColor("white"), QRectF(self.rect()))
            p.end()
            return
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        path = QPainterPath(); path.addRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 8, 8)
        p.setClipPath(path)
        paint_acrylic(self, p, getattr(self, "back", QPixmap()))
        p.setPen(QColor(255, 255, 255, 42)); p.drawPath(path); p.end()
        super().paintEvent(e)

class ToggleSwitch(QAbstractButton):
    def __init__(self, checked=True, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(40, 20)
        self.setCursor(Qt.PointingHandCursor)
        self._dark = True

    def set_dark(self, dark):
        self._dark = dark
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.isChecked():
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#4cc2ff"))
            p.drawRoundedRect(r, 9, 9)
            p.setBrush(QColor("#000000"))
            p.drawEllipse(QPointF(self.width() - 10, self.height() / 2), 6, 6)
        else:
            p.setPen(QPen(QColor(255, 255, 255, 160) if self._dark else QColor(0, 0, 0, 140), 1.3))
            p.setBrush(QColor(255, 255, 255, 12) if self._dark else QColor(0, 0, 0, 10))
            p.drawRoundedRect(r, 9, 9)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 210) if self._dark else QColor(0, 0, 0, 165))
            p.drawEllipse(QPointF(10, self.height() / 2), 6, 6)

class SettingsDialog(QDialog):
    def __init__(self, win):
        super().__init__(win, Qt.Dialog | Qt.CustomizeWindowHint | Qt.WindowTitleHint)
        self.win = win
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        self.resize(760, 560)
        self.setMinimumSize(520, 420)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Title bar with Back arrow + Close button (matching Windows 11 Photos Settings)
        self.top = TitleBar(self)
        self.top.setFixedHeight(36)
        head = QHBoxLayout(self.top)
        head.setContentsMargins(4, 0, 0, 0)
        head.setSpacing(4)
        self.back_btn = QPushButton("\ue72b", clicked=self.accept, focusPolicy=Qt.NoFocus)
        self.back_btn.setObjectName("nav")
        self.back_btn.setFixedSize(40, 36)
        self.win_title = QLabel("Settings")
        self.win_title.setObjectName("winTitle")
        self.close_btn = QPushButton(CLOSE, clicked=self.accept, focusPolicy=Qt.NoFocus)
        self.close_btn.setObjectName("close")
        self.close_btn.setFixedSize(46, 36)
        head.addWidget(self.back_btn)
        head.addWidget(self.win_title, 1)
        head.addWidget(self.close_btn)
        root.addWidget(self.top)

        # Page header
        hdr = QWidget()
        hdr_row = QHBoxLayout(hdr)
        hdr_row.setContentsMargins(28, 12, 28, 14)
        hdr_row.setSpacing(10)
        self.hdr_icon = QLabel("\ue713")
        self.hdr_icon.setObjectName("hdrIcon")
        self.hdr_label = QLabel("Settings")
        self.hdr_label.setObjectName("hdrTitle")
        hdr_row.addWidget(self.hdr_icon)
        hdr_row.addWidget(self.hdr_label, 1)
        root.addWidget(hdr)

        # Scrollable settings cards
        scroll = QScrollArea(frameShape=QFrame.NoFrame, widgetResizable=True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("scrollBody")
        col = QVBoxLayout(body)
        col.setContentsMargins(28, 0, 28, 28)
        col.setSpacing(6)

        col.addWidget(self._section("Personalization"))

        self.theme_box = QComboBox()
        self.theme_box.addItems(["Dark", "Light", "System"])
        self.theme_box.setCurrentText(win.settings.get("theme", "Dark"))
        self.theme_box.currentTextChanged.connect(lambda v: self._update("theme", v))
        col.addWidget(self._card("\ue790", "Customize theme",
            "Choose a color theme to give Viewer more personality", self.theme_box))

        del_wrap = QWidget()
        del_row = QHBoxLayout(del_wrap)
        del_row.setContentsMargins(0, 0, 0, 0)
        del_row.setSpacing(10)
        confirm = bool(win.settings.get("confirm_delete", True))
        self.del_label = QLabel("On" if confirm else "Off")
        self.del_label.setObjectName("toggleState")
        self.del_switch = ToggleSwitch(confirm)
        self.del_switch.toggled.connect(self._on_delete_toggled)
        del_row.addWidget(self.del_label)
        del_row.addWidget(self.del_switch)
        col.addWidget(self._card("\ue74d", "Ask for permission to delete photos",
            "Show a confirmation dialog when deleting items", del_wrap))

        self.wheel_box = QComboBox()
        self.wheel_box.addItem("Zoom in or out", "zoom")
        self.wheel_box.addItem("View next or previous item", "navigate")
        idx = self.wheel_box.findData(win.settings.get("mouse_wheel", "zoom"))
        self.wheel_box.setCurrentIndex(max(0, idx))
        self.wheel_box.currentIndexChanged.connect(
            lambda i: self._update("mouse_wheel", self.wheel_box.itemData(i)))
        col.addWidget(self._card("\ue962", "Mouse Wheel",
            "Choose mouse wheel behavior when viewing a single file (Note: Ctrl + mouse wheel always zooms in or out)",
            self.wheel_box))

        self.zoom_box = QComboBox()
        self.zoom_box.addItem("View at actual size", "actual")
        self.zoom_box.addItem("Fit to window", "fit")
        idx = self.zoom_box.findData(win.settings.get("zoom_pref", "actual"))
        self.zoom_box.setCurrentIndex(max(0, idx))
        self.zoom_box.currentIndexChanged.connect(
            lambda i: self._update("zoom_pref", self.zoom_box.itemData(i)))
        col.addWidget(self._card("\ue8b9", "Zoom preference",
            "Choose how to open and view photos and videos that are smaller than your window",
            self.zoom_box))

        sec_about = self._section("About")
        sec_about.setContentsMargins(0, 14, 0, 4)
        col.addWidget(sec_about)

        about_card = QFrame(objectName="card")
        ac_col = QVBoxLayout(about_card)
        ac_col.setContentsMargins(16, 14, 16, 14)
        ac_col.setSpacing(10)

        top_row = QHBoxLayout()
        top_row.setSpacing(14)
        icon_lbl = QLabel()
        ico_path = Path(getattr(sys, "_MEIPASS", HERE)) / "viewer.ico"
        if ico_path.is_file():
            icon_lbl.setPixmap(QIcon(str(ico_path)).pixmap(28, 28))
        name_col = QVBoxLayout()
        name_col.setSpacing(1)
        name_col.addWidget(QLabel("Viewer", objectName="cardTitle"))
        name_col.addWidget(QLabel("© vuieee", objectName="cardSub"))
        ver_lbl = QLabel(APP_VERSION, objectName="cardSub")
        top_row.addWidget(icon_lbl)
        top_row.addLayout(name_col, 1)
        top_row.addWidget(ver_lbl)
        ac_col.addLayout(top_row)

        links_row = QHBoxLayout()
        links_row.setSpacing(18)
        for label, url in (
            ("GitHub repository", "https://github.com/vuieee/image-viewer"),
            ("Report an issue", "https://github.com/vuieee/image-viewer/issues"),
        ):
            btn = QPushButton(label, objectName="link", cursor=Qt.PointingHandCursor, focusPolicy=Qt.NoFocus)
            btn.clicked.connect(lambda _=False, u=url: QDesktopServices.openUrl(QUrl(u)))
            links_row.addWidget(btn)
        links_row.addStretch(1)
        ac_col.addLayout(links_row)
        col.addWidget(about_card)
        col.addStretch(1)

        scroll.setWidget(body)
        root.addWidget(scroll, 1)
        self.apply_theme()

    def _section(self, text):
        lbl = QLabel(text, objectName="secTitle")
        lbl.setContentsMargins(0, 6, 0, 4)
        return lbl

    def _card(self, glyph, title, subtitle, control):
        card = QFrame(objectName="card")
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 13, 16, 13)
        row.setSpacing(14)
        ico = QLabel(glyph, objectName="cardIcon")
        ico.setFixedWidth(24)
        ico.setAlignment(Qt.AlignCenter)
        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        t_lbl = QLabel(title, objectName="cardTitle")
        s_lbl = QLabel(subtitle, objectName="cardSub")
        s_lbl.setWordWrap(True)
        text_col.addWidget(t_lbl)
        text_col.addWidget(s_lbl)
        row.addWidget(ico)
        row.addLayout(text_col, 1)
        row.addWidget(control)
        return card

    def _on_delete_toggled(self, checked):
        self.del_label.setText("On" if checked else "Off")
        self._update("confirm_delete", checked)

    def _update(self, key, value):
        self.win.settings[key] = value
        save_settings(self.win.settings)
        self.win.apply_settings(key)
        if key == "theme":
            self.apply_theme()

    def apply_theme(self):
        dark = self.win.is_dark()
        self.del_switch.set_dark(dark)
        if dark:
            fg, sub, card, border = "#ffffff", "#b8b8b8", "rgba(255,255,255,14)", "rgba(255,255,255,18)"
            ctrl_bg, ctrl_hover, popup_bg = "#2d2d30", "#38383c", "#2c2c2e"
            nav_hover = "rgba(255,255,255,20)"
            link_fg = "#4cc2ff"
        else:
            fg, sub, card, border = "#1a1a1a", "#5c5c5c", "rgba(255,255,255,190)", "rgba(0,0,0,22)"
            ctrl_bg, ctrl_hover, popup_bg = "#ffffff", "#f0f0f0", "#ffffff"
            nav_hover = "rgba(0,0,0,15)"
            link_fg = "#0067c0"
        self.setStyleSheet(f"""
            QDialog, QScrollArea, #scrollBody {{ background: transparent; border: 0; }}
            * {{ font-family: "Segoe UI Variable Text", "Segoe UI"; }}
            QPushButton#nav {{ font-family: "Segoe Fluent Icons", "Segoe MDL2 Assets"; font-size: 13px; color: {fg}; background: transparent; border: 0; border-radius: 4px; }}
            QPushButton#nav:hover {{ background: {nav_hover}; }}
            QPushButton#close {{ font-family: "Segoe Fluent Icons", "Segoe MDL2 Assets"; font-size: 10px; color: {fg}; background: transparent; border: 0; }}
            QPushButton#close:hover {{ background: #c42b1c; color: white; }}
            QLabel#winTitle {{ color: {fg}; font-size: 12px; }}
            QLabel#hdrIcon {{ font-family: "Segoe Fluent Icons", "Segoe MDL2 Assets"; font-size: 20px; color: {fg}; }}
            QLabel#hdrTitle {{ color: {fg}; font-size: 22px; font-weight: 600; }}
            QLabel#secTitle {{ color: {fg}; font-size: 14px; font-weight: 600; }}
            QFrame#card {{ background: {card}; border: 1px solid {border}; border-radius: 6px; }}
            QLabel#cardIcon {{ font-family: "Segoe Fluent Icons", "Segoe MDL2 Assets"; font-size: 16px; color: {fg}; }}
            QLabel#cardTitle {{ color: {fg}; font-size: 14px; }}
            QLabel#cardSub {{ color: {sub}; font-size: 12px; }}
            QLabel#toggleState {{ color: {fg}; font-size: 13px; }}
            QPushButton#link {{ color: {link_fg}; font-size: 13px; background: transparent; border: 0; padding: 2px 0; text-align: left; }}
            QPushButton#link:hover {{ text-decoration: underline; }}
            QComboBox {{ background: {ctrl_bg}; color: {fg}; border: 1px solid {border}; border-radius: 5px; padding: 5px 12px; font-size: 13px; min-width: 150px; }}
            QComboBox:hover {{ background: {ctrl_hover}; }}
            QComboBox::drop-down {{ border: 0; width: 22px; }}
            QComboBox QAbstractItemView {{ background: {popup_bg}; color: {fg}; border: 1px solid {border}; selection-background-color: {nav_hover}; outline: 0; padding: 4px; }}
            QScrollBar:vertical {{ width: 6px; background: transparent; margin: 4px 2px; }}
            QScrollBar::handle:vertical {{ background: {border}; border-radius: 3px; min-height: 24px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        """)
        if sys.platform == "win32" and self.isVisible():
            v = ctypes.c_int(1 if dark else 0)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(int(self.winId())), 20, ctypes.byref(v), ctypes.sizeof(v))
        self.update()

    def request_wallpaper(self, size):
        self.win.request_wallpaper(size)

    def showEvent(self, e):
        super().showEvent(e)
        if sys.platform == "win32":
            dwm, hwnd = ctypes.windll.dwmapi, wintypes.HWND(int(self.winId()))
            for attr, value in ((20, 1 if self.win.is_dark() else 0), (33, 2), (34, -2), (38, 2)):
                v = ctypes.c_int(value)
                dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
            margins = (ctypes.c_int * 4)(-1, -1, -1, -1)
            dwm.DwmExtendFrameIntoClientArea(hwnd, margins)
            ctypes.windll.user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x27)

    def nativeEvent(self, kind, message):
        if sys.platform == "win32":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x83 and msg.wParam:
                return True, 0
        return False, 0

    def paintEvent(self, e):
        p = QPainter(self)
        paint_mica(self, p, dark=self.win.is_dark())

class Window(QMainWindow):
    _wall_ready = Signal(object, object)
    _dir_ready = Signal(int, object, object)
    _img_ready = Signal(int, object, object)

    def __init__(self, path):
        # a normal window (not Qt frameless) keeps Windows' rounded corners and acrylic
        super().__init__(flags=Qt.Window | Qt.CustomizeWindowHint | Qt.WindowTitleHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.settings = load_settings()
        self.video_mode = False
        self.ahead = Prefetch()
        self.files, self.i, self.a, self.b = [], 0, None, None
        self._scan_gen = 0
        self._load_gen = 0
        self.menu = None
        self._file_actions = []
        self._deferred_ready = False
        self.pill = None
        self.bar = None
        self.anims = []
        self.idle = None
        self.tick = None
        self.watch = None
        self._wall_ready.connect(self._on_wallpaper_ready)
        self._dir_ready.connect(self._on_dir_ready)
        self._img_ready.connect(self._on_img_ready)
        self.video = Video(self)
        self.setCentralWidget(self.video)
        area = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1280, int(area.width() * .75)), min(800, int(area.height() * .8)))
        self.move(area.center() - self.rect().center())
        self.apply_theme()
        self.top = TitleBar(self.video, objectName="top")
        head = QHBoxLayout(self.top); head.setContentsMargins(9, 0, 0, 0); head.setSpacing(0)
        self.title = Title("Photos")
        self.title.setFixedHeight(32)
        self.title.setAttribute(Qt.WA_TransparentForMouseEvents)
        head.addWidget(self.title, 1, Qt.AlignTop)
        self.max_button = CaptionButton(MAX, self.maximize, "#4cc2ff")
        close = CaptionButton(CLOSE, self.close, "#ff4d57")
        for w, name in ((CaptionButton(MIN, self.showMinimized, "#4cc2ff"), "win"), (self.max_button, "win"), (close, "close")):
            w.setObjectName(name); w.setFixedSize(46, 32)
            head.addWidget(w, 0, Qt.AlignTop)
        self.shown, self.last_cursor = False, QCursor.pos()
        self.inside = False
        self.video.viewport().setMouseTracking(True)
        self.edge_cursor = False
        self.open_button = QPushButton("Open image", self.video, clicked=self.pick, objectName="open")
        self.settings_button = QPushButton("Open settings", self.video, clicked=self.open_settings, objectName="open")
        self.open_button.setVisible(not path)
        self.settings_button.setVisible(not path)
        if path:
            self.open(Path(path).resolve(), launched=True)
        QTimer.singleShot(0, self._init_deferred)

    def is_dark(self):
        return is_dark_theme(self.settings.get("theme", "Dark"))

    def apply_theme(self):
        dark = self.is_dark()
        hints = QApplication.instance().styleHints()
        if hasattr(hints, "setColorScheme"):
            hints.setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
        if dark:
            open_bg, open_fg, open_bd, open_hv = "#2c2c2c", "white", "#454545", "#383838"
            dlg_bg, dlg_fg = "#202020", "white"
        else:
            open_bg, open_fg, open_bd, open_hv = "#ffffff", "#1a1a1a", "#d0d0d0", "#f3f3f3"
            dlg_bg, dlg_fg = "#f3f3f3", "#1a1a1a"
        self.setStyleSheet(f"""
          QMainWindow,QGraphicsView{{background:transparent;border:0}}
          *{{font-family:"Segoe UI Variable Text","Segoe UI"}}
          #toast{{background:transparent;color:white;border:0;padding:9px 17px;font-size:13px}}
          #open{{background:{open_bg};color:{open_fg};border:1px solid {open_bd};border-radius:8px;padding:8px 16px;font-size:13px}}
          #open:hover{{background:{open_hv};color:{open_fg}}}
          QDialog{{background:{dlg_bg}}} QDialog QLabel{{color:{dlg_fg};font-size:13px}}
          QDialog QPushButton,QDialog QSpinBox{{background:{open_bg};color:{dlg_fg};border:1px solid {open_bd};border-radius:4px;padding:6px 18px;font-size:13px}}
          QDialog QPushButton:hover{{background:{open_hv}}} QDialog QPushButton:default{{border-color:#4cc2ff}}
          QPushButton#win,QPushButton#close{{font-family:"Segoe Fluent Icons","Segoe MDL2 Assets";font-size:10px;color:white;border:0;padding:0;background:transparent}}
          QPushButton#win:hover{{color:#4cc2ff;background:transparent}}
          QPushButton#close:hover{{color:#ff4d57;background:transparent}}
          #top QLabel{{font-size:12px}}
          #bar{{background:rgba(0,0,0,170)}} #bar QLabel,#top QLabel{{color:white}}
          #top{{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 rgba(0,0,0,170),stop:1 rgba(0,0,0,0))}}
          QPushButton#icon{{font-family:"Segoe Fluent Icons","Segoe MDL2 Assets";font-size:14px;padding:8px 14px}}
          QPushButton{{color:white;background:none;border:0;padding:6px 10px;font-size:15px}}
          QPushButton:hover{{color:#4cc2ff}}
          QSlider::groove:horizontal{{height:3px;background:#666}}
          QSlider::sub-page:horizontal{{background:#4cc2ff}}
          QSlider::handle:horizontal{{width:12px;margin:-5px 0;border-radius:6px;background:white}}""")
        if self.menu is not None:
            self.menu.set_dark(dark)
            self._refresh_menu_icons()
        if sys.platform == "win32" and self.isVisible():
            v = ctypes.c_int(1 if dark else 0)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(int(self.winId())), 20, ctypes.byref(v), ctypes.sizeof(v))
        self.video.viewport().update()

    def apply_settings(self, key=None):
        if key in (None, "theme"):
            self.apply_theme()
        if key in (None, "zoom_pref"):
            self.fit_window()
            self.video.apply()

    def open_settings(self):
        dlg = SettingsDialog(self)
        dlg.move(self.geometry().center() - dlg.rect().center())
        dlg.exec()

    def _init_deferred(self):
        """Create non-critical UI chrome, timers, and shortcuts after first frame."""
        if self._deferred_ready:
            return
        self._deferred_ready = True
        self.bar = QFrame(self.video, objectName="bar")
        col = QVBoxLayout(self.bar)
        self.seek = TrimSlider(self)
        col.addWidget(self.seek)
        row = QHBoxLayout(); col.addLayout(row)
        self.prev = button(PREV, lambda: self.step(-1))
        self.play = button(PLAY, self.toggle)
        self.next = button(NEXT, lambda: self.step(1))
        for w in (self.prev, self.play, self.next):
            row.addWidget(w)
        self.info = QLabel(); row.addWidget(self.info, 1)
        self.trim_buttons = [button("Set start", self.mark_a, False),
                             button("Set end", self.mark_b, False), button(CUT, self.trim)]
        for w in (*self.trim_buttons, button(FULL, self.fullscreen)):
            row.addWidget(w)
        for w in (self.top, self.bar):
            anim = QPropertyAnimation(w, b"pos", self)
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
                        ("Space", self.toggle), ("F", self.fullscreen), ("F11", self.fullscreen), ("Esc", self.showNormal),
                        ("[", self.mark_a), ("]", self.mark_b),
                        ("Ctrl+O", lambda: self.run(self.pick, "Open…")),
                        ("Ctrl+S", lambda: self.run(self.save_as, "Save as")),
                        ("Ctrl+P", lambda: self.run(self.print_, "Print")),
                        ("Ctrl+C", lambda: self.run(self.copy, "Copy")),
                        ("Ctrl+Shift+C", lambda: self.run(lambda: QApplication.clipboard().setText(f'"{self.path}"'), "Copy as path")),
                        ("Ctrl+L", lambda: self.run(self.lock_screen, "Lock screen")),
                        ("Ctrl+B", lambda: self.run(self.wallpaper, "Background")),
                        ("Ctrl+,", lambda: self.run(self.open_settings, "Settings")),
                        ("Alt+Return", lambda: self.run(self.file_info, "File info")),
                        ("Delete", lambda: self.run(self.delete, "Delete"))):
            QShortcut(QKeySequence(key), self, activated=fn)
        self.idle = QTimer(self, singleShot=True, interval=2000, timeout=self.hide_bars)
        self.tick = QTimer(self, interval=200, timeout=self.refresh); self.tick.start()
        self.place()

    def request_wallpaper(self, size):
        _load_wallpaper_async(size, lambda key, img: self._wall_ready.emit(key, img))

    def _on_wallpaper_ready(self, key, img):
        if not img.isNull():
            _wall.clear()
            _wall[key] = QPixmap.fromImage(img)
            self.video.viewport().update()

    # ---- window frame ----
    def maximize(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def showEvent(self, e):
        super().showEvent(e)
        if sys.platform == "win32":
            self.acrylic()
        QTimer.singleShot(0, self.fit_window)

    def fit_window(self):
        """Shrink or grow the window to the photo so there is no frame around it."""
        m = self.video.m
        if self.video_mode or not m.width or self.isMaximized() or self.isFullScreen():
            return
        screen = self.screen()
        area, g = screen.availableGeometry(), screen.geometry()
        most = min(area.width() * .85 / m.width, area.height() * .85 / m.height)
        least = max(320 / m.width, 200 / m.height)  # room for the window buttons
        if self.settings.get("zoom_pref", "actual") == "fit":
            k = max(most, least) if most < least else most
        else:
            k = min(most, max(1.0, least))
        w, h = round(m.width * k), round(m.height * k)
        x = area.x() + (area.width() - w) // 2
        y = area.y() + (area.height() - h) // 2
        if sys.platform == "win32" and self.isVisible():
            # size the whole window in physical pixels, as we removed its frame
            r = screen.devicePixelRatio()
            ctypes.windll.user32.SetWindowPos(wintypes.HWND(int(self.winId())), None,
                g.x() + round((x - g.x()) * r), g.y() + round((y - g.y()) * r),
                round(w * r), round(h * r), 0x14)
        else:
            self.setGeometry(x, y, w, h)

    def acrylic(self):
        dwm, hwnd = ctypes.windll.dwmapi, wintypes.HWND(int(self.winId()))
        # dark mode, rounded corners, no border line, Mica backdrop
        for attr, value in ((20, 1 if self.is_dark() else 0), (33, 2), (34, -2), (38, 2)):
            v = ctypes.c_int(value)
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
        margins = (ctypes.c_int * 4)(-1, -1, -1, -1)
        dwm.DwmExtendFrameIntoClientArea(hwnd, margins)
        # recalculate the frame so the Windows title bar disappears
        ctypes.windll.user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x27)

    def nativeEvent(self, kind, message):
        if sys.platform == "win32":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x83 and msg.wParam:  # WM_NCCALCSIZE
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
        # ask Windows: Qt's frame size is wrong once the title bar is removed
        point, r = wintypes.POINT(), wintypes.RECT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
        ctypes.windll.user32.GetWindowRect(wintypes.HWND(int(self.winId())), ctypes.byref(r))
        return r.left <= point.x < r.right and r.top <= point.y < r.bottom

    def watch_cursor(self):
        if not self.isVisible() or QApplication.mouseButtons() != Qt.NoButton:
            return
        inside = (self.menu is not None and self.menu.isVisible()) or self.cursor_inside()
        if inside != self.inside:
            self.inside = inside
            self.slide(inside)
            if inside:
                self.idle.start()

    def moveEvent(self, e):
        super().moveEvent(e)
        self.video.viewport().update()

    def hide_bars(self):
        if not (self.isMaximized() or self.isFullScreen()) and self.cursor_inside():
            return
        if self.bar.underMouse() or self.top.underMouse():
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
        # video is only handled when the app was launched with one ("Open with")
        self.video_mode = launched and path.suffix.lower() in VIDEO
        self._scan_gen += 1
        if self.video_mode:
            self.files = [path]
            self.i = 0
            self.reload()
        elif path.suffix.lower() in VIDEO:
            return self.error("To play or trim a video, use Open with on the file.")
        else:
            # Show the requested image immediately; scan sibling files after first paint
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
            self.video.m.pause = False
        except Exception as e:
            self.error(e)
        self.place()
        QTimer.singleShot(50, self.prefetch)

    def reload(self):
        self._load_gen += 1
        if not self.path:
            self.video.m.command("stop"); self.video.m.still.setPixmap(QPixmap())
            self.open_button.setVisible(True)
            self.settings_button.setVisible(True)
            return
        self.open_button.setVisible(False)
        self.settings_button.setVisible(False)
        self.a = self.b = None
        self.video.reset()
        path = self.path
        self.setWindowTitle(path.name); self.title.setText(path.name)
        ready = self.ahead.take(path)
        ext = path.suffix.lower()
        if ready is None and ext not in VIDEO | ANIMATED:
            try:
                large = ext in CONVERT or path.stat().st_size > 4 * 1024 * 1024
            except OSError:
                large = False
            if large:
                # Decode giant / converted images off the UI thread so the window appears immediately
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
            self.video.m.pause = False
        except Exception as e:
            self.error(e)
        self.place()
        QTimer.singleShot(50, self.prefetch)

    def prefetch(self):
        n = len(self.files)
        if n > 1 and not self.video_mode:
            near = {(self.i + d) % n for d in (1, 2, -1)} - {self.i}
            order = sorted(near, key=lambda j: (j - self.i) % n)
            self.ahead.want([self.files[j] for j in order], screen_cap(self.video))

    def show_at(self, i):
        self.i = i; self.reload()

    def step(self, d):
        if self.files:
            self.show_at((self.i + d) % len(self.files))

    # ---- playback and overlay ----
    def toggle(self):
        self.video.m.pause = not self.video.m.pause

    def scrub(self, v):
        if self.video.m.duration:
            self.video.m.command("seek", v / 10, "absolute-percent+exact")

    def fullscreen(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def refresh(self):
        t, d = self.video.m.time_pos, self.video.m.duration
        moving = bool(d and d > .1 and self.path and self.path.suffix.lower() in VIDEO | {".gif", ".webp"})
        self.seek.setVisible(moving)
        self.prev.setVisible(not self.video_mode); self.next.setVisible(not self.video_mode)
        self.play.setVisible(moving)
        self.play.setText(PLAY if self.video.m.pause else PAUSE)
        for w in self.trim_buttons:
            w.setVisible(self.video_mode)
        self.max_button.setText(RESTORE if self.isMaximized() else MAX)
        text = f"{self.i + 1}/{len(self.files)}" if self.files else ""
        empty = not self.files
        self.open_button.setVisible(empty)
        self.settings_button.setVisible(empty)
        if moving and t is not None:
            if not self.seek.isSliderDown():
                self.seek.setValue(int(t / d * 1000))
            self.seek.update()
            text += f"   {t:.1f}s / {d:.1f}s"
        if self.a is not None or self.b is not None:
            text += f"   trim {self.a or 0:.1f} to {self.b or d or 0:.1f}"
        self.info.setText(text)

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
        h = self.video.height()
        for anim, y in zip(self.anims, (0 if show else -52, h - 90 if show else h)):
            anim.stop(); anim.setStartValue(anim.targetObject().pos())
            anim.setEndValue(QPoint(0, y)); anim.start()

    def place_pill(self):
        self.pill.move((self.video.width() - self.pill.width()) // 2,
                       self.video.height() - (130 if self.video_mode else 64))

    def toast(self, glyph, text, plain=False):
        self._init_deferred()
        if plain:
            self.pill.set_plain(text)
        else:
            self.pill.set_boxed(
                f"<span style=\"font-family:'Segoe Fluent Icons'\">{glyph}</span>&nbsp;&nbsp;{text}")
        self.place_pill()
        if self.pill.isHidden():
            self.pill.graphicsEffect().setOpacity(0)
            self.pill.show()
        self.pill.snapshot()
        self.fade_to(1); self.pill_timer.start()

    def fade_to(self, value):
        self.fade.stop()
        self.fade.setStartValue(self.pill.graphicsEffect().opacity())
        self.fade.setEndValue(float(value)); self.fade.start()

    def place(self):
        w, h = self.video.width(), self.video.height()
        open_sz = self.open_button.sizeHint()
        set_sz = self.settings_button.sizeHint()
        btn_w = max(open_sz.width(), set_sz.width())
        gap = 10
        top_y = (h - (open_sz.height() + gap + set_sz.height())) // 2
        self.open_button.setFixedSize(btn_w, open_sz.height())
        self.settings_button.setFixedSize(btn_w, set_sz.height())
        self.open_button.move((w - btn_w) // 2, top_y)
        self.settings_button.move((w - btn_w) // 2, top_y + open_sz.height() + gap)
        self.top.setGeometry(0, 0 if self.shown else -52, w, 52)
        if self.bar is not None:
            self.bar.setVisible(self.video_mode)
            self.bar.setGeometry(0, h - 90 if self.shown else h, w, 90)
        if self.pill is not None and self.pill.isVisible():
            self.place_pill()

    def resizeEvent(self, e):
        super().resizeEvent(e); self.place()

    # ---- trim ----
    def mark_a(self): self.a = self.video.m.time_pos
    def mark_b(self): self.b = self.video.m.time_pos

    def trim(self):
        if not self.video_mode:
            return
        a, b = self.a or 0, self.b or self.video.m.duration
        if not b or b <= a:
            return self.error("The end must be after the start.")
        out, _ = QFileDialog.getSaveFileName(self, "Save trimmed video",
                 str(self.path.with_stem(self.path.stem + "_trim")))
        if not out or Path(out).resolve() == self.path:
            return
        exact = QMessageBox.question(self, "Trim", "Exact cut? Yes re-encodes. No is fast "
                "but cuts on keyframes.") == QMessageBox.Yes
        cmd = ["ffmpeg", "-y", "-ss", str(a), "-i", str(self.path), "-t", str(b - a)]
        cmd += [] if exact else ["-c", "copy"]
        job = QProcess(self)
        job.finished.connect(lambda code, _: self.toast("\ue73e", "Trimmed video saved")
            if code == 0 else self.error("FFmpeg could not trim this file."))
        job.errorOccurred.connect(lambda _: self.error("FFmpeg did not run. Is it on PATH?"))
        job.start(cmd[0], cmd[1:] + [out])

    # ---- menu ----
    def _ensure_menu(self):
        if self.menu is None:
            self.build_menu()
        return self.menu

    def _refresh_menu_icons(self):
        fg = "#ffffff" if self.is_dark() else "#1a1a1a"
        del_fg = "#ff99a4" if self.is_dark() else "#c42b1c"
        for act in self.menu.actions():
            t = act.text()
            if t in ICONS:
                act.setIcon(glyph_icon(chr(ICONS[t]), del_fg if t == "Delete" else fg))
            elif t == "Set as":
                act.setIcon(glyph_icon(chr(0xEB9F), fg))
                for sub_act in act.menu().actions():
                    if sub_act.text() in ICONS:
                        sub_act.setIcon(glyph_icon(chr(ICONS[sub_act.text()]), fg))

    def build_menu(self):
        self.menu = AcrylicMenu(self)
        self.menu.set_dark(self.is_dark())
        self._file_actions = []
        def add(menu, text, fn, needs_file=True):
            act = QAction(text, self)
            act.triggered.connect(lambda: self.run(fn, text))
            menu.addAction(act)
            if needs_file:
                self._file_actions.append(act)
            return act
        def open_with():
            import subprocess
            subprocess.Popen(["rundll32", "shell32.dll,OpenAs_RunDLL", str(self.path)])
        def open_explorer():
            import subprocess
            subprocess.Popen(f'explorer /select,"{self.path}"')
        add(self.menu, "Open…", self.pick, needs_file=False)
        add(self.menu, "Save as", self.save_as)
        add(self.menu, "Print", self.print_)
        add(self.menu, "Copy", self.copy)
        add(self.menu, "Copy as path", lambda: QApplication.clipboard().setText(f'"{self.path}"'))
        sub = AcrylicMenu("Set as", self.menu)
        sub.set_dark(self.is_dark())
        self.menu.addMenu(sub)
        self._file_actions.append(sub.menuAction())
        add(sub, "Lock screen", self.lock_screen)
        add(sub, "Background", self.wallpaper)
        add(self.menu, "File info", self.file_info)
        add(self.menu, "Resize image", self.resize_image)
        self.menu.addSeparator()
        add(self.menu, "Open with", open_with)
        add(self.menu, "Open in File Explorer", open_explorer)
        self.menu.addSeparator()
        add(self.menu, "Delete", self.delete)
        self.menu.addSeparator()
        add(self.menu, "Settings", self.open_settings, needs_file=False)
        self._refresh_menu_icons()

    def contextMenuEvent(self, e):
        menu = self._ensure_menu()
        menu.set_dark(self.is_dark())
        has_file = bool(self.path)
        for act in self._file_actions:
            act.setEnabled(has_file)
        menu.popup(e.globalPos())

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
        images = " ".join(f"*{x}" for x in sorted(MEDIA - VIDEO))
        f, _ = QFileDialog.getOpenFileName(self, "Open image", "", f"Images ({images})")
        if f:
            self.open(Path(f).resolve())

    def still(self):
        """Current picture; for videos and GIFs, the current frame."""
        if self.path.suffix.lower() in VIDEO | {".gif"}:
            out = tmp_dir() / "frame.png"
            self.video.m.command("screenshot-to-file", str(out), "video")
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
        # Windows cannot use this format, so keep one hidden converted file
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
        if self.path.suffix.lower() not in VIDEO and m.movie is None and m.real.isValid():
            return f"{m.real.width()} × {m.real.height()}"
        return f"{m.width} × {m.height}"

    def file_info(self):
        s = self.path.stat()
        QMessageBox.information(self, "File info",
            f"{self.path}\n{self.real_size()}\n{s.st_size / 1048576:.2f} MB\n"
            f"Modified {QDateTime.fromSecsSinceEpoch(int(s.st_mtime)).toString('yyyy-MM-dd HH:mm')}")

    def resize_image(self):
        Image, _ = pil()
        if self.path.suffix.lower() in VIDEO | {".gif"}:
            return self.error("Resize works on still images only.")
        img = Image.open(decode(self.path))
        w, ok = QInputDialog.getInt(self, "Resize image", "New width in pixels", img.width, 1, 30000)
        if not ok:
            return
        f, _ = QFileDialog.getSaveFileName(self, "Save resized copy",
               str(self.path.with_name(self.path.stem + "_resized.png")))
        if f:
            img.resize((w, max(1, round(img.height * w / img.width)))).save(f)

    def delete(self):
        if self.settings.get("confirm_delete", True):
            if QMessageBox.question(self, "Delete", f"Move {self.path.name} to the Recycle Bin?") != QMessageBox.Yes:
                return
        from send2trash import send2trash
        self.video.m.command("stop")
        send2trash(str(self.path))
        del self.files[self.i]
        self.i = min(self.i, max(0, len(self.files) - 1))
        self.reload()

    def closeEvent(self, e):
        self.video.m.command("stop")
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