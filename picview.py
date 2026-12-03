#!/usr/bin/env python3
"""PicView - képnézegető macOS-re (PySide6 + Pillow).

Telepítés:  pip install PySide6 Pillow
Indítás:    python3 picview.py [mappa vagy kép]
"""
import os
import random
import shutil
import subprocess
import sys
from html import escape
from pathlib import Path

from PIL import Image, ImageEnhance, ImageOps
from PySide6.QtCore import QDir, QEvent, QObject, QPointF, QRect, QRectF, QSettings, QSize, Qt, QTimer, Signal, QFile, QFileSystemWatcher, QMimeData, QUrl
from PySide6.QtGui import (QAction, QColor, QDrag, QIcon, QImage, QImageReader, QKeySequence, QPainter,
                           QPalette, QPen, QPixmap, QTransform, QBrush)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QDialog, QDialogButtonBox,
                               QFileDialog, QFileSystemModel, QFormLayout, QHBoxLayout, QInputDialog, QLabel,
                               QAbstractItemView, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
                               QFileIconProvider, QPushButton, QSlider, QSpinBox, QSplitter, QStyle, QStyledItemDelegate, QToolButton, QTreeView, QVBoxLayout,
                               QWidget)

# Támogatott képkiterjesztések.
EXTS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff"}
# Alkalmazásszintű tartós beállítások (QSettings).
S = QSettings("PicView", "PicView")


# Beállítás beolvasása a QSettings-ből, az alapérték típusára konvertálva.
def cfg(key, default):
    return S.value(key, default, type=type(default))


# „12,34” alakú szöveg átalakítása n elemű egész listává (hibánál None).
def parse_ints(text, n, positive=True):
    """„12,34” formátumú beállítás -> n elemű egész lista (hibás érték esetén None)."""
    try:
        v = [int(x) for x in str(text).split(",")]
    except ValueError:
        return None
    if len(v) != n or (positive and not all(x > 0 for x in v)):
        return None
    return v


# Fájl Kukába helyezése; ha a Qt nem tudja, macOS-en a Finder (osascript) végzi el.
def trash(path):
    """Fájl a Kukába. Ha a Qt nem tudja (pl. Dropbox File Provider mappa, hiányzó
    engedély a build-elt appnak), a Finder végzi el a törlést a saját jogaival."""
    if QFile.moveToTrash(path):
        return True
    if sys.platform != "darwin":
        return False
    esc = os.path.abspath(path).replace("\\", "\\\\").replace('"', '\\"')
    script = f'tell application "Finder" to delete POSIX file "{esc}"'
    try:
        r = subprocess.run(["osascript", "-e", script], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and not os.path.exists(path)


# A mappában lévő képfájlok rendezett listája (rejtett fájlok nélkül).
def images_in(folder):
    try:
        names = [p for p in Path(folder).iterdir()
                 if p.is_file() and p.suffix.lower() in EXTS and not p.name.startswith(".")]
    except OSError:
        return []
    return sorted((str(p) for p in names), key=lambda s: os.path.basename(s).lower())


# A mappában lévő almappák rendezett listája (rejtett mappák nélkül).
def dirs_in(folder):
    try:
        names = [p for p in Path(folder).iterdir() if p.is_dir() and not p.name.startswith(".")]
    except OSError:
        return []
    return sorted((str(p) for p in names), key=lambda s: os.path.basename(s).lower())


# Ütközésmentes fájlnév képzése („… kópia”, „… kópia 2” utótaggal).
def unique_path(p):
    if not os.path.exists(p):
        return p
    stem, ext = os.path.splitext(p)
    n = 1
    while True:
        c = f"{stem} kópia{'' if n == 1 else ' ' + str(n)}{ext}"
        if not os.path.exists(c):
            return c
        n += 1


# Kép betöltése QPixmap-be EXIF-forgatással, opcionálisan max. oldalhosszra kicsinyítve.
def load_pixmap(path, maxside=None):
    r = QImageReader(path)
    r.setAutoTransform(True)
    if maxside and r.size().isValid() and max(r.size().width(), r.size().height()) > maxside:
        r.setScaledSize(r.size().scaled(maxside, maxside, Qt.KeepAspectRatio))
    img = r.read()
    return QPixmap.fromImage(img) if not img.isNull() else QPixmap()


# Pillow képből QImage készítése (RGBA).
def pil_to_qimage(im):
    im = im.convert("RGBA")
    return QImage(im.tobytes("raw", "RGBA"), im.width, im.height, im.width * 4,
                  QImage.Format_RGBA8888).copy()


# Kamera, rekesz, záridő és ISO kiolvasása az EXIF-ből egy szöveges sorba.
def exif_text(path):
    try:
        with Image.open(path) as im:
            ex = im.getexif()
            x = ex.get_ifd(0x8769)
            out = []
            if ex.get(272):
                out.append(str(ex.get(272)))
            if x.get(33437):
                out.append(f"f/{float(x[33437]):.1f}")
            if x.get(33434):
                t = float(x[33434])
                out.append(f"1/{round(1 / t)} s" if 0 < t < 1 else f"{t:g} s")
            if x.get(34855):
                out.append(f"ISO {x[34855]}")
            return " · ".join(out)
    except Exception:
        return ""


# Kép megjelenítő vászon nagyítással, görgetéssel és húzással.
class Canvas(QWidget):
    """Kép megjelenítése nagyítással és húzással."""
    changed = Signal(float, float, float)

    # Vászon kezdeti állapota: üres kép, illesztett nézet, háttérszín a beállításokból.
    def __init__(self):
        super().__init__()
        self.pm = QPixmap()
        self.scale = 1.0
        self.off = QPointF(0, 0)
        self.fit = True
        self._force = False
        self.drag = None
        self.bg = QColor(cfg("bg", "#0e0e10"))
        self.setMouseTracking(True)

    # Új kép beállítása; keep=False esetén újra illeszti a nézetet.
    def set_pixmap(self, pm, keep=False):
        self.pm = pm
        if keep:
            self.update()
        else:
            self.fit_view()

    # A képet a vászonhoz illeszti (force=True: kis képet is felnagyít).
    def fit_view(self, force=False):
        """force=True: a képernyőhöz illeszt (kis képet is felnagyít)."""
        self.fit, self._force = True, force
        self.off = QPointF(0, 0)
        if not self.pm.isNull() and self.width() > 0 and self.height() > 0:
            s = min(self.width() / self.pm.width(), self.height() / self.pm.height())
            self.scale = s if (force or not cfg("noupscale", True)) else min(s, 1.0)
        self.update()

    # Valódi méret (100%) beállítása középre igazítva.
    def actual(self):
        self.fit, self.scale, self.off = False, 1.0, QPointF(0, 0)
        self._emit()

    # Nagyítás/kicsinyítés f szorzóval a megadott pont (vagy a közép) körül.
    def zoom(self, f, anchor=None):
        self.fit = False
        mid = QPointF(self.width() / 2, self.height() / 2)
        anchor = anchor or mid
        new = max(0.02, min(32.0, self.scale * f))
        c = anchor + (mid + self.off - anchor) * (new / self.scale)
        self.off, self.scale = c - mid, new
        self._emit()

    # Újrafesti a vásznat, és jelzi a nagyítás/eltolás változását.
    def _emit(self):
        self.update()
        self.changed.emit(self.scale, self.off.x(), self.off.y())

    # Nagyítás és eltolás átvétele kívülről (összekapcsolt nézethez).
    def set_view(self, s, x, y):
        self.fit, self.scale, self.off = False, s, QPointF(x, y)
        self.update()

    # Átméretezéskor illesztett módban újra illeszti a képet.
    def resizeEvent(self, e):
        if self.fit:
            self.fit_view(self._force)

    # Háttér és a nagyított/eltolt kép kirajzolása.
    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), self.bg)
        if self.pm.isNull():
            return
        p.setRenderHint(QPainter.SmoothPixmapTransform, self.scale < 1)
        w, h = self.pm.width() * self.scale, self.pm.height() * self.scale
        cx, cy = self.width() / 2 + self.off.x(), self.height() / 2 + self.off.y()
        p.drawPixmap(QRectF(cx - w / 2, cy - h / 2, w, h), self.pm, QRectF(self.pm.rect()))

    # Egérgörgő: nagyítás az egérkurzor pozíciója körül.
    def wheelEvent(self, e):
        dy = e.angleDelta().y()
        if dy:
            self.zoom(1.0015 ** dy, e.position())

    # Dupla kattintás: váltás az illesztett nézet és a 100% között.
    def mouseDoubleClickEvent(self, e):
        if self.fit:
            self.actual()
        else:
            self.fit_view(True)
            self.changed.emit(self.scale, 0.0, 0.0)

    # Középső gomb: illesztés; bal gomb: húzás (pásztázás) kezdete.
    def mousePressEvent(self, e):
        if e.button() == Qt.MiddleButton:
            self.fit_view(True)
            self.changed.emit(self.scale, 0.0, 0.0)
        elif e.button() == Qt.LeftButton:
            self.drag = (e.position(), QPointF(self.off))

    # Húzás közben a kép eltolása.
    def mouseMoveEvent(self, e):
        if self.drag:
            self.fit = False
            self.off = self.drag[1] + e.position() - self.drag[0]
            self._emit()

    # Egérgomb felengedésekor a húzás vége.
    def mouseReleaseEvent(self, e):
        self.drag = None


# Kivágás kijelölését is támogató vászon a szerkesztőhöz.
class CropCanvas(Canvas):
    # Kivágás mód és kijelölés alapállapota.
    def __init__(self):
        super().__init__()
        self.crop_mode = False
        self.sel = QRectF()
        self.a = None

    # Vászon-koordináta átszámítása kép-koordinátává.
    def to_img(self, p):
        w, h = self.pm.width() * self.scale, self.pm.height() * self.scale
        ox = self.width() / 2 + self.off.x() - w / 2
        oy = self.height() / 2 + self.off.y() - h / 2
        return QPointF((p.x() - ox) / self.scale, (p.y() - oy) / self.scale)

    # Kivágás módban a kijelölés kezdőpontja, egyébként az alap viselkedés.
    def mousePressEvent(self, e):
        if self.crop_mode and e.button() == Qt.LeftButton:
            self.a, self.sel = e.position(), QRectF()
        else:
            super().mousePressEvent(e)

    # Kivágás módban a kijelölő téglalap frissítése húzás közben.
    def mouseMoveEvent(self, e):
        if self.crop_mode and self.a is not None:
            self.sel = QRectF(self.a, e.position()).normalized()
            self.update()
        else:
            super().mouseMoveEvent(e)

    # A kijelölés rögzítése, húzás vége.
    def mouseReleaseEvent(self, e):
        self.a = None
        super().mouseReleaseEvent(e)

    # A kijelölő kék szaggatott keret kirajzolása.
    def paintEvent(self, e):
        super().paintEvent(e)
        if self.crop_mode and not self.sel.isNull():
            p = QPainter(self)
            p.setPen(QPen(QColor("#4c8dff"), 2, Qt.DashLine))
            p.drawRect(self.sel)

    # A kijelölés képpontokban a képre vágva (túl kicsi területnél None).
    def crop_rect(self):
        if self.sel.isNull() or self.pm.isNull():
            return None
        r = QRectF(self.to_img(self.sel.topLeft()), self.to_img(self.sel.bottomRight()))
        r = r.intersected(QRectF(self.pm.rect())).toRect()
        return r if r.width() > 8 and r.height() > 8 else None


# Teljes képernyős nézegető lebegő eszköztárral és diavetítéssel.
class Viewer(QWidget):
    """Teljes képernyős nézegető lebegő eszköztárral és diavetítéssel."""
    closed = Signal(int)

    # Nézegető felépítése: vászon, infósáv, eszköztár, időzítők, megjelenítés.
    def __init__(self, files, i, parent, slideshow=False):
        super().__init__(parent, Qt.Window | Qt.WindowFullscreenButtonHint)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setWindowTitle("PicView")
        self.files, self.i, self.rot, self.pm0 = files, i, 0, QPixmap()
        self.canvas = Canvas()
        self.canvas.installEventFilter(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.canvas)
        self.info = QLabel(self)
        self.info.setStyleSheet("background:rgba(30,31,34,215);color:#f0f0f0;padding:12px 20px;font-size:13px")
        self.bar = QWidget(self)
        self.bar.setObjectName("bar")
        self.bar.setAttribute(Qt.WA_StyledBackground)
        self.bar.setStyleSheet(
            "QWidget#bar{background:rgba(30,31,34,225);border-radius:12px}"
            "QPushButton{color:#f0f0f0;background:rgba(255,255,255,30);border:0;border-radius:6px;"
            "height:34px;min-width:44px;padding:0 10px}QPushButton:hover{background:rgba(255,255,255,70)}")
        hl = QHBoxLayout(self.bar)
        hl.setContentsMargins(10, 8, 10, 8)
        for t, f in [("‹", lambda: self.go(-1)), ("›", lambda: self.go(1)),
                     ("−", lambda: self.canvas.zoom(1 / 1.25)), ("+", lambda: self.canvas.zoom(1.25)),
                     ("100%", lambda: self.canvas.actual()), ("Illesztés", lambda: self.canvas.fit_view(True)),
                     ("↺", lambda: self.rotate(-90)), ("↻", lambda: self.rotate(90)),
                     ("Diavetítés", lambda: self.toggle_slide()), ("Bezár", lambda: self.close())]:
            b = QPushButton(t)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(f)
            hl.addWidget(b)
        self.hide_t = QTimer(self)
        self.hide_t.setSingleShot(True)
        self.hide_t.setInterval(2500)
        self.hide_t.timeout.connect(self.hide_ui)
        self.slide = QTimer(self)
        self.slide.timeout.connect(self.tick)
        self.load()
        if cfg("fs", True):
            self.showFullScreen()
        else:
            self.resize(1100, 750)
            self.show()
        self.activateWindow()
        self.raise_()
        self.setFocus()
        self.show_ui()
        if slideshow:
            self.toggle_slide()

    # Az aktuális kép betöltése, infósor (név, méret, EXIF, sorszám) frissítése.
    def load(self):
        p = self.files[self.i]
        self.rot = 0
        self.pm0 = load_pixmap(p)
        self.canvas.set_pixmap(self.pm0)
        sz, mb = self.pm0.size(), os.path.getsize(p) / 1048576
        play = "   ▶" if self.slide.isActive() else ""
        self.info.setText(f"{os.path.basename(p)}    {sz.width()}×{sz.height()} · {mb:.1f} MB    "
                          f"{exif_text(p)}    {self.i + 1} / {len(self.files)}{play}")
        self.layout_ui()

    # Infósáv és eszköztár elhelyezése az ablakon belül.
    def layout_ui(self):
        self.info.setGeometry(0, 0, self.width(), self.info.sizeHint().height())
        s = self.bar.sizeHint()
        self.bar.setGeometry((self.width() - s.width()) // 2, self.height() - s.height() - 24,
                             s.width(), s.height())

    # Átméretezéskor a lebegő elemek újrapozicionálása.
    def resizeEvent(self, e):
        self.layout_ui()

    # Egérmozgásra előhozza az elrejtett felületi elemeket.
    def eventFilter(self, o, e):
        if e.type() == QEvent.MouseMove:
            self.show_ui()
        return False

    # Infósáv és eszköztár megjelenítése, az automatikus elrejtés időzítőjének indítása.
    def show_ui(self):
        self.layout_ui()
        self.info.show()
        self.bar.show()
        self.hide_t.start()

    # Infósáv és eszköztár elrejtése.
    def hide_ui(self):
        self.info.hide()
        self.bar.hide()

    # Lapozás d lépéssel (körbefordul az elejére/végére).
    def go(self, d):
        self.i = (self.i + d) % len(self.files)
        self.load()

    # Kép forgatása a megadott szöggel.
    def rotate(self, a):
        self.rot = (self.rot + a) % 360
        self.canvas.set_pixmap(self.pm0.transformed(QTransform().rotate(self.rot), Qt.SmoothTransformation))

    # Diavetítés léptetése (véletlen sorrend, ismétlés vagy leállás a beállítások szerint).
    def tick(self):
        n = len(self.files)
        if cfg("ss_random", False) and n > 1:
            j = self.i
            while j == self.i:
                j = random.randrange(n)
            self.i = j
        elif self.i + 1 >= n and not cfg("ss_loop", True):
            self.toggle_slide()
            return
        else:
            self.i = (self.i + 1) % n
        self.load()

    # Diavetítés indítása/leállítása.
    def toggle_slide(self):
        if self.slide.isActive():
            self.slide.stop()
        else:
            self.slide.start(cfg("ss_sec", 3) * 1000)
        self.load()

    # Gyorsbillentyűk: lapozás, nagyítás, illesztés, forgatás, diavetítés, teljes képernyő, kilépés.
    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Left, Qt.Key_Up, Qt.Key_PageUp, Qt.Key_Backspace):
            self.go(-1)
        elif k in (Qt.Key_Right, Qt.Key_Down, Qt.Key_PageDown, Qt.Key_Space):
            self.go(1)
        elif k in (Qt.Key_Plus, Qt.Key_Equal):
            self.canvas.zoom(1.25)
        elif k == Qt.Key_Minus:
            self.canvas.zoom(1 / 1.25)
        elif k == Qt.Key_0:
            self.canvas.fit_view(True)
        elif k == Qt.Key_1:
            self.canvas.actual()
        elif k == Qt.Key_R:
            self.rotate(-90 if e.modifiers() & Qt.ShiftModifier else 90)
        elif k == Qt.Key_S:
            self.toggle_slide()
        elif k == Qt.Key_F:
            self.showNormal() if self.isFullScreen() else self.showFullScreen()
        elif k == Qt.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(e)

    # Bezáráskor leállítja a diavetítést, és jelzi az utolsó kép indexét.
    def closeEvent(self, e):
        self.slide.stop()
        self.closed.emit(self.i)
        super().closeEvent(e)


# Két kép egymás mellett, összekapcsolt nagyítással és mozgatással.
class Compare(QDialog):
    """Két kép egymás mellett, összekapcsolt nagyítással."""

    # Két vászon felépítése címkékkel, összekapcsolás és illesztés/100% gombok.
    def __init__(self, a, b, parent):
        super().__init__(parent)
        self.setWindowTitle("Összehasonlítás")
        root = QVBoxLayout(self)
        row = QHBoxLayout()
        root.addLayout(row, 1)
        self.cv = []
        for path in (a, b):
            col = QVBoxLayout()
            pm = load_pixmap(path)
            mb = os.path.getsize(path) / 1048576
            lab = QLabel(f"{os.path.basename(path)} — {pm.width()}×{pm.height()} · {mb:.1f} MB")
            c = Canvas()
            c.set_pixmap(pm)
            col.addWidget(lab)
            col.addWidget(c, 1)
            row.addLayout(col, 1)
            self.cv.append(c)
        self.link = QCheckBox("Nagyítás és mozgatás összekapcsolása")
        self.link.setChecked(True)
        self.cv[0].changed.connect(lambda s, x, y: self.link.isChecked() and self.cv[1].set_view(s, x, y))
        self.cv[1].changed.connect(lambda s, x, y: self.link.isChecked() and self.cv[0].set_view(s, x, y))
        bar = QHBoxLayout()
        fit, act = QPushButton("Illesztés"), QPushButton("100%")
        fit.clicked.connect(lambda: [c.fit_view() for c in self.cv])
        act.clicked.connect(lambda: [c.actual() for c in self.cv])
        for w in (self.link, fit, act):
            bar.addWidget(w)
        bar.addStretch(1)
        root.addLayout(bar)
        self.resize(1200, 760)


# Egyszerű szerkesztő: forgatás, tükrözés, kivágás, fényerő/kontraszt/telítettség.
class Editor(QDialog):
    """Egyszerű szerkesztő: forgatás, tükrözés, kivágás, fényerő/kontraszt/telítettség."""
    saved = Signal(str)

    # Szerkesztő felépítése: kép betöltése, csúszkák és műveleti gombok.
    def __init__(self, path, parent):
        super().__init__(parent)
        self.path = path
        self.setWindowTitle("Szerkesztés — " + os.path.basename(path))
        self.resize(1100, 720)
        self.orig = ImageOps.exif_transpose(Image.open(path)).convert("RGBA")
        self.base, self.undo, self.small = self.orig, [], None
        self.canvas = CropCanvas()
        panel = QVBoxLayout()
        self.sl = {}
        for key, label in (("b", "Fényerő"), ("c", "Kontraszt"), ("s", "Telítettség")):
            s = QSlider(Qt.Horizontal)
            s.setRange(-100, 100)
            s.valueChanged.connect(lambda _=0: self.show_img())
            self.sl[key] = s
            panel.addWidget(QLabel(label))
            panel.addWidget(s)
        self.crop_btn = QPushButton("Kivágás kijelölése")
        self.crop_btn.setCheckable(True)
        self.crop_btn.toggled.connect(self.toggle_crop)
        btns = [("↺ Forgatás balra", lambda: self.geo(lambda im: im.rotate(90, expand=True))),
                ("↻ Forgatás jobbra", lambda: self.geo(lambda im: im.rotate(-90, expand=True))),
                ("Tükrözés vízszintesen", lambda: self.geo(ImageOps.mirror)),
                ("Tükrözés függőlegesen", lambda: self.geo(ImageOps.flip)),
                (None, None), ("Kivágás alkalmazása", self.apply_crop), ("Visszavonás", self.undo_last),
                ("Alaphelyzet", self.reset), (None, None),
                ("Mentés másként…", self.save_as), ("Mentés (felülírja)", self.save_over), ("Mégse", self.reject)]
        for t, f in btns:
            if t is None:
                panel.addSpacing(10)
                continue
            b = QPushButton(t)
            b.clicked.connect(f)
            panel.addWidget(b)
            if t.startswith("↻"):
                pass
        panel.insertWidget(6, self.crop_btn)
        panel.addStretch(1)
        side = QWidget()
        side.setFixedWidth(250)
        side.setLayout(panel)
        lay = QHBoxLayout(self)
        lay.addWidget(self.canvas, 1)
        lay.addWidget(side)
        self.new_base(self.orig, push=False)

    # Fényerő, kontraszt és telítettség alkalmazása a képre (az átlátszóság megmarad).
    def adjust(self, im):
        a = im.getchannel("A")
        rgb = im.convert("RGB")
        for k, E in (("b", ImageEnhance.Brightness), ("c", ImageEnhance.Contrast), ("s", ImageEnhance.Color)):
            rgb = E(rgb).enhance(1 + self.sl[k].value() / 100)
        rgb.putalpha(a)
        return rgb

    # A beállításokkal módosított kicsinyített előnézet megjelenítése.
    def show_img(self, fit=False):
        pm = QPixmap.fromImage(pil_to_qimage(self.adjust(self.small)))
        self.canvas.set_pixmap(pm, keep=not fit)

    # Új alapkép beállítása (opcionálisan visszavonási lépéssel, max. 8) és előnézet frissítése.
    def new_base(self, im, push=True):
        if push:
            self.undo = (self.undo + [self.base])[-8:]
        self.base = im
        self.small = im.copy()
        self.small.thumbnail((1600, 1600))
        self.canvas.sel = QRectF()
        self.show_img(fit=True)

    # Geometriai művelet (forgatás/tükrözés) végrehajtása az alapképen.
    def geo(self, fn):
        self.new_base(fn(self.base))

    # Kivágás-kijelölési mód be/ki kapcsolása.
    def toggle_crop(self, on):
        self.canvas.crop_mode = on
        self.canvas.sel = QRectF()
        self.canvas.setCursor(Qt.CrossCursor if on else Qt.ArrowCursor)
        self.canvas.update()

    # A kijelölt terület kivágása az eredeti felbontású képből.
    def apply_crop(self):
        r = self.canvas.crop_rect()
        if not r:
            QMessageBox.information(self, "Kivágás", "Előbb jelölj ki egy területet a „Kivágás kijelölése” bekapcsolásával.")
            return
        f = self.base.width / self.small.width
        self.new_base(self.base.crop((int(r.left() * f), int(r.top() * f),
                                      int((r.left() + r.width()) * f), int((r.top() + r.height()) * f))))
        self.crop_btn.setChecked(False)

    # Utolsó szerkesztési lépés visszavonása.
    def undo_last(self):
        if self.undo:
            self.new_base(self.undo.pop(), push=False)

    # Csúszkák nullázása és visszaállás az eredeti képre.
    def reset(self):
        for s in self.sl.values():
            s.blockSignals(True)
            s.setValue(0)
            s.blockSignals(False)
        self.new_base(self.orig)

    # Szerkesztett kép mentése a megadott útvonalra (JPEG-nél 95-ös minőség).
    def save(self, path):
        try:
            im = self.adjust(self.base)
            if Path(path).suffix.lower() in (".jpg", ".jpeg", ".bmp"):
                im = im.convert("RGB")
            im.save(path, quality=95) if Path(path).suffix.lower() in (".jpg", ".jpeg") else im.save(path)
        except Exception as ex:
            QMessageBox.critical(self, "Mentési hiba", str(ex))
            return
        self.saved.emit(path)
        self.accept()

    # Mentés az eredeti fájl felülírásával (megerősítés után).
    def save_over(self):
        if QMessageBox.question(self, "Mentés", "Felülírod az eredeti fájlt?") == QMessageBox.Yes:
            self.save(self.path)

    # Mentés másként: fájlnév kérése, kiterjesztés nélkül PNG.
    def save_as(self):
        p, _ = QFileDialog.getSaveFileName(self, "Mentés másként", self.path,
                                           "Képek (*.png *.jpg *.jpeg *.bmp *.webp *.tif)")
        if p:
            self.save(p if Path(p).suffix else p + ".png")


# Diavetítés beállító ablak (időköz, ismétlés, véletlen sorrend).
class SlideSettings(QDialog):
    # A diavetítés beállító űrlapjának felépítése a mentett értékekkel.
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Diavetítés beállításai")
        f = QFormLayout(self)
        self.sec = QSpinBox()
        self.sec.setRange(1, 60)
        self.sec.setSuffix(" mp")
        self.sec.setValue(cfg("ss_sec", 3))
        self.loop = QCheckBox("Ismétlés a végén újra")
        self.loop.setChecked(cfg("ss_loop", True))
        self.rnd = QCheckBox("Véletlen sorrend")
        self.rnd.setChecked(cfg("ss_random", False))
        f.addRow("Képek közti idő", self.sec)
        f.addRow(self.loop)
        f.addRow(self.rnd)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Ok).setText("Indítás")
        box.button(QDialogButtonBox.Cancel).setText("Mégse")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        f.addRow(box)

    # Diavetítés beállításainak mentése.
    def accept(self):
        S.setValue("ss_sec", self.sec.value())
        S.setValue("ss_loop", self.loop.isChecked())
        S.setValue("ss_random", self.rnd.isChecked())
        super().accept()


# Általános beállítások ablak.
class Settings(QDialog):
    # Beállítások űrlap: háttérszín, teljes képernyő, felnagyítás tiltása, indulási mappa.
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Beállítások")
        f = QFormLayout(self)
        self.bg = QColor(cfg("bg", "#0e0e10"))
        self.bgb = QPushButton(self.bg.name())
        self.bgb.clicked.connect(self.pick)
        self.fs = QCheckBox("Teljes képernyős nézegető")
        self.fs.setChecked(cfg("fs", True))
        self.nu = QCheckBox("Kis képeket ne nagyítsa fel illesztéskor")
        self.nu.setChecked(cfg("noupscale", True))
        self.folder = QLineEdit(cfg("start", ""))
        self.folder.setPlaceholderText("Utoljára megnyitott mappa")
        br = QPushButton("Tallózás…")
        br.clicked.connect(self.browse)
        row = QHBoxLayout()
        row.addWidget(self.folder, 1)
        row.addWidget(br)
        f.addRow("Nézegető háttérszíne", self.bgb)
        f.addRow(self.fs)
        f.addRow(self.nu)
        f.addRow("Indulási mappa", row)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        f.addRow(box)

    # Háttérszín kiválasztása színválasztóval.
    def pick(self):
        c = QColorDialog.getColor(self.bg, self)
        if c.isValid():
            self.bg = c
            self.bgb.setText(c.name())

    # Indulási mappa kiválasztása tallózással.
    def browse(self):
        d = QFileDialog.getExistingDirectory(self, "Indulási mappa", self.folder.text() or str(Path.home()))
        if d:
            self.folder.setText(d)

    # Általános beállítások mentése.
    def accept(self):
        S.setValue("bg", self.bg.name())
        S.setValue("fs", self.fs.isChecked())
        S.setValue("noupscale", self.nu.isChecked())
        S.setValue("start", self.folder.text())
        super().accept()


# Indexkép rajzolása a fájlnévvel, kijelölési kerettel.
class ThumbDelegate(QStyledItemDelegate):
    """Indexkép közvetlenül alatta a fájlnévvel; kijelöléskor világosszürke lekerekített keret (kék háttér nélkül)."""

    # Egy indexkép-elem kirajzolása: ikon, kijelölési keret, középre rövidített fájlnév.
    def paint(self, p, opt, idx):
        t = opt.decorationSize.width()
        r = opt.rect
        box = QRect(r.x() + (r.width() - t) // 2, r.y() + 6, t, t)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        icon = idx.data(Qt.DecorationRole)
        if isinstance(icon, QIcon) and not icon.isNull():
            icon.paint(p, box, Qt.AlignCenter)
        if opt.state & (QStyle.State_Selected | QStyle.State_HasFocus):   # kijelölt vagy aktív (fókuszált) elem
            p.setPen(QPen(QColor("#d0d0d0"), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(box).adjusted(-3, -3, 3, 3), 9, 9)
        fg = idx.data(Qt.ForegroundRole)
        p.setPen(fg.color() if isinstance(fg, QBrush) else opt.palette.color(QPalette.Text))
        p.setFont(opt.font)
        fm = opt.fontMetrics
        tr = QRect(r.x() + 2, box.y() + t + 7, r.width() - 4, fm.height())
        p.drawText(tr, Qt.AlignHCenter | Qt.AlignTop,
                   fm.elidedText(idx.data(Qt.DisplayRole) or "", Qt.ElideMiddle, tr.width()))
        p.restore()


# Finomított, lassított görgetés az indexkép-rácshoz (touchpad és egérgörgő kezelése).
def scroll_wheel(view, e, remainder, step_sizes, default_handler):
    bars = ((view.verticalScrollBar(), Qt.Vertical),
            (view.horizontalScrollBar(), Qt.Horizontal))
    angle = e.angleDelta()
    if angle.isNull():
        before = [(bar, axis, bar.value()) for bar, axis in bars]
        default_handler(e)
        for bar, axis, old_value in before:
            delta = bar.value() - old_value
            scaled = delta / 3 + remainder[axis]
            movement = round(scaled)
            step = step_sizes[axis]
            max_movement = max(1, (step + 2) // 3)
            if abs(movement) > max_movement:
                movement = max_movement if movement > 0 else -max_movement
                remainder[axis] = 0.0
            else:
                remainder[axis] = scaled - movement
            bar.setValue(old_value + movement)
        return

    for bar, axis in bars:
        delta = angle.y() if axis == Qt.Vertical else angle.x()
        step = step_sizes[axis]
        scaled = -delta * (step / 3) / 120 + remainder[axis]
        movement = round(scaled)
        max_movement = max(1, (step + 2) // 3)
        if abs(movement) > max_movement:
            movement = max_movement if movement > 0 else -max_movement
            remainder[axis] = 0.0
        else:
            remainder[axis] = scaled - movement
        bar.setValue(bar.value() + movement)
    e.accept()


# Bélyegképrács; az Enter megnyitja a kijelölt képet.
class ThumbList(QListWidget):
    """Bélyegképrács; az Enter megnyitja a kijelölt képet."""
    openRequested = Signal()
    moveRequested = Signal(list, str)

    # Görgetési maradék tárolásának inicializálása.
    def __init__(self, parent=None):
        super().__init__(parent)
        self._wheel_remainder = {Qt.Vertical: 0.0, Qt.Horizontal: 0.0}

    # Kijelölt elemek fájl-URL-ként kerülnek a drag-and-drop adatba.
    def mimeData(self, items):
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(item.data(Qt.UserRole)) for item in items])
        return data

    # A Qt beépített Move művelete ne törölje a rács elemeit; az áthelyezést a főablak végzi.
    def startDrag(self, supported_actions):
        items = self.selectedItems()
        if not items:
            return
        drag = QDrag(self)
        drag.setMimeData(self.mimeData(items))
        drag.exec(Qt.MoveAction)

    # Csak érvényes, helyi fájlokra és mappacélra enged mozgatást.
    def can_drop(self, event):
        if not event.mimeData().hasUrls():
            return False
        item = self.itemAt(event.position().toPoint())
        if item is None:
            return False
        destination = item.data(Qt.UserRole)
        if not os.path.isdir(destination):
            return False
        destination = os.path.realpath(destination)
        for url in event.mimeData().urls():
            if not url.isLocalFile():
                return False
            source = url.toLocalFile()
            if not (os.path.isfile(source) or os.path.isdir(source)):
                return False
            source_real = os.path.realpath(source)
            try:
                if os.path.isdir(source) and os.path.commonpath((destination, source_real)) == source_real:
                    return False
            except ValueError:
                return False
            if os.path.dirname(source_real) == destination:
                return False
        return True

    # Helyi fájlokat enged be; a mappacél ellenőrzése a húzás közben történik.
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and all(url.isLocalFile() for url in event.mimeData().urls()):
            event.setDropAction(Qt.MoveAction)
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self.can_drop(event):
            event.setDropAction(Qt.MoveAction)
            event.accept()
        else:
            event.ignore()

    # A fájlrendszer-mozgatást a főablak végzi, az elemeket nem rendezzük át a listában.
    def dropEvent(self, event):
        if not self.can_drop(event):
            event.ignore()
            return
        item = self.itemAt(event.position().toPoint())
        paths = [url.toLocalFile() for url in event.mimeData().urls()]
        self.moveRequested.emit(paths, item.data(Qt.UserRole))
        event.setDropAction(Qt.MoveAction)
        event.accept()

    # Az Enter/Return billentyű parancsikon-ütközésének kizárása.
    def event(self, e):
        if e.type() == QEvent.ShortcutOverride and e.key() in (Qt.Key_Return, Qt.Key_Enter):
            e.accept()
            return True
        return super().event(e)

    # Görgetés a rács méretéhez igazított lépésközzel.
    def wheelEvent(self, e):
        grid_size = self.gridSize()
        scroll_wheel(self, e, self._wheel_remainder,
                     {Qt.Vertical: grid_size.height(), Qt.Horizontal: grid_size.width()},
                     super().wheelEvent)

    # Enter lenyomásakor jelzi a megnyitási kérést.
    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.openRequested.emit()
        else:
            super().keyPressEvent(e)


# Ikon átszínezése okkersárgára (az aktív mappa jelölésére).
def ochre_icon(icon):
    """Az ikon átszínezése okkersárgára (az árnyalatok és az átlátszóság megmaradnak)."""
    out = QIcon()
    for n in (16, 32, 64, 128):
        img = icon.pixmap(QSize(n, n)).toImage().convertToFormat(QImage.Format_RGBA8888)
        if img.isNull():
            continue
        im = Image.frombuffer("RGBA", (img.width(), img.height()), bytes(img.constBits()),
                              "raw", "RGBA", img.bytesPerLine(), 1)
        alpha = im.getchannel("A")
        h, sat, v = im.convert("RGB").convert("HSV").split()
        h = h.point(lambda _: 28)                                  # ~40° = okkersárga árnyalat
        sat = sat.point(lambda x: min(255, int(x * 1.1)))
        v = v.point(lambda x: int(x * 0.88))
        rgb = Image.merge("HSV", (h, sat, v)).convert("RGB")
        rgb.putalpha(alpha)
        pm = QPixmap.fromImage(pil_to_qimage(rgb))
        out.addPixmap(pm)
        out.addPixmap(pm, QIcon.Selected)     # kijelölve se kapjon kék árnyalatot
    return out if not out.isNull() else icon


# Mappafa-modell, amelyben az aktív mappa ikonja okkersárga.
class DirModel(QFileSystemModel):
    """Mappafa-modell: az aktív (megnyitott) mappa ikonja okkersárga."""

    # Aktív mappa és ikongyorsítótár inicializálása.
    def __init__(self, parent=None):
        super().__init__(parent)
        self.active = ""
        self._cache = {}

    # Aktív mappa beállítása és a régi/új elem ikonjának frissítése.
    def set_active(self, path):
        old, self.active = self.active, os.path.normpath(path) if path else ""
        self._cache.clear()
        for pth in (old, self.active):
            if pth:
                i = self.index(pth)
                if i.isValid():
                    self.dataChanged.emit(i, i, [Qt.DecorationRole])

    # Az aktív mappa ikonját okkersárgára cseréli, a többi adat változatlan.
    def data(self, index, role=Qt.DisplayRole):
        v = super().data(index, role)
        if role == Qt.DecorationRole and index.column() == 0 and self.active and isinstance(v, QIcon):
            path = os.path.normpath(self.filePath(index))
            if path == self.active:
                if path not in self._cache:
                    self._cache[path] = ochre_icon(v)
                return self._cache[path]
        return v


# Főablak: mappafa, indexképek, előnézet, eszköztár és fájlműveletek.
class Main(QMainWindow):
    # Főablak felépítése: panelek, műveletek, menük, eszköztár, állapotsor, mappa megnyitása.
    def __init__(self, start, open_file=None):
        super().__init__()
        self.setWindowTitle("PicView")
        self.setFocusPolicy(Qt.StrongFocus)
        self.setWindowFlag(Qt.WindowFullscreenButtonHint, True)   # macOS: a zöld gomb valódi teljes képernyő
        self.files, self.queue, self.folder = [], [], ""
        self.cut_set = set()
        self.viewer = None
        # panelek állapota (mentett értékek a beállításokból)
        self.tree_on = cfg("ui/tree_on", True)      # mappafa panel látható-e
        self.list_on = cfg("ui/list_on", True)      # indexkép panel látható-e
        self.sz_v = parse_ints(cfg("ui/sz_v", ""), 2) or [520, 240]    # [mappafa, előnézet]
        self.sz_h = parse_ints(cfg("ui/sz_h", ""), 2) or [280, 1000]   # [bal oszlop, indexképek]
        self.nd = 0            # az indexkép-lista elején álló mappák száma
        self.pmax = False      # az előnézet a teljes ablakot kitölti
        self.pnav_on = False   # navigációs sáv látható-e teljes ablakos előnézetben
        self.preview_path = None
        self.preview_pm0 = QPixmap()
        self.preview_rot = 0
        self.resize(1280, 800)
        g = parse_ints(cfg("ui/win", ""), 4, positive=False)
        if g and g[2] > 300 and g[3] > 200:
            r = QRect(*g)
            if any(sc.availableGeometry().intersects(r) for sc in QApplication.screens()):
                self.setGeometry(r)
            else:
                self.resize(g[2], g[3])
        if cfg("ui/max", False):
            self.setWindowState(self.windowState() | Qt.WindowMaximized)
        self.loader = QTimer(self)
        self.loader.setInterval(0)
        self.loader.timeout.connect(self.load_some)
        self.folder_watcher = QFileSystemWatcher(self)
        self.folder_watcher.directoryChanged.connect(self.schedule_folder_refresh)
        self.folder_watcher.fileChanged.connect(self.schedule_folder_refresh)
        self.folder_refresh = QTimer(self)
        self.folder_refresh.setSingleShot(True)
        self.folder_refresh.setInterval(250)
        self.folder_refresh.timeout.connect(self.refresh_changed_folder)

        self.expanded = set()          # a mappafában kinyitott mappák (az újraépítéshez)
        self.model = self.make_model()
        self.tree = QTreeView()
        self.attach_model()
        self.tree.setHeaderHidden(True)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.tree_menu)
        self.tree.expanded.connect(lambda i: self.expanded.add(self.model.filePath(i)))
        self.tree.collapsed.connect(lambda i: self.expanded.discard(self.model.filePath(i)))
        self.prev = Canvas()
        self.prev.bg = QColor("#18191b")
        self.prev.setMinimumHeight(200)
        self.vsplit = QSplitter(Qt.Vertical)
        self.vsplit.setChildrenCollapsible(False)
        self.vsplit.addWidget(self.tree)
        self.vsplit.addWidget(self.prev)
        self.vsplit.splitterMoved.connect(lambda *_: self.remember())

        self.list = ThumbList()
        self.list.setItemDelegate(ThumbDelegate(self.list))
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        self.list.setSelectionMode(QListWidget.ExtendedSelection)
        self.list.setDragEnabled(True)
        self.list.setAcceptDrops(True)
        self.list.setDropIndicatorShown(True)
        self.list.setDragDropMode(QAbstractItemView.DragOnly)
        self.list.setAcceptDrops(True)
        self.list.setDefaultDropAction(Qt.MoveAction)
        self.list.moveRequested.connect(self.move_to_folder)
        self.list.setSpacing(4)
        self.list.itemSelectionChanged.connect(self.on_sel)
        self.list.itemDoubleClicked.connect(self.activate)
        self.list.openRequested.connect(lambda: self.activate())
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.context_menu)
        self.hsplit = QSplitter()
        self.hsplit.setChildrenCollapsible(False)
        self.hsplit.addWidget(self.vsplit)
        self.hsplit.addWidget(self.list)
        self.hsplit.splitterMoved.connect(lambda *_: self.remember())
        self.nav_panel = QWidget()
        self.nav_panel.setStyleSheet(
            "QWidget#previewNavigation{background:#1e1f22}"
            "QPushButton{min-width:44px;padding:4px 12px}")
        self.nav_panel.setObjectName("previewNavigation")
        nav_layout = QHBoxLayout(self.nav_panel)
        nav_layout.setContentsMargins(8, 4, 8, 4)
        self.nav_prev = QPushButton("‹")
        self.nav_prev.setFocusPolicy(Qt.NoFocus)
        self.nav_prev.clicked.connect(lambda: self.step(-1))
        self.nav_label = QLabel()
        self.nav_label.setAlignment(Qt.AlignCenter)
        self.nav_next = QPushButton("›")
        self.nav_next.setFocusPolicy(Qt.NoFocus)
        self.nav_next.clicked.connect(lambda: self.step(1))
        nav_layout.addStretch(1)
        nav_layout.addWidget(self.nav_prev)
        nav_layout.addWidget(self.nav_label)
        nav_layout.addWidget(self.nav_next)
        self.nav_controls = []
        for text, callback in [
            ("−", lambda: self.prev.zoom(1 / 1.25)),
            ("+", lambda: self.prev.zoom(1.25)),
            ("100%", self.prev.actual),
            ("Illesztés", lambda: self.prev.fit_view(True)),
            ("↺", lambda: self.rotate_preview(-90)),
            ("↻", lambda: self.rotate_preview(90)),
        ]:
            button = QPushButton(text)
            button.setFocusPolicy(Qt.NoFocus)
            button.clicked.connect(callback)
            nav_layout.addWidget(button)
            self.nav_controls.append(button)
        nav_layout.addStretch(1)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        content_layout.addWidget(self.hsplit, 1)
        content_layout.addWidget(self.nav_panel)
        self.setCentralWidget(content)

        self.act = {}
        specs = [
            ("help", "Súgó", [], self.show_help),
            ("open", "Mappa…", [QKeySequence.Open], self.choose_folder),
            ("up", "↑ Fel", [], self.go_parent),
            ("view", "Nézegető", [QKeySequence("Return"), QKeySequence("Enter")], lambda: self.open_viewer()),
            ("slide", "Diavetítés", [QKeySequence("F5")], self.slideshow),
            ("cmp", "Összehasonlítás", [QKeySequence("Ctrl+K")], self.compare),
            ("edit", "Képszerkesztő", [QKeySequence("Ctrl+E")], self.edit),
            ("rename", "Átnevezés…", [QKeySequence("F2"), QKeySequence("Ctrl+R")], self.rename),
            ("copy", "Másolás", [QKeySequence.Copy], lambda: self.copy()),
            ("cut", "Kivágás", [QKeySequence.Cut], lambda: self.copy(True)),
            ("paste", "Beillesztés", [QKeySequence.Paste], self.paste),
            ("del", "Törlés", [QKeySequence("Delete"), QKeySequence("Ctrl+Backspace")], self.delete),
            ("prefs", "Beállítások", [QKeySequence.Preferences], self.settings),
            ("newwin", "Új ablak", [QKeySequence.New], lambda: self.new_instance()),
            ("newdir", "Új mappa…", [QKeySequence("Ctrl+Shift+N")], lambda: self.new_folder()),
            ("switch", "Váltás a panelek között", [QKeySequence("Tab"), QKeySequence("Shift+Tab")],
             lambda: self.switch_panel()),
            ("full", "Teljes képernyő", [QKeySequence("F")], self.toggle_full),
            ("esc", "Előnézet visszaállítása", [QKeySequence("Escape")], lambda: self.set_pmax(False))]
        for key, text, keys, fn in specs:
            a = QAction(text, self)
            if key == "full":
                a.setCheckable(True)
                a.setChecked(self.isFullScreen())
            a.setShortcuts(keys)
            a.setMenuRole(QAction.NoRole)
            a.triggered.connect(lambda _=False, f=fn: f())
            self.act[key] = a
        # be/kikapcsolható panel-műveletek
        for key, text, seq, fn in [("tree", "Mappafa", "Ctrl+1", self.toggle_tree),
                                   ("list", "Indexképek", "Ctrl+2", self.toggle_list),
                                   ("pmax", "Előnézet teljes ablakban", "P", self.set_pmax),
                                   ("nav", "Navigációs panel", "W", self.toggle_nav_panel)]:
            a = QAction(text, self)
            a.setCheckable(True)
            a.setShortcut(QKeySequence(seq))
            a.setMenuRole(QAction.NoRole)
            a.triggered.connect(lambda on, f=fn: f(on))
            self.act[key] = a
        self.nav_button = QToolButton()
        self.nav_button.setText(self.act["nav"].text())
        self.nav_button.setCheckable(True)
        self.nav_button.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.nav_button.clicked.connect(self.toggle_nav_panel)
        self.addAction(self.act["esc"])      # ESC: nem szerepel menüben, de az ablakban működik
        tb = self.addToolBar("Fő")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        tb.setStyleSheet("QToolButton:checked{background-color:#555}")
        for k in ("help", "open", "view", "slide", "cmp", "edit", "del", "prefs"):
            tb.addAction(self.act[k])
        tb.addSeparator()
        for k in ("tree", "list", "full", "pmax"):
            tb.addAction(self.act[k])
        self.nav_button_action = tb.addWidget(self.nav_button)
        tb.addAction(self.act["up"])
        mb = self.menuBar()
        for title, keys in (("Fájl", ("open", "newwin", "newdir", "view", "edit", "prefs")),
                            ("Szerkesztés", ("copy", "cut", "paste", None, "rename", "del")),
                            ("Nézet", ("tree", "list", "pmax", "nav", "full", "switch", None, "slide", "cmp"))):
            m = mb.addMenu(title)
            for k in keys:
                m.addSeparator() if k is None else m.addAction(self.act[k])

        self.stat = QLabel()
        self.stat.setContentsMargins(10, 0, 0, 0)
        self.statusBar().addWidget(self.stat, 1)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(80, 300)
        self.slider.setFixedWidth(160)
        self.slider.setValue(cfg("thumb", 150))
        self.slider.valueChanged.connect(self.resize_thumbs)
        self.statusBar().addPermanentWidget(QLabel("Bélyegkép:"))
        self.statusBar().addPermanentWidget(self.slider)
        self.apply_thumb_size()

        self.apply_layout()
        self.open_folder(start, select=open_file)
        if open_file:
            QTimer.singleShot(0, lambda: self.open_viewer())

    # --- panelek elrendezése ---
    # Az aktuális panelméretek megjegyzése.
    def remember(self):
        """Az aktuális panelméretek megjegyzése (csak ha a panel látszik és nincs teljes ablakos előnézet)."""
        if self.pmax:
            return
        v, h = self.vsplit.sizes(), self.hsplit.sizes()
        if self.tree_on and all(x > 0 for x in v):
            self.sz_v = v
        if self.list_on and all(x > 0 for x in h):
            self.sz_h = h

    # A megjegyzett panelméretek visszaállítása.
    def fit_sizes(self):
        if self.pmax:
            return
        if self.tree_on:
            self.vsplit.setSizes(self.sz_v)
        if self.list_on:
            self.hsplit.setSizes(self.sz_h)

    # Panelek láthatóságának és a műveletek állapotának frissítése.
    def apply_layout(self):
        self.tree.setVisible(self.tree_on and not self.pmax)
        self.list.setVisible(self.list_on and not self.pmax)
        self.nav_panel.setVisible(self.pmax and self.pnav_on)
        for k, v in (("tree", self.tree_on), ("list", self.list_on), ("pmax", self.pmax),
                     ("nav", self.pnav_on)):
            self.act[k].setChecked(v)
        self.act["tree"].setEnabled(not self.pmax)
        self.act["list"].setEnabled(not self.pmax)
        self.act["esc"].setEnabled(self.pmax)
        self.act["switch"].setEnabled(not self.pmax)
        self.act["nav"].setEnabled(self.pmax)
        self.nav_button_action.setVisible(self.pmax)
        self.nav_button.setEnabled(self.pmax)
        self.nav_button.setChecked(self.pnav_on)
        self.fit_sizes()
        QTimer.singleShot(0, self.fit_sizes)      # a láthatóvá váló panel elrendezése után még egyszer
        if self.tree_on and not self.pmax:
            QTimer.singleShot(0, lambda: self.tree.scrollTo(self.tree.currentIndex()))

    # Mappafa panel ki/be kapcsolása.
    def toggle_tree(self, on):
        self.remember()
        self.tree_on = on
        self.apply_layout()

    # Indexkép panel ki/be kapcsolása.
    def toggle_list(self, on):
        self.remember()
        self.list_on = on
        self.apply_layout()

    # Előnézet teljes ablakos módjának be/ki kapcsolása.
    def set_pmax(self, on):
        """Az előnézet a teljes ablakot kitölti (on) / visszaáll a korábbi méretre (off)."""
        if on == self.pmax:
            return
        if on:
            self.remember()          # a visszaállításhoz a korábbi méretek
        self.pmax = on
        self.pnav_on = False
        self.apply_layout()
        self.show_preview()          # teljes ablakhoz nagyobb felbontású előnézet
        if on:
            self.setFocus()
        else:
            (self.list if self.list_on else self).setFocus()

    # Navigációs sáv ki/be kapcsolása teljes ablakos előnézetben.
    def toggle_nav_panel(self, on):
        self.pnav_on = on and self.pmax
        self.apply_layout()

    # Fókusz váltása a mappafa és az indexképek között (Tab).
    def switch_panel(self):
        """Tab: a fókusz a Mappafa és az Indexképek panel között vált (csak a látható panelek között)."""
        if self.pmax:
            return
        target = self.list if self.tree.hasFocus() else self.tree
        if (target is self.tree and not self.tree_on) or (target is self.list and not self.list_on):
            target = self.list if self.list_on else (self.tree if self.tree_on else None)
        if target is not None:
            target.setFocus(Qt.TabFocusReason)

    # Teljes képernyő be/ki.
    def toggle_full(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    # A kijelölt kép előnézetének betöltése.
    def show_preview(self):
        rows = self.sel_rows()
        path = self.files[rows[-1]] if rows else None
        if path != self.preview_path:
            self.preview_rot = 0
        self.preview_path = path
        self.preview_pm0 = load_pixmap(path) if path else QPixmap()
        self.render_preview()

    # Az előnézet kirajzolása az aktuális forgatással.
    def render_preview(self):
        pm = self.preview_pm0
        if not pm.isNull() and self.preview_rot:
            pm = pm.transformed(QTransform().rotate(self.preview_rot), Qt.SmoothTransformation)
        self.prev.set_pixmap(pm)

    # Az előnézet forgatása a megadott szöggel.
    def rotate_preview(self, angle):
        if self.preview_pm0.isNull():
            return
        self.preview_rot = (self.preview_rot + angle) % 360
        self.render_preview()

    # Kijelölés léptetése előző/következő képre.
    def step(self, d):
        n = len(self.files)
        if not n:
            return
        rows = self.sel_rows()
        r = max(0, min(n - 1, (rows[-1] if rows else -1) + d))
        self.list.clearSelection()
        self.list.setCurrentRow(self.nd + r)

    # A teljes képernyő gomb állapotának frissítése.
    def changeEvent(self, e):
        if e.type() == QEvent.WindowStateChange:
            now = self.isFullScreen()
            if hasattr(self, "act") and "full" in self.act:
                self.act["full"].setChecked(now)
        super().changeEvent(e)

    # Teljes ablakos előnézetben a nyílbillentyűk/Space/Backspace lapoznak.
    def keyPressEvent(self, e):
        k = e.key()
        if self.pmax and k in (Qt.Key_Left, Qt.Key_Up, Qt.Key_PageUp, Qt.Key_Backspace):
            self.step(-1)
        elif self.pmax and k in (Qt.Key_Right, Qt.Key_Down, Qt.Key_PageDown, Qt.Key_Space):
            self.step(1)
        else:
            super().keyPressEvent(e)

    # Kilépéskor a panelméretek, ablakgeometria és állapot mentése.
    def closeEvent(self, e):
        self.remember()
        S.setValue("ui/tree_on", self.tree_on)
        S.setValue("ui/list_on", self.list_on)
        S.setValue("ui/sz_v", ",".join(map(str, self.sz_v)))
        S.setValue("ui/sz_h", ",".join(map(str, self.sz_h)))
        away = self.isMaximized() or self.isFullScreen()
        g = self.normalGeometry() if away else self.geometry()
        if g.width() > 0 and g.height() > 0:
            S.setValue("ui/win", f"{g.x()},{g.y()},{g.width()},{g.height()}")
        S.setValue("ui/max", self.isMaximized() and not self.isFullScreen())
        S.sync()
        super().closeEvent(e)

    # --- mappa és bélyegképek ---
    # Indexkép-méret alkalmazása az ikonokra és a rácsra.
    def apply_thumb_size(self):
        t = self.slider.value()
        self.list.setIconSize(QSize(t, t))
        self.list.setGridSize(QSize(t + 24, t + 34))
        for i in range(self.list.count()):
            self.list.item(i).setSizeHint(QSize(t + 24, t + 34))

    # Csúszka változásakor a méret mentése és az indexképek újragenerálása.
    def resize_thumbs(self):
        S.setValue("thumb", self.slider.value())
        self.apply_thumb_size()
        self.queue = list(range(self.nd, self.list.count()))
        self.loader.start()

    # Mappaválasztó ablak megnyitása.
    def choose_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Mappa megnyitása", self.folder or str(Path.home()))
        if d:
            self.open_folder(d)

    # Ugrás a szülőmappába.
    def go_parent(self):
        current = os.path.abspath(self.folder)
        parent = os.path.dirname(current)
        if parent != current:
            self.open_folder(parent)

    # Új mappafa-modell létrehozása (csak mappák).
    def make_model(self):
        m = DirModel(self)
        m.setRootPath("/")
        m.setFilter(QDir.AllDirs | QDir.NoDotAndDotDot)
        return m

    # Modell hozzákötése a mappafához, mappaváltás figyelése.
    def attach_model(self):
        self.tree.setModel(self.model)
        for c in (1, 2, 3):
            self.tree.hideColumn(c)
        self.tree.selectionModel().currentChanged.connect(lambda cur, _: self.open_folder(self.model.filePath(cur)))

    # Mappafa újraépítése lemezről a kinyitott mappák megtartásával.
    def refresh_tree(self, reveal=None):
        """A mappafa újraolvasása a lemezről (a macOS fájlfigyelő nem mindig jelez), a kinyitott mappák megtartásával."""
        keep = sorted((x for x in self.expanded if os.path.isdir(x)), key=lambda x: x.count("/"))
        if reveal and os.path.isdir(reveal):
            keep.append(reveal)
        self.expanded = set()
        old = self.model
        self.model = self.make_model()
        self.attach_model()
        old.deleteLater()
        for path in keep:
            self.tree.expand(self.model.index(path))
        if self.folder:
            sm = self.tree.selectionModel()
            sm.blockSignals(True)
            idx = self.model.index(self.folder)
            self.tree.setCurrentIndex(idx)
            self.tree.scrollTo(idx)
            sm.blockSignals(False)
            self.model.set_active(self.folder)

    # Fájlművelet utáni teljes frissítés (mappafa és indexképek).
    def reload(self, select=None):
        """Fájlművelet után: mappafa és indexképek frissítése."""
        self.refresh_tree()
        self.open_folder(self.folder, select=select)

    # A mappa tartalmának ujjlenyomata a változások észleléséhez.
    def listing_signature(self, files, dirs):
        image_state = []
        for path in files:
            try:
                stat = os.stat(path)
                image_state.append((path, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
            except OSError:
                image_state.append((path, None))
        return tuple(dirs), tuple(image_state)

    # Mappa megnyitása: lista felépítése, fájlfigyelés, indexképek betöltése.
    def open_folder(self, path, select=None):
        if not os.path.isdir(path):
            return
        self.folder = path
        self.act["up"].setEnabled(os.path.dirname(os.path.abspath(path)) != os.path.abspath(path))
        S.setValue("last", path)
        self.list.blockSignals(True)
        self.list.clear()
        self.list.blockSignals(False)
        self.files = images_in(path)
        dirs = dirs_in(path)
        self._folder_signature = self.listing_signature(self.files, dirs)
        watched = self.folder_watcher.directories() + self.folder_watcher.files()
        if watched:
            self.folder_watcher.removePaths(watched)
        failed_watches = self.folder_watcher.addPaths([path, *self.files])
        if failed_watches:
            self.statusBar().showMessage("Néhány fájl automatikus figyelése nem sikerült.", 5000)
        self.nd = len(dirs)
        folder_icon = QFileIconProvider().icon(QFileIconProvider.Folder)
        for d in dirs:                      # előbb az almappák
            it = QListWidgetItem(folder_icon, os.path.basename(d))
            it.setData(Qt.UserRole, d)
            it.setSizeHint(self.list.gridSize())
            self.list.addItem(it)
        for f in self.files:
            it = QListWidgetItem(os.path.basename(f))
            it.setData(Qt.UserRole, f)
            it.setSizeHint(self.list.gridSize())
            self.list.addItem(it)
        self.queue = list(range(self.nd, self.list.count()))
        self.loader.start()
        self.setWindowTitle(f"PicView — {path}")
        sm = self.tree.selectionModel()
        sm.blockSignals(True)
        idx = self.model.index(path)
        self.tree.setCurrentIndex(idx)
        self.tree.scrollTo(idx)
        sm.blockSignals(False)
        self.model.set_active(path)
        if select in self.files:
            self.list.setCurrentRow(self.nd + self.files.index(select))
        elif select in dirs:
            self.list.setCurrentRow(dirs.index(select))
        self.on_sel()

    # Fájlrendszer-változás esetén késleltetett frissítés ütemezése.
    def schedule_folder_refresh(self, _path):
        self.folder_refresh.start()

    # Újraolvassa a mappát, ha a tartalma ténylegesen megváltozott.
    def refresh_changed_folder(self):
        if not os.path.isdir(self.folder):
            return
        signature = self.listing_signature(images_in(self.folder), dirs_in(self.folder))
        if signature == self._folder_signature:
            return
        current = self.list.currentItem()
        selected = current.data(Qt.UserRole) if current else None
        self.preview_path = None
        self.open_folder(self.folder, select=selected)

    # Indexképek betöltése kis adagokban a felület akadásmentessége érdekében.
    def load_some(self):
        for _ in range(4):
            if not self.queue:
                self.loader.stop()
                return
            it = self.list.item(self.queue.pop(0))
            if it is None:
                continue
            rd = QImageReader(it.data(Qt.UserRole))
            rd.setAutoTransform(True)
            if rd.size().isValid():
                side = self.slider.value() * 2
                rd.setScaledSize(rd.size().scaled(side, side, Qt.KeepAspectRatio))
            img = rd.read()
            if not img.isNull():
                it.setIcon(QIcon(QPixmap.fromImage(img)))

    # --- kijelölés ---
    # A kijelölt képek indexei (a mappák kihagyásával).
    def sel_rows(self):
        """A kijelölt képek indexe a self.files listában (a mappák kimaradnak)."""
        return sorted(r - self.nd for r in (self.list.row(i) for i in self.list.selectedItems())
                      if self.nd <= r < self.nd + len(self.files))

    # A kijelölt elemek útvonalai sorrendben.
    def sel_paths(self):
        return [item.data(Qt.UserRole)
                for item in sorted(self.list.selectedItems(), key=self.list.row)]

    # Kijelölés változásakor műveletek engedélyezése, előnézet és állapotsor frissítése.
    def on_sel(self):
        rows = self.sel_rows()
        selected = self.list.selectedItems()
        folder_selected = len(selected) == 1 and self.list.row(selected[0]) < self.nd
        self.nav_label.setText(f"{rows[-1] + 1} / {len(self.files)}" if rows else "0 / 0")
        self.nav_prev.setEnabled(len(self.files) > 1)
        self.nav_next.setEnabled(len(self.files) > 1)
        for button in self.nav_controls:
            button.setEnabled(bool(rows))
        self.act["del"].setEnabled(bool(selected))
        self.act["edit"].setEnabled(bool(rows))
        for k in ("copy", "cut"):
            self.act[k].setEnabled(bool(selected))
        self.act["rename"].setEnabled(bool(rows) or folder_selected)
        if rows:
            p = self.files[rows[-1]]
            if p != self.preview_path:
                self.preview_path = p
                self.preview_rot = 0
                self.preview_pm0 = load_pixmap(p)
            self.render_preview()
            sz = QImageReader(p).size()
            extra = f" · {os.path.basename(p)} · {sz.width()}×{sz.height()} · {os.path.getsize(p) / 1048576:.1f} MB" if len(rows) == 1 else ""
        else:
            self.preview_path = None
            self.preview_pm0 = QPixmap()
            self.preview_rot = 0
            self.render_preview()
            extra = ""
        dirs = f" · {self.nd} mappa" if self.nd else ""
        self.stat.setText(f"{len(self.files)} kép{dirs} · {len(rows)} kijelölve{extra}")

    # --- műveletek ---
    # Teljes képernyős nézegető indítása a kijelölt képnél.
    def open_viewer(self, slideshow=False):
        if not self.files:
            return
        rows = self.sel_rows()
        row = rows[0] if rows else 0
        v = Viewer(self.files[:], row, None, slideshow)
        v.closed.connect(self.on_viewer_closed)
        self.viewer = v

    # Dupla kattintás/Enter: mappába lép, képnél nézegetőt nyit.
    def activate(self, item=None):
        """Dupla kattintás / Enter: mappába belép, képnél megnyitja a nézegetőt."""
        it = item or self.list.currentItem()
        if it is not None and self.list.row(it) < self.nd:
            path = it.data(Qt.UserRole)
            QTimer.singleShot(0, lambda: self.open_folder(path))   # a lista ürítése előtt visszatérünk a jelzésből
        else:
            self.open_viewer()

    # Nézegető bezárása után a kijelölés a legutóbbi képre áll.
    def on_viewer_closed(self, i):
        self.viewer = None
        self.raise_()
        self.activateWindow()
        if 0 <= i < len(self.files):
            self.list.clearSelection()
            self.list.setCurrentRow(self.nd + i)
        self.list.setFocus()

    # Diavetítés beállításainak kérése, majd indítása.
    def slideshow(self):
        if self.files and SlideSettings(self).exec():
            self.open_viewer(True)

    # Két kijelölt kép összehasonlítása.
    def compare(self):
        rows = self.sel_rows()
        if len(rows) < 2:
            QMessageBox.information(self, "Összehasonlítás", "Jelölj ki két képet (Cmd+kattintás).")
            return
        Compare(self.files[rows[0]], self.files[rows[1]], self).showMaximized()

    # A kijelölt kép megnyitása a szerkesztőben.
    def edit(self):
        rows = self.sel_rows()
        if not rows:
            return
        try:
            ed = Editor(self.files[rows[0]], self)
        except Exception as ex:
            QMessageBox.critical(self, "Hiba", f"A kép nem nyitható meg szerkesztésre:\n{ex}")
            return
        ed.saved.connect(lambda p: (setattr(self, 'folder', os.path.dirname(p)), self.reload(select=p)))
        ed.exec()

    # Kijelölt képek és mappák Kukába helyezése megerősítés után.
    def delete(self):
        paths = self.sel_paths()
        if not paths:
            return
        folders = sum(os.path.isdir(p) for p in paths)
        files = len(paths) - folders
        if folders and files:
            text = f"{files} fájl és {folders} mappa áthelyezése a Kukába?"
        elif folders:
            text = f"{folders} mappa áthelyezése a Kukába?"
        else:
            text = f"{files} fájl áthelyezése a Kukába?"
        if QMessageBox.question(self, "Törlés", text) != QMessageBox.Yes:
            return

        failed = []
        for path in paths:
            if not trash(path):
                failed.append(os.path.basename(path))

        # Ha az aktuális mappa vagy annak almappája lett törölve, lépjünk a törölt
        # mappa szülőmappájába, hogy ne maradjon érvénytelen az aktív nézet.
        for path in paths:
            try:
                if os.path.commonpath((os.path.abspath(self.folder), os.path.abspath(path))) == os.path.abspath(path):
                    parent = os.path.dirname(os.path.abspath(path))
                    if os.path.isdir(parent):
                        self.folder = parent
            except ValueError:
                pass
        self.reload()
        if failed:
            QMessageBox.warning(self, "Törlés", "Nem sikerült a Kukába helyezni:\n" + "\n".join(failed))

    # Kép (vagy több kép sorszámozva) átnevezése, mappánál mappaátnevezés.
    def rename(self):
        selected = self.list.selectedItems()
        if len(selected) == 1 and self.list.row(selected[0]) < self.nd:
            self.rename_folder(selected[0].data(Qt.UserRole))
            return
        rows = self.sel_rows()
        if not rows:
            return
        paths = [self.files[r] for r in rows]
        bad = lambda n: "/" in n or n.startswith(".")
        if len(paths) == 1:
            old = os.path.basename(paths[0])
            name, ok = QInputDialog.getText(self, "Átnevezés", "Új fájlnév:", QLineEdit.Normal, old)
            name = name.strip()
            if not ok or not name or name == old:
                return
            if bad(name):
                QMessageBox.warning(self, "Átnevezés", "A név nem tartalmazhat „/” jelet, és nem kezdődhet ponttal.")
                return
            if not os.path.splitext(name)[1]:
                name += os.path.splitext(old)[1]
            targets = [os.path.join(self.folder, name)]
            clash = [t for t in targets if os.path.exists(t) and not os.path.samefile(t, paths[0])]
        else:
            base, ok = QInputDialog.getText(self, "Átnevezés", f"{len(paths)} fájl közös neve (sorszámmal bővül):",
                                            QLineEdit.Normal, "")
            base = base.strip()
            if not ok or not base:
                return
            if bad(base):
                QMessageBox.warning(self, "Átnevezés", "A név nem tartalmazhat „/” jelet, és nem kezdődhet ponttal.")
                return
            w = len(str(len(paths)))
            targets = [os.path.join(self.folder, f"{base}_{i + 1:0{w}d}{os.path.splitext(p)[1]}")
                       for i, p in enumerate(paths)]
            clash = [t for t in targets if os.path.exists(t)]
        if clash:
            QMessageBox.warning(self, "Átnevezés", "Már létezik ilyen nevű fájl:\n" +
                                "\n".join(os.path.basename(t) for t in clash))
            return
        try:
            for p, t in zip(paths, targets):
                os.rename(p, t)
        except OSError as ex:
            QMessageBox.critical(self, "Átnevezés", str(ex))
        self.cut_set = set()
        self.reload(select=targets[0])
        for t in targets:
            if t in self.files:
                self.list.item(self.nd + self.files.index(t)).setSelected(True)

    # Mappa átnevezése ellenőrzésekkel, a nézet útvonalainak frissítésével.
    def rename_folder(self, path):
        if not os.path.isdir(path):
            return
        old = os.path.basename(path)
        name, ok = QInputDialog.getText(self, "Mappa átnevezése", "Új mappanév:",
                                        QLineEdit.Normal, old)
        name = name.strip()
        if not ok or not name or name == old:
            return
        if "/" in name or name.startswith("."):
            QMessageBox.warning(self, "Mappa átnevezése",
                                "A név nem tartalmazhat „/” jelet, és nem kezdődhet ponttal.")
            return
        target = os.path.join(os.path.dirname(path), name)
        if os.path.exists(target):
            QMessageBox.warning(self, "Mappa átnevezése", "Már létezik ilyen nevű fájl vagy mappa.")
            return

        # Útvonal átszámítása az átnevezett mappa új helyére.
        def moved(p):
            if p:
                try:
                    if os.path.commonpath((os.path.abspath(p), os.path.abspath(path))) == os.path.abspath(path):
                        relative = os.path.relpath(p, path)
                        return target if relative == os.curdir else os.path.join(target, relative)
                except ValueError:
                    pass
            return p

        selected = self.list.currentItem()
        selected_path = selected.data(Qt.UserRole) if selected and self.list.row(selected) >= self.nd else None
        try:
            os.rename(path, target)
        except OSError as ex:
            QMessageBox.critical(self, "Mappa átnevezése", str(ex))
            return
        self.folder = moved(self.folder)
        self.expanded = {moved(p) for p in self.expanded}
        self.refresh_tree(reveal=os.path.dirname(target))
        self.open_folder(self.folder, select=moved(selected_path))
        if os.path.dirname(target) == self.folder:
            dirs = dirs_in(self.folder)
            if target in dirs:
                self.list.setCurrentRow(dirs.index(target))

    # Mappa Kukába helyezése a mappafa jobbklikk-menüjéből.
    def delete_folder(self, path):
        if not os.path.isdir(path):
            return
        name = os.path.basename(path)
        if QMessageBox.question(self, "Mappa törlése",
                                f"A „{name}” mappa áthelyezése a Kukába?") != QMessageBox.Yes:
            return
        if not trash(path):
            QMessageBox.warning(self, "Mappa törlése",
                                f"Nem sikerült a Kukába helyezni:\n{name}")
            return

        try:
            if os.path.commonpath((os.path.abspath(self.folder), os.path.abspath(path))) == os.path.abspath(path):
                parent = os.path.dirname(os.path.abspath(path))
                if os.path.isdir(parent):
                    self.folder = parent
        except ValueError:
            pass
        self.reload()

    # Kijelölt elemek másolása/kivágása a vágólapra.
    def copy(self, cut=False):
        paths = self.sel_paths()
        if not paths:
            return
        md = QMimeData()
        if not cut and len(paths) == 1 and os.path.isfile(paths[0]):
            reader = QImageReader(paths[0])
            reader.setAutoTransform(True)
            image = reader.read()
            if image.isNull():
                QMessageBox.warning(self, "Másolás", f"A kép tartalma nem olvasható: {reader.errorString()}")
            else:
                md.setImageData(image)
        md.setUrls([QUrl.fromLocalFile(p) for p in paths])
        QApplication.clipboard().setMimeData(md)
        self.cut_set = set(paths) if cut else set()
        for i in range(self.list.count()):
            self.list.item(i).setData(Qt.ForegroundRole, None)
        if cut:
            for item in self.list.selectedItems():
                item.setForeground(QBrush(QColor("#777777")))
        self.statusBar().showMessage(f"{len(paths)} elem {'kivágva' if cut else 'másolva'}", 3000)

    # Vágólap tartalmának beillesztése az aktuális mappába (másolás vagy mozgatás).
    def paste(self):
        srcs = []
        for url in QApplication.clipboard().mimeData().urls():
            if not url.isLocalFile():
                continue
            src = url.toLocalFile()
            if os.path.isfile(src) or os.path.isdir(src):
                srcs.append(src)
        if not srcs or not self.folder:
            return
        move = bool(self.cut_set) and set(srcs) == self.cut_set
        destination = os.path.realpath(self.folder)
        for src in srcs:
            if not os.path.isdir(src):
                continue
            source = os.path.realpath(src)
            try:
                is_descendant = os.path.commonpath((destination, source)) == source
            except ValueError:
                is_descendant = False
            if is_descendant:
                QMessageBox.warning(self, "Beillesztés",
                                    "Mappát nem lehet saját magába vagy saját almappájába másolni.")
                return
        last = None
        try:
            for src in srcs:
                if move and os.path.dirname(os.path.realpath(src)) == destination:
                    continue
                dst = unique_path(os.path.join(self.folder, os.path.basename(src)))
                if move:
                    shutil.move(src, dst)
                elif os.path.isdir(src):
                    shutil.copytree(src, dst)
                else:
                    shutil.copy2(src, dst)
                last = dst
        except OSError as ex:
            QMessageBox.critical(self, "Beillesztés", str(ex))
        if move:
            self.cut_set = set()
        self.reload(select=last)

    # Fájlok vagy mappák mozgatása a rácsban megcélzott almappába.
    def move_to_folder(self, paths, destination):
        if not os.path.isdir(destination):
            return
        destination_real = os.path.realpath(destination)
        active_real = os.path.realpath(self.folder)
        moved = []
        failed = []
        for source in paths:
            if not (os.path.isfile(source) or os.path.isdir(source)):
                failed.append(os.path.basename(source))
                continue
            source_real = os.path.realpath(source)
            try:
                if os.path.isdir(source) and os.path.commonpath((destination_real, source_real)) == source_real:
                    failed.append(os.path.basename(source))
                    continue
                if os.path.commonpath((active_real, source_real)) == source_real:
                    failed.append(os.path.basename(source))
                    continue
            except ValueError:
                failed.append(os.path.basename(source))
                continue
            if os.path.dirname(source_real) == destination_real:
                continue
            target = unique_path(os.path.join(destination, os.path.basename(source)))
            try:
                shutil.move(source, target)
            except OSError:
                failed.append(os.path.basename(source))
                continue
            moved.append(source)

        if moved:
            self.cut_set.difference_update(moved)
            self.reload()
            self.statusBar().showMessage(f"{len(moved)} elem áthelyezve: {destination}", 5000)
        if failed:
            QMessageBox.warning(self, "Áthelyezés",
                                "Nem sikerült áthelyezni:\n" + "\n".join(failed))

    # Jobb kattintásos menü az indexképeken.
    def context_menu(self, pos):
        it = self.list.itemAt(pos)
        if it is not None and not it.isSelected():
            self.list.clearSelection()
            it.setSelected(True)
            self.list.setCurrentItem(it)
        m = QMenu(self)
        for k in ("view", "edit", None, "copy", "cut", "paste", None, "rename", "del", None, "newdir"):
            m.addSeparator() if k is None else m.addAction(self.act[k])
        m.exec(self.list.viewport().mapToGlobal(pos))

    # Külső kérésre mappa/kép megnyitása, a nyitott nézegető lecserélésével.
    def open_path(self, path):
        """Külső megnyitási kérés (másik példány, Finder): mappára vált, képnél meg is jeleníti a képet."""
        path = os.path.abspath(path)
        if self.viewer is not None:                       # a nyitott nézegetőt lecseréljük
            v, self.viewer = self.viewer, None
            try:
                v.closed.disconnect(self.on_viewer_closed)
            except Exception:
                pass
            v.close()
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()
        if os.path.isfile(path):
            self.open_folder(os.path.dirname(path), select=path)
            if path in self.files:
                self.open_viewer()
        elif os.path.isdir(path):
            self.open_folder(path)

    # Új, önálló PicView példány indítása az aktuális mappával.
    def new_instance(self):
        """Új, önálló PicView példány indítása az aktuális mappával."""
        args = [self.folder] if self.folder else []
        if getattr(sys, "frozen", False):          # csomagolt (.app) futtatás
            cmd = [sys.executable, "--new"] + args
        else:
            cmd = [sys.executable, os.path.abspath(__file__), "--new"] + args
        try:
            subprocess.Popen(cmd, start_new_session=True)
        except OSError as ex:
            QMessageBox.critical(self, "Új ablak", str(ex))

    # Új mappa létrehozása névkéréssel és ellenőrzéssel.
    def new_folder(self, base=None):
        base = base or self.folder
        if not base or not os.path.isdir(base):
            return
        name, ok = QInputDialog.getText(self, "Új mappa", f"Mappa neve ({os.path.basename(base) or base}):",
                                        QLineEdit.Normal, "Új mappa")
        name = name.strip()
        if not ok or not name:
            return
        if "/" in name or name.startswith("."):
            QMessageBox.warning(self, "Új mappa", "A név nem tartalmazhat „/” jelet, és nem kezdődhet ponttal.")
            return
        target = os.path.join(base, name)
        if os.path.exists(target):
            QMessageBox.warning(self, "Új mappa", "Már létezik ilyen nevű fájl vagy mappa.")
            return
        try:
            os.mkdir(target)
        except OSError as ex:
            QMessageBox.critical(self, "Új mappa", str(ex))
            return
        self.refresh_tree(reveal=base)
        self.statusBar().showMessage(f"Mappa létrehozva: {target}", 5000)

    # Jobb kattintásos menü a mappafán (átnevezés, új mappa).
    def tree_menu(self, pos):
        idx = self.tree.indexAt(pos)
        base = self.model.filePath(idx) if idx.isValid() else self.folder
        m = QMenu(self)
        if idx.isValid():
            m.addAction("Mappa átnevezése…", lambda: self.rename_folder(base))
            m.addAction("Mappa törlése…", lambda: self.delete_folder(base))
        m.addAction("Új mappa…").triggered.connect(lambda: self.new_folder(base))
        m.exec(self.tree.viewport().mapToGlobal(pos))

    # Súgó ablak a gyorsbillentyűk táblázatával.
    def show_help(self):
        main_rows = [
            ("Mappa megnyitása", "open"),
            ("Nézegető megnyitása", "view"),
            ("Diavetítés", "slide"),
            ("Összehasonlítás", "cmp"),
            ("Képszerkesztő", "edit"),
            ("Átnevezés", "rename"),
            ("Másolás / kivágás / beillesztés", "copy", "cut", "paste"),
            ("Törlés", "del"),
            ("Beállítások", "prefs"),
            ("Új ablak / új mappa", "newwin", "newdir"),
            ("Váltás a panelek között", "switch"),
            ("Teljes képernyő", "full"),
            ("Mappafa / indexképek ki-be", "tree", "list"),
            ("Előnézet teljes ablakban / navigációs panel", "pmax", "nav"),
            ("Előnézet visszaállítása", "esc"),
        ]
        main_table = "".join(
            "<tr><td>{}</td><td><code>{}</code></td></tr>".format(
                escape(label),
                escape(", ".join(
                    sequence.toString(QKeySequence.NativeText)
                    for key in keys for sequence in self.act[key].shortcuts()
                )))
            for label, *keys in main_rows
        )
        viewer_rows = [
            ("Előző / következő kép", "← / ↑ / PageUp / Backspace  ·  → / ↓ / PageDown / Space"),
            ("Nagyítás / kicsinyítés", "+ vagy =  ·  −"),
            ("Illesztés / 100%", "0  ·  1"),
            ("Forgatás jobbra / balra", "R  ·  Shift+R"),
            ("Diavetítés / teljes képernyő", "S  ·  F"),
            ("Nézegető bezárása", "Escape"),
        ]
        viewer_table = "".join(
            "<tr><td>{}</td><td><code>{}</code></td></tr>".format(escape(label), escape(keys))
            for label, keys in viewer_rows
        )
        dialog = QDialog(self)
        dialog.setWindowTitle("Súgó")
        layout = QVBoxLayout(dialog)
        text = QLabel(
            "<h2>PicView v1.1</h2>"
            "<p>Válasszon mappát a képek böngészéséhez. Az indexképre kattintva "
            "megjelenik az előnézet; Enterrel vagy dupla kattintással a Nézegető nyitható meg. "
            "A teljes ablakos előnézetben a képek a nyílbillentyűkkel is lapozhatók.</p>"
            "<h3>Főablak gyorsgombjai</h3>"
            f"<table cellspacing='0' cellpadding='3'>{main_table}</table>"
            "<h3>Nézegető gyorsgombjai</h3>"
            f"<table cellspacing='0' cellpadding='3'>{viewer_table}</table>",
            dialog)
        text.setTextFormat(Qt.RichText)
        text.setWordWrap(True)
        text.setMinimumWidth(580)
        layout.addWidget(text)
        buttons = QDialogButtonBox(QDialogButtonBox.Close, parent=dialog)
        buttons.rejected.connect(dialog.accept)
        layout.addWidget(buttons)
        dialog.exec()

    # Beállítások ablak megnyitása.
    def settings(self):
        Settings(self).exec()


# Sötét Fusion paletta beállítása az alkalmazásra.
def dark(app):
    app.setStyle("Fusion")
    p = QPalette()
    for role, col in [(QPalette.Window, "#26272b"), (QPalette.WindowText, "#e6e6e6"),
                      (QPalette.Base, "#1e1f22"), (QPalette.AlternateBase, "#26272b"),
                      (QPalette.Text, "#e6e6e6"), (QPalette.Button, "#3a3b40"),
                      (QPalette.ButtonText, "#e6e6e6"), (QPalette.Highlight, "#2f4f86"),
                      (QPalette.HighlightedText, "#ffffff"), (QPalette.ToolTipBase, "#26272b"),
                      (QPalette.ToolTipText, "#e6e6e6")]:
        p.setColor(role, QColor(col))
    app.setPalette(p)


# Kezeletlen kivétel kiírása stderr-re és hibaablakban.
def show_error(t, v, tb):
    import traceback
    msg = "".join(traceback.format_exception(t, v, tb))
    sys.stderr.write(msg)
    try:
        QMessageBox.critical(None, "PicView hiba", msg[-1500:])
    except Exception:
        pass


# Régi SVG ikon-terv (a program jelenleg nem használja).
ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024" role="img" aria-label="macOS képnézegető ikon – Cyberpunk Neon sötét változat">
  <defs>
    
    <linearGradient id="cyberBgGrad" x1="8%" y1="6%" x2="92%" y2="94%">
      <stop offset="0%" stop-color="#090D16" />
      <stop offset="52%" stop-color="#111026" />
      <stop offset="100%" stop-color="#07131E" />
    </linearGradient>

    
    <radialGradient id="cyberAmbientGlow" cx="24%" cy="20%" r="68%">
      <stop offset="0%" stop-color="#FF2A85" stop-opacity="0.24" />
      <stop offset="50%" stop-color="#00F0FF" stop-opacity="0.12" />
      <stop offset="100%" stop-color="#090D16" stop-opacity="0" />
    </radialGradient>

    
    <linearGradient id="cyberPaneGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#182238" stop-opacity="0.78" />
      <stop offset="55%" stop-color="#11182C" stop-opacity="0.68" />
      <stop offset="100%" stop-color="#1D1333" stop-opacity="0.82" />
    </linearGradient>

    
    <linearGradient id="cyberPaneStroke" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#00F0FF" stop-opacity="0.95" />
      <stop offset="50%" stop-color="#A855F7" stop-opacity="0.55" />
      <stop offset="100%" stop-color="#FF2A85" stop-opacity="0.9" />
    </linearGradient>

    
    <radialGradient id="cyberLensGrad" cx="35%" cy="30%" r="70%">
      <stop offset="0%" stop-color="#00F0FF" stop-opacity="0.28" />
      <stop offset="68%" stop-color="#0F172A" stop-opacity="0.72" />
      <stop offset="100%" stop-color="#FF2A85" stop-opacity="0.22" />
    </radialGradient>

    
    <linearGradient id="cyberLensRing" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#00F0FF" />
      <stop offset="55%" stop-color="#38BDF8" />
      <stop offset="100%" stop-color="#FF2A85" />
    </linearGradient>

    
    <linearGradient id="cyberSkyGrad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#090B1A" />
      <stop offset="55%" stop-color="#1E1035" />
      <stop offset="100%" stop-color="#3B124C" />
    </linearGradient>

    
    <linearGradient id="cyberSunGrad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#FFE600" />
      <stop offset="55%" stop-color="#FF2A85" />
      <stop offset="100%" stop-color="#9333EA" />
    </linearGradient>

    
    <linearGradient id="cyberMountainBack" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#00F0FF" />
      <stop offset="100%" stop-color="#0284C7" />
    </linearGradient>

    
    <linearGradient id="cyberMountainFront" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#FF2A85" />
      <stop offset="100%" stop-color="#6D28D9" />
    </linearGradient>

    
    <linearGradient id="cyberBeamGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#00F0FF" stop-opacity="0.22" />
      <stop offset="100%" stop-color="#FF2A85" stop-opacity="0.03" />
    </linearGradient>

    
    <filter id="neonCyanGlow" x="-30%" y="-30%" width="160%" height="160%">
      <feDropShadow dx="0" dy="0" stdDeviation="10" flood-color="#00F0FF" flood-opacity="0.65" />
    </filter>

    <filter id="neonPinkGlow" x="-30%" y="-30%" width="160%" height="160%">
      <feDropShadow dx="0" dy="0" stdDeviation="12" flood-color="#FF2A85" flood-opacity="0.65" />
    </filter>

    <filter id="cyberPaneShadow" x="-20%" y="-20%" width="140%" height="145%">
      <feDropShadow dx="0" dy="22" stdDeviation="26" flood-color="#000000" flood-opacity="0.65" />
    </filter>

    
    <clipPath id="squircleClipCyber">
      <rect x="112" y="112" width="800" height="800" rx="184" ry="184" />
    </clipPath>

    
    <clipPath id="miniPhotoClipCyber">
      <rect x="348" y="346" width="328" height="236" rx="34" ry="34" />
    </clipPath>
  </defs>

  <g clip-path="url(#squircleClipCyber)">
    
    <rect x="112" y="112" width="800" height="800" fill="url(#cyberBgGrad)" />
    <rect x="112" y="112" width="800" height="800" fill="url(#cyberAmbientGlow)" />

    
    <rect x="112" y="112" width="800" height="5" fill="#00F0FF" opacity="0.55" />

    
    <g filter="url(#cyberPaneShadow)">
      <rect x="236" y="220" width="552" height="584" rx="76" ry="76" fill="url(#cyberPaneGrad)" />
      <rect x="237.5" y="221.5" width="549" height="581" rx="74.5" ry="74.5" fill="none" stroke="url(#cyberPaneStroke)" stroke-width="3.5" />

      
      <polygon points="236,360 440,220 545,220 236,445" fill="url(#cyberBeamGrad)" />

      
      <path d="M 292 356 L 292 316 Q 292 288 320 288 L 360 288" fill="none" stroke="#00F0FF" stroke-width="14" stroke-linecap="round" stroke-linejoin="round" filter="url(#neonCyanGlow)" />
      <path d="M 664 288 L 704 288 Q 732 288 732 316 L 732 356" fill="none" stroke="#FF2A85" stroke-width="14" stroke-linecap="round" stroke-linejoin="round" filter="url(#neonPinkGlow)" />
      <path d="M 292 608 L 292 648 Q 292 676 320 676 L 360 676" fill="none" stroke="#FF2A85" stroke-width="14" stroke-linecap="round" stroke-linejoin="round" filter="url(#neonPinkGlow)" />
      <path d="M 664 676 L 704 676 Q 732 676 732 648 L 732 608" fill="none" stroke="#00F0FF" stroke-width="14" stroke-linecap="round" stroke-linejoin="round" filter="url(#neonCyanGlow)" />

      
      <g clip-path="url(#miniPhotoClipCyber)">
        <rect x="348" y="346" width="328" height="236" fill="url(#cyberSkyGrad)" />

        
        <circle cx="592" cy="414" r="32" fill="url(#cyberSunGrad)" filter="url(#neonPinkGlow)" />
        <line x1="556" y1="416" x2="628" y2="416" stroke="#1E1035" stroke-width="3" />
        <line x1="560" y1="426" x2="624" y2="426" stroke="#1E1035" stroke-width="3.5" />

        
        <path d="M 332 582 L 456 444 L 580 582 Z" fill="url(#cyberMountainBack)" opacity="0.88" />

        
        <path d="M 438 582 L 566 462 L 702 582 Z" fill="url(#cyberMountainFront)" />

        
        <polyline points="332,582 456,444 580,582" fill="none" stroke="#A5F3FC" stroke-width="2.5" opacity="0.85" />
        <polyline points="438,582 566,462 702,582" fill="none" stroke="#FBCFE8" stroke-width="2.5" opacity="0.85" />
      </g>

      
      <rect x="348" y="346" width="328" height="236" rx="34" ry="34" fill="none" stroke="#00F0FF" stroke-width="3.5" opacity="0.8" />

      
      <line x1="364" y1="642" x2="432" y2="642" stroke="#00F0FF" stroke-width="12" stroke-linecap="round" filter="url(#neonCyanGlow)" />
      <line x1="458" y1="642" x2="482" y2="642" stroke="#FF2A85" stroke-width="12" stroke-linecap="round" filter="url(#neonPinkGlow)" />

      
      <g filter="url(#neonCyanGlow)">
        
        <line x1="636" y1="652" x2="684" y2="700" stroke="#FF2A85" stroke-width="22" stroke-linecap="round" />
        <line x1="636" y1="652" x2="684" y2="700" stroke="#FBCFE8" stroke-width="3" stroke-linecap="round" opacity="0.75" />
        
        <circle cx="596" cy="612" r="56" fill="url(#cyberLensGrad)" stroke="url(#cyberLensRing)" stroke-width="16" />
        
        <path d="M 566 594 A 34 34 0 0 1 596 578" fill="none" stroke="#FFFFFF" stroke-width="5" stroke-linecap="round" opacity="0.8" />
      </g>
    </g>
  </g>
</svg>"""


# Alkalmazásikon betöltése a picview.icon/Assets/PicView.png fájlból.
def app_icon():
    """Alkalmazásikon betöltése a picview.icon csomag PNG-eszközéből."""
    icon_path = Path(__file__).with_name("picview.icon") / "Assets" / "PicView.png"
    return QIcon(str(icon_path))


# A példányok közötti kommunikációra használt helyi socket neve.
SERVER_NAME = "picview-open"


# Megnyitási kérés továbbítása a már futó példánynak (True, ha sikerült).
def forward_to_running(path):
    """Ha már fut egy PicView, átadja neki a megnyitandó útvonalat (True = átadva)."""
    sock = QLocalSocket()
    sock.connectToServer(SERVER_NAME)
    if not sock.waitForConnected(300):
        return False
    sock.write(path.encode("utf-8"))
    sock.waitForBytesWritten(1000)
    sock.disconnectFromServer()
    if sock.state() != QLocalSocket.UnconnectedState:
        sock.waitForDisconnected(500)
    return True


# Figyeli a más indítókból érkező megnyitási kéréseket helyi socketen.
class OpenServer(QObject):
    """Figyeli a más indítókból (parancssor) érkező megnyitási kéréseket."""

    # Helyi szerver és az újrapróbálkozó figyelő időzítő indítása.
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.srv = QLocalServer(self)
        self.srv.newConnection.connect(self.accept)
        self.timer = QTimer(self)             # ha a figyelő példány kilép, valamelyik másik átveszi
        self.timer.timeout.connect(self.listen)
        self.timer.start(3000)
        self.listen()

    # Figyelés indítása, ha még nincs figyelő példány (elavult socket törlésével).
    def listen(self):
        if self.srv.isListening():
            return
        probe = QLocalSocket()
        probe.connectToServer(SERVER_NAME)
        if probe.waitForConnected(100):           # van már figyelő példány
            probe.abort()
            return
        QLocalServer.removeServer(SERVER_NAME)    # elavult socket-fájl törlése
        self.srv.listen(SERVER_NAME)

    # Beérkező kapcsolatok fogadása és adatgyűjtés.
    def accept(self):
        while self.srv.hasPendingConnections():
            s = self.srv.nextPendingConnection()
            buf = bytearray()
            s.readyRead.connect(lambda s=s, b=buf: b.extend(s.readAll().data()))
            s.disconnected.connect(lambda s=s, b=buf: self.done(s, b))

    # A kapott útvonal feldolgozása és megnyitása a főablakban.
    def done(self, s, buf):
        buf.extend(s.readAll().data())
        s.deleteLater()
        path = bytes(buf).decode("utf-8", "ignore").strip()
        if path:
            self.win.open_path(path)


# QApplication macOS Finder „Megnyitás ezzel” (QFileOpenEvent) kezelésével.
class App(QApplication):
    """macOS: a Finderből „Megnyitás ezzel” kérések (QFileOpenEvent) a már futó példányhoz érkeznek."""

    # Főablak és várakozó megnyitási kérések tárolójának inicializálása.
    def __init__(self, argv):
        super().__init__(argv)
        self.win, self.pending = None, []

    # Finder fájlmegnyitási esemény kezelése (azonnal vagy indulás után).
    def event(self, e):
        if e.type() == QEvent.FileOpen:
            path = e.file() or e.url().toLocalFile()
            if path:
                self.win.open_path(path) if self.win else self.pending.append(path)
            return True
        return super().event(e)


# Belépési pont: argumentumok feldolgozása, egypéldányos működés, főablak indítása.
def main():
    sys.excepthook = show_error
    app = App(sys.argv)
    app.setApplicationName("PicView")
    new = "--new" in sys.argv[1:]
    args = [a for a in sys.argv[1:] if a != "--new"]
    arg = args[0] if args else ""
    if arg and not new and os.path.exists(arg) and forward_to_running(os.path.abspath(arg)):
        return                                        # a futó példány megjeleníti
    app.setWindowIcon(app_icon())
    dark(app)
    open_file = None
    if os.path.isfile(arg):
        open_file, start = os.path.abspath(arg), os.path.dirname(os.path.abspath(arg))
    elif os.path.isdir(arg):
        start = os.path.abspath(arg)
    else:
        start = cfg("start", "") or cfg("last", str(Path.home() / "Pictures"))
    w = Main(start, open_file)
    w.show()
    w.server = OpenServer(w)
    app.win = w
    for path in app.pending:                          # indulás közben érkezett Finder-kérések
        QTimer.singleShot(0, lambda pth=path: w.open_path(pth))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
