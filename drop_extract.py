#!/usr/bin/env python3
"""
Drop Extract - drop zips, rars, 7z and more into the window; they queue up
and extract one by one into the folder you pick. Uses 7-Zip in the background.

License: MIT
"""
import os
import re
import shutil
import subprocess
import sys

from PyQt6.QtCore import (
    Qt, QProcess, QSettings, QUrl, QTimer, QRectF, QPointF, QSize,
    QPropertyAnimation, QEasingCurve, pyqtProperty,
)
from PyQt6.QtGui import (
    QDesktopServices, QAction, QIcon, QColor, QPainter, QPen, QPainterPath,
    QFont, QFontMetrics, QPalette, QPixmap, QBrush,
)
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QLineEdit, QCheckBox, QProgressBar, QFileDialog, QInputDialog,
    QMessageBox, QMenu, QFrame, QScrollArea, QToolButton, QButtonGroup,
    QSizePolicy, QGraphicsDropShadowEffect,
)

APP_NAME = "Drop Extract"
APP_VERSION = "1.1.0"
SOCKET_NAME = "drop-extract-single-instance"

ARCHIVE_EXTS = (
    ".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".tbz2", ".xz",
    ".txz", ".zst", ".lzma", ".cab", ".iso", ".arj", ".lzh", ".wim", ".z",
    ".001", ".cpio", ".rpm", ".deb", ".jar", ".apk", ".dmg", ".vhd", ".img",
)

TAR_RE = re.compile(r"\.(tar\.(gz|bz2|xz|zst|lz|lzma|lz4|z)|tgz|tbz2?|txz|tzst)$", re.I)

OVERWRITE_MODES = [
    ("Overwrite", "-aoa", "Replace files that already exist"),
    ("Skip", "-aos", "Keep the existing files, don't extract those"),
    ("Keep both", "-aou", "Extract new copies with a _1, _2… suffix"),
]

STATUS_WAITING = "Waiting"
STATUS_RUNNING = "Extracting"
STATUS_DONE = "Done"
STATUS_FAILED = "Failed"
STATUS_CANCELLED = "Cancelled"
STATUS_SKIPPED = "Skipped"
FINISHED = (STATUS_DONE, STATUS_FAILED, STATUS_CANCELLED, STATUS_SKIPPED)


# ───────────────────────────── helpers ─────────────────────────────

def find_7z():
    for name in ("7z", "7zz", "7za"):
        path = shutil.which(name)
        if path:
            return path
    return None


def is_later_part(name):
    """True for the 2nd+ part of a split archive: we only queue the first part."""
    low = name.lower()
    m = re.search(r"\.part(\d+)\.rar$", low)            # x.part2.rar
    if m:
        return int(m.group(1)) > 1
    if re.search(r"\.(r|z)\d{2}$", low):                 # x.r00 / x.z01
        return True
    m = re.search(r"\.(\d{3})$", low)                     # x.7z.002
    if m:
        return int(m.group(1)) > 1
    return False


def is_archive(path):
    low = path.lower()
    if is_later_part(low):
        return False
    if low.endswith(".001"):
        return True
    return low.endswith(ARCHIVE_EXTS) or bool(TAR_RE.search(low))


def archive_stem(path):
    """Folder name for 'own folder per archive': strip archive/part suffixes."""
    name = os.path.basename(path)
    name = re.sub(r"\.part0*1\.rar$", "", name, flags=re.I)
    name = re.sub(r"\.(7z|zip|rar)\.001$", "", name, flags=re.I)
    name = TAR_RE.sub("", name)
    name = re.sub(r"\.[^.]+$", "", name)
    return name or "extracted"


def archive_kind(path):
    """Short label for the coloured badge: ZIP, RAR, 7Z, TAR…"""
    low = path.lower()
    if re.search(r"\.part\d+\.rar$", low) or low.endswith((".rar", ".rar.001")):
        return "RAR"
    if low.endswith((".7z", ".7z.001")):
        return "7Z"
    if low.endswith((".zip", ".zip.001", ".jar", ".apk")):
        return "ZIP"
    if TAR_RE.search(low) or low.endswith(".tar"):
        return "TAR"
    if low.endswith((".iso", ".img", ".dmg", ".vhd", ".wim")):
        return "ISO"
    ext = os.path.splitext(low)[1].lstrip(".").upper()
    return (ext or "ARC")[:3]


BADGE_COLORS = {
    "ZIP": "#3b82f6", "RAR": "#a855f7", "7Z": "#22c55e",
    "TAR": "#f97316", "ISO": "#64748b",
}


def human_size(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def pretty_path(p):
    home = os.path.expanduser("~")
    return "~" + p[len(home):] if p == home or p.startswith(home + os.sep) else p


# ───────────────────────────── theme ─────────────────────────────

class Theme:
    """Colours for dark/light, with the accent taken from the system (KDE accent colour)."""

    def __init__(self, app):
        pal = app.palette()
        self.dark = pal.color(QPalette.ColorRole.Window).lightness() < 128
        accent = pal.color(QPalette.ColorRole.Highlight)
        # Make sure the accent is readable on our backgrounds.
        h, s, l, _ = accent.getHslF()
        if self.dark and l < 0.55:
            accent = QColor.fromHslF(h, max(s, 0.55), 0.62)
        elif not self.dark and l > 0.55:
            accent = QColor.fromHslF(h, max(s, 0.55), 0.45)
        self.accent = accent.name()
        # Text on accent-coloured buttons: dark on light accents, white on dark ones.
        self.on_accent = "#16161c" if accent.lightnessF() > 0.6 else "#ffffff"
        if self.dark:
            self.bg, self.surface, self.surface2 = "#111116", "#1a1a22", "#23232d"
            self.border, self.text, self.muted = "#2c2c38", "#ececf2", "#8e8ea0"
        else:
            self.bg, self.surface, self.surface2 = "#f4f4f7", "#ffffff", "#eeeef3"
            self.border, self.text, self.muted = "#dddde6", "#1b1b22", "#6c6c7c"
        self.ok, self.err, self.warn = "#22c55e", "#ef4444", "#f59e0b"

    def tint(self, color, alpha):
        c = QColor(color)
        return f"rgba({c.red()},{c.green()},{c.blue()},{alpha})"

    def stylesheet(self):
        t = self
        return f"""
        QMainWindow, #root {{ background: {t.bg}; }}
        QWidget {{ color: {t.text}; font-size: 10pt; }}
        QLabel#title {{ font-size: 17pt; font-weight: 700; }}
        QLabel#subtitle, QLabel.muted {{ color: {t.muted}; }}
        QLabel#sectionTitle {{ color: {t.muted}; font-size: 8.5pt; font-weight: 700;
                               letter-spacing: 1px; }}
        QFrame#card {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 14px; }}
        QLineEdit {{ background: {t.surface2}; border: 1px solid {t.border}; border-radius: 9px;
                     padding: 7px 10px; selection-background-color: {t.accent}; }}
        QLineEdit:focus {{ border: 1px solid {t.accent}; }}
        QLineEdit:disabled {{ color: {t.muted}; }}
        QPushButton {{ background: {t.surface2}; border: 1px solid {t.border}; border-radius: 9px;
                       padding: 7px 14px; font-weight: 600; }}
        QPushButton:hover {{ border-color: {t.accent}; }}
        QPushButton:pressed {{ background: {t.tint(t.accent, 0.18)}; }}
        QPushButton:disabled {{ color: {t.muted}; border-color: {t.border}; }}
        QPushButton#primary {{ background: {t.accent}; color: {t.on_accent}; border: none; }}
        QPushButton#primary:hover {{ background: {QColor(t.accent).lighter(112).name()}; }}
        QPushButton#seg {{ border-radius: 0; padding: 6px 12px; font-weight: 500; }}
        QPushButton#seg:checked {{ background: {t.tint(t.accent, 0.22)}; border-color: {t.accent};
                                   color: {t.text}; font-weight: 700; }}
        QPushButton#segFirst {{ border-top-right-radius: 0; border-bottom-right-radius: 0; }}
        QToolButton {{ background: transparent; border: none; border-radius: 8px; padding: 5px; }}
        QToolButton:hover {{ background: {t.surface2}; }}
        QScrollArea {{ background: transparent; border: none; }}
        QScrollArea > QWidget > QWidget {{ background: transparent; }}
        QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px 2px; }}
        QScrollBar::handle:vertical {{ background: {t.border}; border-radius: 3px; min-height: 30px; }}
        QScrollBar::handle:vertical:hover {{ background: {t.muted}; }}
        QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page
            {{ background: none; height: 0; }}
        QFrame#row {{ background: {t.surface2}; border: 1px solid transparent; border-radius: 12px; }}
        QFrame#row:hover {{ border: 1px solid {t.border}; }}
        QFrame#row[active="true"] {{ border: 1px solid {t.accent};
                                     background: {t.tint(t.accent, 0.08)}; }}
        QProgressBar {{ background: {t.border}; border: none; border-radius: 3px;
                        max-height: 6px; min-height: 6px; }}
        QProgressBar::chunk {{ background: {t.accent}; border-radius: 3px; }}
        QProgressBar[state="done"]::chunk {{ background: {t.ok}; }}
        QProgressBar[state="failed"]::chunk {{ background: {t.err}; }}
        QProgressBar[state="off"]::chunk {{ background: {t.muted}; }}
        QMenu {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 10px; padding: 5px; }}
        QMenu::item {{ padding: 7px 18px 7px 12px; border-radius: 6px; }}
        QMenu::item:selected {{ background: {t.tint(t.accent, 0.22)}; }}
        QMenu::separator {{ height: 1px; background: {t.border}; margin: 4px 6px; }}
        QStatusBar {{ background: {t.bg}; color: {t.muted}; padding-left: 16px; }}
        QToolTip {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.border};
                    padding: 5px; border-radius: 6px; }}
        """


THEME = None  # set in main()


# ───────────────────────────── widgets ─────────────────────────────

class Toggle(QCheckBox):
    """A switch-style checkbox."""

    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pos = 0.0
        self.anim = QPropertyAnimation(self, b"knob", self)
        self.anim.setDuration(140)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)

    def _animate(self, on):
        self.anim.stop()
        self.anim.setEndValue(1.0 if on else 0.0)
        self.anim.start()

    def get_knob(self):
        return self._pos

    def set_knob(self, v):
        self._pos = v
        self.update()

    knob = pyqtProperty(float, get_knob, set_knob)

    def setChecked(self, on):
        super().setChecked(on)
        self._pos = 1.0 if on else 0.0

    def sizeHint(self):
        fm = QFontMetrics(self.font())
        return QSize(46 + fm.horizontalAdvance(self.text()) + 4, max(26, fm.height() + 6))

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        h = 20
        y = (self.height() - h) / 2
        track = QRectF(1, y, 36, h)
        off = QColor(THEME.border)
        on = QColor(THEME.accent)
        c = QColor(
            int(off.red() + (on.red() - off.red()) * self._pos),
            int(off.green() + (on.green() - off.green()) * self._pos),
            int(off.blue() + (on.blue() - off.blue()) * self._pos),
        )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(track, h / 2, h / 2)
        p.setBrush(QColor("white"))
        x = track.left() + 3 + (track.width() - h) * self._pos
        p.drawEllipse(QRectF(x, y + 3, h - 6, h - 6))
        p.setPen(QColor(THEME.text if self.isEnabled() else THEME.muted))
        p.drawText(self.rect().adjusted(46, 0, 0, 0),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())


class ElideLabel(QLabel):
    """QLabel that shortens long text with … instead of stretching the window."""

    def __init__(self, text="", mode=Qt.TextElideMode.ElideMiddle, parent=None):
        super().__init__(parent)
        self._full = text
        self._mode = mode
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def setText(self, text):
        self._full = text
        self.setToolTip(text)
        self._refresh()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._refresh()

    def _refresh(self):
        fm = QFontMetrics(self.font())
        super().setText(fm.elidedText(self._full, self._mode, max(10, self.width())))


class DropZone(QWidget):
    def __init__(self, on_files, parent=None):
        super().__init__(parent)
        self.on_files = on_files
        self.setAcceptDrops(True)
        self.setMinimumHeight(170)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hover = 0.0
        self._dragging = False
        self.anim = QPropertyAnimation(self, b"hover", self)
        self.anim.setDuration(160)
        self.setMouseTracking(True)

    def get_hover(self):
        return self._hover

    def set_hover(self, v):
        self._hover = v
        self.update()

    hover = pyqtProperty(float, get_hover, set_hover)

    def _fade(self, on):
        self.anim.stop()
        self.anim.setEndValue(1.0 if on else 0.0)
        self.anim.start()

    def enterEvent(self, e):
        self._fade(True)

    def leaveEvent(self, e):
        if not self._dragging:
            self._fade(False)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._dragging = True
            self._fade(True)

    def dragLeaveEvent(self, e):
        self._dragging = False
        self._fade(False)

    def dropEvent(self, e):
        self._dragging = False
        self._fade(False)
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        self.on_files(paths)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        files, _ = QFileDialog.getOpenFileNames(
            self, "Choose archives", os.path.expanduser("~"),
            "Archives (*.zip *.rar *.7z *.tar *.gz *.tgz *.bz2 *.xz *.zst *.iso *.001 *.cab);;All files (*)",
        )
        if files:
            self.on_files(files)

    def paintEvent(self, _e):
        t = THEME
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        acc = QColor(t.accent)

        fill = QColor(acc)
        fill.setAlphaF(0.04 + 0.10 * self._hover)
        p.setBrush(fill)
        border = QColor(t.border)
        mix = QColor(
            int(border.red() + (acc.red() - border.red()) * self._hover),
            int(border.green() + (acc.green() - border.green()) * self._hover),
            int(border.blue() + (acc.blue() - border.blue()) * self._hover),
        )
        pen = QPen(mix, 2, Qt.PenStyle.CustomDashLine)
        pen.setDashPattern([5, 4])
        p.setPen(pen)
        p.drawRoundedRect(r, 18, 18)

        # Icon: tinted circle with a "download into tray" glyph.
        cx, cy = r.center().x(), r.center().y() - 26
        rad = 30 + 3 * self._hover
        circ = QColor(acc)
        circ.setAlphaF(0.16 + 0.10 * self._hover)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(circ)
        p.drawEllipse(QPointF(cx, cy), rad, rad)
        ipen = QPen(acc, 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin)
        p.setPen(ipen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        lift = -3 * self._hover
        p.drawLine(QPointF(cx, cy - 13 + lift), QPointF(cx, cy + 4 + lift))
        arrow = QPainterPath()
        arrow.moveTo(cx - 7, cy - 3 + lift)
        arrow.lineTo(cx, cy + 4 + lift)
        arrow.lineTo(cx + 7, cy - 3 + lift)
        p.drawPath(arrow)
        tray = QPainterPath()
        tray.moveTo(cx - 13, cy + 3)
        tray.lineTo(cx - 13, cy + 12)
        tray.lineTo(cx + 13, cy + 12)
        tray.lineTo(cx + 13, cy + 3)
        p.drawPath(tray)

        # Text
        f = QFont(self.font())
        f.setPointSizeF(f.pointSizeF() * 1.35)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(t.text))
        title = "Release to add to the queue" if self._dragging else "Drop archives here"
        p.drawText(QRectF(r.left(), cy + rad + 10, r.width(), 28),
                   Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, title)
        f2 = QFont(self.font())
        p.setFont(f2)
        p.setPen(QColor(t.muted))
        p.drawText(QRectF(r.left(), cy + rad + 38, r.width(), 22),
                   Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                   "ZIP · RAR · 7Z · TAR · ISO and more — or click to browse")


class Badge(QLabel):
    def __init__(self, kind, parent=None):
        super().__init__(kind, parent)
        color = BADGE_COLORS.get(kind, "#64748b")
        self.setFixedSize(46, 46)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        c = QColor(color)
        self.setStyleSheet(
            f"background: rgba({c.red()},{c.green()},{c.blue()},0.18); color: {color};"
            f"border-radius: 12px; font-weight: 800; font-size: 9.5pt;"
        )


class Chip(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def set(self, text, color):
        c = QColor(color)
        self.setText(text)
        self.setStyleSheet(
            f"background: rgba({c.red()},{c.green()},{c.blue()},0.16); color: {color};"
            f"border-radius: 9px; padding: 3px 10px; font-weight: 700; font-size: 8.5pt;"
        )


class QueueRow(QFrame):
    """One archive in the queue."""

    def __init__(self, job, window):
        super().__init__()
        self.job = job
        self.window = window
        self.setObjectName("row")
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos: window.row_menu(job, self.mapToGlobal(pos)))

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 10, 10, 10)
        lay.setSpacing(12)
        lay.addWidget(Badge(archive_kind(job.archive)))

        mid = QVBoxLayout()
        mid.setSpacing(3)
        self.name = ElideLabel(os.path.basename(job.archive), Qt.TextElideMode.ElideMiddle)
        f = self.name.font()
        f.setBold(True)
        self.name.setFont(f)
        self.detail = ElideLabel("", Qt.TextElideMode.ElideMiddle)
        self.detail.setProperty("class", "muted")
        self.detail.setStyleSheet(f"color: {THEME.muted}; font-size: 9pt;")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 100)
        mid.addWidget(self.name)
        mid.addWidget(self.detail)
        mid.addSpacing(2)
        mid.addWidget(self.bar)
        lay.addLayout(mid, 1)

        right = QVBoxLayout()
        right.setSpacing(4)
        self.chip = Chip()
        self.pct = QLabel("")
        self.pct.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.pct.setStyleSheet(f"color: {THEME.muted}; font-size: 9pt;")
        right.addWidget(self.chip, 0, Qt.AlignmentFlag.AlignRight)
        right.addWidget(self.pct, 0, Qt.AlignmentFlag.AlignRight)
        lay.addLayout(right)

        self.folder_btn = QToolButton()
        self.folder_btn.setIcon(QIcon.fromTheme("folder-open"))
        self.folder_btn.setToolTip("Open extraction folder")
        self.folder_btn.clicked.connect(lambda: window.open_dest(job))
        self.more_btn = QToolButton()
        self.more_btn.setText("⋯")
        self.more_btn.setStyleSheet("font-size: 14pt; font-weight: 700;")
        self.more_btn.setToolTip("More actions")
        self.more_btn.clicked.connect(
            lambda: window.row_menu(job, self.more_btn.mapToGlobal(self.more_btn.rect().bottomLeft())))
        lay.addWidget(self.folder_btn)
        lay.addWidget(self.more_btn)

        try:
            self.size = human_size(os.path.getsize(job.archive))
        except OSError:
            self.size = "?"
        self.refresh_dest()

    def refresh_dest(self):
        self.detail.setText(f"{self.size}  →  {pretty_path(self.job.dest)}")

    def mouseDoubleClickEvent(self, e):
        self.window.open_dest(self.job)

    def _bar_state(self, state):
        self.bar.setProperty("state", state)
        self.bar.style().unpolish(self.bar)
        self.bar.style().polish(self.bar)

    def _active(self, on):
        self.setProperty("active", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def update_status(self, status, pct=None, note=""):
        t = THEME
        if pct is not None:
            self.bar.setValue(pct)
        self._active(status == STATUS_RUNNING)
        self.folder_btn.setVisible(status == STATUS_DONE)
        if status == STATUS_RUNNING:
            self.chip.set("Extracting", t.accent)
            self._bar_state("run")
            self.pct.setText(f"{self.bar.value()}%" if self.bar.maximum() else "working…")
        elif status == STATUS_WAITING:
            self.chip.set("Waiting", t.muted)
            self._bar_state("off")
            self.pct.setText("queued")
        elif status == STATUS_DONE:
            self.chip.set("Done", t.ok)
            self._bar_state("done")
            self.bar.setRange(0, 100)
            self.bar.setValue(100)
            self.pct.setText("double-click to open")
        elif status == STATUS_FAILED:
            self.chip.set("Failed", t.err)
            self._bar_state("failed")
            self.pct.setText("see ⋯ for why")
        else:
            self.chip.set(status, t.warn)
            self._bar_state("off")
            self.pct.setText(note or "")
        self.chip.setToolTip(note)


class StatPill(QLabel):
    def __init__(self, color, parent=None):
        super().__init__(parent)
        self.color = color

    def set(self, n, label):
        c = QColor(self.color)
        self.setText(f"<b>{n}</b>&nbsp;{label}")
        self.setStyleSheet(
            f"background: rgba({c.red()},{c.green()},{c.blue()},0.14); color: {self.color};"
            f"border-radius: 10px; padding: 4px 11px; font-size: 9pt;"
        )


# ───────────────────────────── model ─────────────────────────────

class Job:
    def __init__(self, archive, dest_root, per_folder):
        self.archive = archive
        self.dest_root = dest_root
        self.per_folder = per_folder
        self.status = STATUS_WAITING
        self.password = None
        self.error = ""
        self.row = None

    @property
    def dest(self):
        root = self.dest_root or os.path.dirname(self.archive)
        return os.path.join(root, archive_stem(self.archive)) if self.per_folder else root


# ───────────────────────────── main window ─────────────────────────────

class MainWindow(QMainWindow):
    def __init__(self, sevenzip):
        super().__init__()
        self.sevenzip = sevenzip
        self.settings = QSettings("drop-extract", "drop-extract")
        self.jobs = []
        self.current = None
        self.proc = None
        self.paused = False
        self.out_buf = ""
        self.err_buf = ""
        self.before = None

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon.fromTheme("ark", QIcon.fromTheme("package-x-generic")))
        self.resize(820, 760)
        self.setMinimumSize(560, 560)

        central = QWidget()
        central.setObjectName("root")
        root = QVBoxLayout(central)
        root.setContentsMargins(22, 18, 22, 12)
        root.setSpacing(14)

        # Header
        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(0)
        title = QLabel(APP_NAME)
        title.setObjectName("title")
        sub = QLabel("Drop archives in. They extract one by one.")
        sub.setObjectName("subtitle")
        titles.addWidget(title)
        titles.addWidget(sub)
        head.addLayout(titles)
        head.addStretch(1)
        self.pill_wait = StatPill(THEME.muted)
        self.pill_done = StatPill(THEME.ok)
        self.pill_fail = StatPill(THEME.err)
        for pill in (self.pill_wait, self.pill_done, self.pill_fail):
            head.addWidget(pill, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(head)

        self.drop = DropZone(self.add_paths)
        root.addWidget(self.drop)

        # Settings card
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(10)
        lbl = QLabel("EXTRACT TO")
        lbl.setObjectName("sectionTitle")
        cl.addWidget(lbl)
        dest_row = QHBoxLayout()
        self.dest_edit = QLineEdit(self.settings.value("dest", os.path.expanduser("~/Downloads")))
        self.dest_edit.setPlaceholderText("Folder to extract into")
        self.dest_edit.addAction(QIcon.fromTheme("folder"), QLineEdit.ActionPosition.LeadingPosition)
        dest_row.addWidget(self.dest_edit, 1)
        browse = QPushButton("Browse…")
        browse.setObjectName("primary")
        browse.setCursor(Qt.CursorShape.PointingHandCursor)
        browse.clicked.connect(self.pick_dest)
        dest_row.addWidget(browse)
        cl.addLayout(dest_row)

        opt_row = QHBoxLayout()
        opt_row.setSpacing(18)
        self.same_folder = Toggle("Next to the archive")
        self.same_folder.setChecked(self.settings.value("same_folder", False, type=bool))
        self.same_folder.toggled.connect(self._sync_dest_enabled)
        self.per_folder = Toggle("Own folder each")
        self.per_folder.setChecked(self.settings.value("per_folder", True, type=bool))
        self.delete_after = Toggle("Delete when done")
        self.delete_after.setToolTip("Moves the archive (and all its parts) to the trash after a successful extract")
        self.delete_after.setChecked(self.settings.value("delete_after", False, type=bool))
        for w in (self.same_folder, self.per_folder, self.delete_after):
            opt_row.addWidget(w)
        opt_row.addStretch(1)
        cl.addLayout(opt_row)

        ow_row = QHBoxLayout()
        ow_row.setSpacing(0)
        ow_lbl = QLabel("If a file already exists")
        ow_lbl.setStyleSheet(f"color: {THEME.muted};")
        ow_row.addWidget(ow_lbl)
        ow_row.addSpacing(12)
        self.ow_group = QButtonGroup(self)
        saved = self.settings.value("overwrite", 0, type=int)
        for i, (label, _flag, tip) in enumerate(OVERWRITE_MODES):
            b = QPushButton(label)
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            radius = "9px"
            if i == 0:
                b.setStyleSheet(f"border-top-left-radius:{radius}; border-bottom-left-radius:{radius};")
            elif i == len(OVERWRITE_MODES) - 1:
                b.setStyleSheet(f"border-top-right-radius:{radius}; border-bottom-right-radius:{radius};")
            self.ow_group.addButton(b, i)
            ow_row.addWidget(b)
            if i == saved:
                b.setChecked(True)
        self.ow_group.idClicked.connect(lambda _i: self.save_settings())
        ow_row.addStretch(1)
        cl.addLayout(ow_row)
        root.addWidget(card)
        self._sync_dest_enabled()

        # Queue header
        qh = QHBoxLayout()
        ql = QLabel("QUEUE")
        ql.setObjectName("sectionTitle")
        qh.addWidget(ql)
        qh.addStretch(1)
        self.pause_btn = QPushButton()
        self.pause_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pause_btn.clicked.connect(self.toggle_pause)
        self.cancel_btn = QPushButton(QIcon.fromTheme("process-stop"), "Cancel current")
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.clicked.connect(self.cancel_current)
        self.clear_btn = QPushButton(QIcon.fromTheme("edit-clear-history"), "Clear finished")
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.clicked.connect(self.clear_finished)
        for b in (self.pause_btn, self.cancel_btn, self.clear_btn):
            qh.addWidget(b)
        root.addLayout(qh)

        # Queue list
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        self.list_lay = QVBoxLayout(holder)
        self.list_lay.setContentsMargins(0, 0, 4, 0)
        self.list_lay.setSpacing(8)
        self.empty = QLabel("Nothing queued yet.\nArchives you drop will show up here.")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setStyleSheet(f"color: {THEME.muted}; padding: 28px;")
        self.list_lay.addWidget(self.empty)
        self.list_lay.addStretch(1)
        self.scroll.setWidget(holder)
        root.addWidget(self.scroll, 1)

        self.setCentralWidget(central)
        self.statusBar().showMessage(f"Ready · 7-Zip: {self.sevenzip}")
        self.update_ui()

    # ---------- settings ----------
    def _sync_dest_enabled(self):
        self.dest_edit.setEnabled(not self.same_folder.isChecked())

    def overwrite_flag(self):
        return OVERWRITE_MODES[max(0, self.ow_group.checkedId())][1]

    def pick_dest(self):
        d = QFileDialog.getExistingDirectory(self, "Extract to", self.dest_edit.text())
        if d:
            self.dest_edit.setText(d)
            self.same_folder.setChecked(False)
            self.save_settings()

    def save_settings(self):
        s = self.settings
        s.setValue("dest", self.dest_edit.text())
        s.setValue("same_folder", self.same_folder.isChecked())
        s.setValue("per_folder", self.per_folder.isChecked())
        s.setValue("delete_after", self.delete_after.isChecked())
        s.setValue("overwrite", max(0, self.ow_group.checkedId()))

    # ---------- queue ----------
    def add_paths(self, paths):
        found = []
        for p in paths:
            if os.path.isdir(p):
                for dirpath, _dirs, files in os.walk(p):
                    found += [os.path.join(dirpath, f) for f in sorted(files) if is_archive(f)]
            elif os.path.isfile(p) and is_archive(p):
                found.append(p)
        queued = {j.archive for j in self.jobs if j.status in (STATUS_WAITING, STATUS_RUNNING)}
        dest_root = None if self.same_folder.isChecked() else self.dest_edit.text().strip()
        if dest_root:
            dest_root = os.path.expanduser(dest_root)
        added = 0
        for path in found:
            path = os.path.abspath(path)
            if path in queued:
                continue
            job = Job(path, dest_root, self.per_folder.isChecked())
            job.row = QueueRow(job, self)
            self.list_lay.insertWidget(self.list_lay.count() - 1, job.row)
            self.jobs.append(job)
            self.set_status(job, STATUS_WAITING, 0)
            queued.add(path)
            added += 1
        if added:
            self.statusBar().showMessage(f"Added {added} archive(s) to the queue", 5000)
        elif paths:
            self.statusBar().showMessage(
                "Nothing added: not an archive, a later part of a split archive, or already queued", 6000)
        self.save_settings()
        self.update_ui()
        self.start_next()

    def set_status(self, job, status, pct=None):
        job.status = status
        job.row.update_status(status, pct, job.error)
        self.update_ui()

    def update_ui(self):
        waiting = sum(j.status == STATUS_WAITING for j in self.jobs)
        done = sum(j.status == STATUS_DONE for j in self.jobs)
        failed = sum(j.status == STATUS_FAILED for j in self.jobs)
        running = 1 if self.current else 0
        self.pill_wait.set(waiting + running, "in queue")
        self.pill_done.set(done, "done")
        self.pill_fail.set(failed, "failed")
        self.pill_fail.setVisible(failed > 0)
        self.empty.setVisible(not self.jobs)
        self.cancel_btn.setEnabled(self.current is not None)
        self.clear_btn.setEnabled(any(j.status in FINISHED for j in self.jobs))
        if self.paused:
            self.pause_btn.setText("Resume")
            self.pause_btn.setIcon(QIcon.fromTheme("media-playback-start"))
        else:
            self.pause_btn.setText("Pause")
            self.pause_btn.setIcon(QIcon.fromTheme("media-playback-pause"))
        if self.current:
            self.setWindowTitle(f"{self.current.row.bar.value()}% · {APP_NAME}")
        else:
            self.setWindowTitle(APP_NAME + (" (paused)" if self.paused else ""))

    def toggle_pause(self):
        self.paused = not self.paused
        self.update_ui()
        if not self.paused:
            self.start_next()

    def _remove_row(self, job):
        self.list_lay.removeWidget(job.row)
        job.row.deleteLater()
        self.jobs.remove(job)

    def clear_finished(self):
        for j in [j for j in self.jobs if j.status in FINISHED]:
            self._remove_row(j)
        self.update_ui()

    # ---------- extraction ----------
    def start_next(self):
        if self.current or self.paused:
            return
        job = next((j for j in self.jobs if j.status == STATUS_WAITING), None)
        if not job:
            if self.jobs:
                done = sum(j.status == STATUS_DONE for j in self.jobs)
                self.statusBar().showMessage(f"Queue finished · {done} extracted")
            return
        if not os.path.exists(job.archive):
            job.error = "The file no longer exists"
            self.set_status(job, STATUS_FAILED)
            QTimer.singleShot(0, self.start_next)
            return
        try:
            os.makedirs(job.dest, exist_ok=True)
        except OSError as e:
            job.error = f"Can't create the folder: {e.strerror}"
            self.set_status(job, STATUS_FAILED)
            QTimer.singleShot(0, self.start_next)
            return

        self.current = job
        job.error = ""
        self.out_buf = self.err_buf = ""
        self.set_status(job, STATUS_RUNNING, 0)
        QTimer.singleShot(50, lambda: self.scroll.ensureWidgetVisible(job.row))

        mode = self.overwrite_flag()
        self.proc = QProcess(self)
        self.proc.readyReadStandardOutput.connect(self._on_stdout)
        self.proc.readyReadStandardError.connect(self._on_stderr)
        self.proc.finished.connect(self._on_finished)
        self.proc.errorOccurred.connect(self._on_proc_error)
        self.statusBar().showMessage(f"Extracting {os.path.basename(job.archive)} → {pretty_path(job.dest)}")

        if TAR_RE.search(job.archive) and shutil.which("tar"):
            # Compressed tarballs: tar unpacks both layers at once (7z would leave a .tar behind).
            tar_mode = {"-aoa": [], "-aos": ["--skip-old-files"], "-aou": ["--backup=numbered"]}[mode]
            job.row.bar.setRange(0, 0)   # tar reports no percentage: busy animation
            job.row.update_status(STATUS_RUNNING)
            self.proc.start("tar", ["-xf", job.archive, "-C", job.dest, *tar_mode])
            self.proc.closeWriteChannel()
            return

        # Encrypted? Ask for the password before extracting, so no broken files get written.
        if job.password is None and self._is_encrypted(job.archive):
            if not self._ask_password(job, wrong=False):
                self.proc = None
                self.current = None
                job.error = "No password given"
                self.set_status(job, STATUS_SKIPPED)
                QTimer.singleShot(0, self.start_next)
                return
            job.row.update_status(STATUS_RUNNING, 0)
        # Remember what's already in the folder so a wrong-password attempt can be cleaned up.
        self.before = self._snapshot(job.dest) if job.password else None

        # Always pass -p so 7z never sits waiting for a password on stdin.
        pw = job.password if job.password is not None else ""
        args = ["x", "-bsp1", "-bso0", "-bb0", "-y", mode,
                f"-p{pw}", f"-o{job.dest}", "--", job.archive]
        self.proc.start(self.sevenzip, args)
        self.proc.closeWriteChannel()

    def _on_stdout(self):
        data = bytes(self.proc.readAllStandardOutput()).decode(errors="replace")
        self.out_buf = (self.out_buf + data)[-20000:]
        m = re.findall(r"(\d{1,3})%", data)
        if m and self.current:
            pct = min(100, int(m[-1]))
            self.current.row.bar.setValue(pct)
            self.current.row.pct.setText(f"{pct}%")
            self.update_ui()

    def _on_stderr(self):
        self.err_buf = (self.err_buf + bytes(self.proc.readAllStandardError()).decode(errors="replace"))[-20000:]

    def _on_proc_error(self, err):
        if err == QProcess.ProcessError.FailedToStart and self.current:
            job = self.current
            self.current = None
            job.error = "Couldn't start 7-Zip"
            self.set_status(job, STATUS_FAILED)
            self.start_next()

    def _on_finished(self, code, _status):
        job = self.current
        if job is None:
            return
        self.current = None
        self.proc = None
        job.row.bar.setRange(0, 100)
        err_text = (self.err_buf + self.out_buf).strip()

        if job.status == STATUS_CANCELLED:
            pass
        elif code == 0:
            self.set_status(job, STATUS_DONE, 100)
            if self.delete_after.isChecked():
                self._delete_archive(job.archive)
        elif self._needs_password(err_text):
            self._cleanup_new(job.dest, self.before)
            if self._ask_password(job, wrong=job.password is not None):
                self.set_status(job, STATUS_WAITING, 0)
                self.jobs.remove(job)
                self.jobs.insert(0, job)
            else:
                job.error = "No password given"
                self.set_status(job, STATUS_SKIPPED)
        else:
            job.error = self._summarize_error(err_text, code)
            self.set_status(job, STATUS_FAILED)
            self.statusBar().showMessage(f"Failed: {os.path.basename(job.archive)} · {job.error}", 8000)

        self.update_ui()
        self.start_next()

    def _ask_password(self, job, wrong):
        text, ok = QInputDialog.getText(
            self, "Password needed",
            f"{os.path.basename(job.archive)} is password protected.\n\n"
            + ("That password was wrong. Try again:" if wrong else "Enter the password:"),
            QLineEdit.EchoMode.Password,
        )
        if ok and text:
            job.password = text
            return True
        return False

    def _is_encrypted(self, archive):
        try:
            r = subprocess.run([self.sevenzip, "l", "-slt", "-p", "--", archive],
                               capture_output=True, text=True, errors="replace",
                               timeout=60, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            return False
        out = r.stdout + r.stderr
        return "Encrypted = +" in out or "encrypted archive" in out.lower()

    @staticmethod
    def _snapshot(folder):
        found = set()
        for dirpath, dirs, files in os.walk(folder):
            for n in dirs + files:
                found.add(os.path.join(dirpath, n))
        return found

    def _cleanup_new(self, folder, before):
        """Remove files a failed (wrong password) run left behind."""
        if before is None:
            return
        new = self._snapshot(folder) - before
        for path in sorted(new, key=len, reverse=True):
            try:
                if os.path.isdir(path) and not os.path.islink(path):
                    os.rmdir(path)
                else:
                    os.remove(path)
            except OSError:
                pass

    @staticmethod
    def _needs_password(text):
        t = text.lower()
        return ("wrong password" in t or "can not open encrypted archive" in t
                or "cannot open encrypted archive" in t or "enter password" in t)

    @staticmethod
    def _summarize_error(text, code):
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        for key in ("Can not open", "Cannot open", "Unexpected end", "Data Error",
                    "CRC Failed", "Missing volume", "No space", "Headers Error",
                    "Permission denied", "ERROR:", "Error"):
            for l in lines:
                if key.lower() in l.lower():
                    return l
        return lines[-1] if lines else f"7-Zip exit code {code}"

    def _delete_archive(self, path):
        """Move the archive (and, for split archives, its other parts) to the trash."""
        targets = [path]
        d, name = os.path.split(path)
        try:
            siblings = os.listdir(d)
        except OSError:
            siblings = []
        pats = []
        m = re.match(r"(.*)\.part0*1\.rar$", name, re.I)
        m2 = re.match(r"(.*)\.(7z|zip|rar)\.001$", name, re.I)
        if m:
            pats.append(re.escape(m.group(1)) + r"\.part\d+\.rar$")
        elif m2:
            pats.append(re.escape(m2.group(1) + "." + m2.group(2)) + r"\.\d{3}$")
        elif name.lower().endswith(".rar"):
            pats.append(re.escape(name[:-4]) + r"\.r\d{2}$")
        elif name.lower().endswith(".zip"):
            pats.append(re.escape(name[:-4]) + r"\.z\d{2}$")
        for pat in pats:
            rx = re.compile(pat, re.I)
            targets += [os.path.join(d, s) for s in siblings if rx.match(s)]
        for t in set(targets):
            if shutil.which("gio") and subprocess.run(["gio", "trash", t], capture_output=True).returncode == 0:
                continue
            if shutil.which("kioclient6") and subprocess.run(
                    ["kioclient6", "move", t, "trash:/"], capture_output=True).returncode == 0:
                continue
            try:
                os.remove(t)
            except OSError:
                pass

    def cancel_current(self):
        if self.current and self.proc:
            self.current.error = "Cancelled by you"
            self.set_status(self.current, STATUS_CANCELLED)
            self.proc.kill()

    # ---------- per-row actions ----------
    def row_menu(self, job, global_pos):
        menu = QMenu(self)
        a = menu.addAction(QIcon.fromTheme("folder-open"), "Open extraction folder")
        a.triggered.connect(lambda: self.open_dest(job))
        a.setEnabled(os.path.isdir(job.dest))
        a = menu.addAction(QIcon.fromTheme("document-open-folder"), "Show archive in its folder")
        a.triggered.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(job.archive))))
        if job.status == STATUS_WAITING:
            menu.addSeparator()
            menu.addAction(QIcon.fromTheme("folder"), "Change destination…").triggered.connect(
                lambda: self.change_dest(job))
            menu.addAction(QIcon.fromTheme("go-top"), "Extract next").triggered.connect(
                lambda: self.move_to_front(job))
        if job.status in (STATUS_FAILED, STATUS_CANCELLED, STATUS_SKIPPED):
            menu.addSeparator()
            menu.addAction(QIcon.fromTheme("view-refresh"), "Retry").triggered.connect(
                lambda: self.retry(job))
            if job.error:
                menu.addAction(QIcon.fromTheme("help-about"), "Why did it fail?").triggered.connect(
                    lambda: QMessageBox.information(self, "What went wrong", job.error))
        if job.status != STATUS_RUNNING:
            menu.addSeparator()
            menu.addAction(QIcon.fromTheme("list-remove"), "Remove from queue").triggered.connect(
                lambda: (self._remove_row(job), self.update_ui()))
        else:
            menu.addSeparator()
            menu.addAction(QIcon.fromTheme("process-stop"), "Cancel").triggered.connect(self.cancel_current)
        menu.exec(global_pos)

    def open_dest(self, job):
        if job and os.path.isdir(job.dest):
            QDesktopServices.openUrl(QUrl.fromLocalFile(job.dest))

    def change_dest(self, job):
        d = QFileDialog.getExistingDirectory(self, "Extract to", job.dest_root or "")
        if d:
            job.dest_root = d
            job.row.refresh_dest()

    def move_to_front(self, job):
        self.jobs.remove(job)
        self.jobs.insert(0, job)
        self.list_lay.removeWidget(job.row)
        idx = 0
        if self.current:
            idx = self.list_lay.indexOf(self.current.row) + 1
        else:
            # first waiting row position
            for i in range(self.list_lay.count()):
                w = self.list_lay.itemAt(i).widget()
                if isinstance(w, QueueRow) and w.job.status == STATUS_WAITING:
                    idx = i
                    break
        self.list_lay.insertWidget(idx, job.row)

    def retry(self, job):
        job.error = ""
        self.set_status(job, STATUS_WAITING, 0)
        self.start_next()

    def closeEvent(self, e):
        busy = self.current or any(j.status == STATUS_WAITING for j in self.jobs)
        if busy:
            r = QMessageBox.question(self, "Quit?", "Archives are still extracting. Quit anyway?")
            if r != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
            if self.proc:
                self.current.status = STATUS_CANCELLED
                self.proc.kill()
                self.proc.waitForFinished(2000)
        self.save_settings()
        e.accept()


# ───────────────────────────── entry point ─────────────────────────────

def main():
    global THEME
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setDesktopFileName("drop-extract")
    files = [os.path.abspath(a) for a in sys.argv[1:] if not a.startswith("-")]

    # Single instance: if already open, hand the files to it and exit.
    sock = QLocalSocket()
    sock.connectToServer(SOCKET_NAME)
    if sock.waitForConnected(300):
        sock.write("\n".join(files).encode() + b"\n\0")
        sock.flush()
        sock.waitForBytesWritten(1000)
        sock.disconnectFromServer()
        return 0

    THEME = Theme(app)
    app.setStyle("Fusion")
    app.setStyleSheet(THEME.stylesheet())

    sevenzip = find_7z()
    if not sevenzip:
        QMessageBox.critical(None, APP_NAME,
                             "7-Zip isn't installed.\n\nOn Arch:  sudo pacman -S 7zip\n"
                             "On Debian/Ubuntu:  sudo apt install 7zip\n"
                             "On Fedora:  sudo dnf install 7zip")
        return 1

    win = MainWindow(sevenzip)

    QLocalServer.removeServer(SOCKET_NAME)
    server = QLocalServer()
    server.listen(SOCKET_NAME)

    def on_conn():
        c = server.nextPendingConnection()
        buf = bytearray()

        def read():
            buf.extend(bytes(c.readAll()))
            if buf.endswith(b"\0"):
                paths = [p for p in buf[:-1].decode().splitlines() if p]
                if paths:
                    win.add_paths(paths)
                win.showNormal()
                win.raise_()
                win.activateWindow()
        c.readyRead.connect(read)
    server.newConnection.connect(on_conn)

    win.show()
    if files:
        QTimer.singleShot(0, lambda: win.add_paths(files))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
