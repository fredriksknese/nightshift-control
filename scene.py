"""The night skyline behind the header. One cyan window is lit per running job."""
import math
import random
import zlib

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QColor, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QRadialGradient)
from PySide6.QtWidgets import QToolTip, QWidget

SODIUM, SCREEN, ROSE = "#ffb547", "#74f4ff", "#ff5c8a"
HEIGHT = 210
WORLD = 2700                 # the city is generated once this wide, then cropped
WIN_W, WIN_H, STEP_X, STEP_Y = 6, 8, 13, 16
MOON_R, MOON_Y, MOON_RIGHT = 52, 72, 120


class NightScene(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(HEIGHT)
        self._running = []
        self._agents = []        # (QRectF, job name)
        self._moon = 0.0
        self._cache = None
        self._windows = []       # (QRectF, building, row, col)
        self._antennas = []
        self._tick = 0

        rnd = random.Random(2100)
        self._stars = [(rnd.uniform(0, WORLD), rnd.uniform(0, 175), rnd.uniform(.4, 1.0),
                        rnd.randint(50, 190)) for _ in range(330)]
        self._twinklers = [(rnd.uniform(0, WORLD), rnd.uniform(4, 130), rnd.randrange(5))
                           for _ in range(36)]
        self._back = self._city(rnd, 60, 120)
        self._front = self._city(rnd, 52, 118)

        self._timer = QTimer(self, interval=1000)
        self._timer.timeout.connect(self._on_tick)

    @staticmethod
    def _city(rnd, lo, hi):
        """(x, width, relative height, has antenna) from left to right."""
        out, x = [], -20.0
        while x < WORLD:
            w = rnd.randint(lo, hi)
            out.append((x, w, rnd.random(), rnd.random() < .22))
            x += w + rnd.choice((2, 5, 9))
        return out

    # --- API

    def set_running(self, names):
        names = sorted(set(names))
        if names != self._running:
            self._running = names
            self._place_agents()
            self.update()

    def set_moon(self, fraction):
        fraction = min(1.0, max(0.0, float(fraction)))
        if abs(fraction - self._moon) > .002:
            self._moon = fraction
            self._cache = None
            self.update()

    # --- layout

    def _moon_x(self):
        return self.width() - MOON_RIGHT

    def _height(self, x, w, r):
        """Low behind the headline, taller to the right, low again under the moon."""
        t = min(1.0, max(0.0, ((x + w / 2) / max(1, self.width()) - .52) / .2))
        t = t * t * (3 - 2 * t)
        cap = 58 + 52 * t
        if x + w > self._moon_x() - MOON_R - 14 and x < self._moon_x() + MOON_R + 14:
            cap = min(cap, 74)
        return round(cap * (.5 + .5 * r))

    def _layout(self):
        self._windows, self._antennas = [], []
        for i, (x, w, r, antenna) in enumerate(self._front):
            if x > self.width():
                break
            h = self._height(x, w, r)
            cols = (w - 14) // STEP_X
            left = x + (w - (cols * STEP_X - (STEP_X - WIN_W))) / 2
            # Rows count up from the ground so windows stay put if the roof moves.
            for row in range((h - 10) // STEP_Y):
                for col in range(cols):
                    rect = QRectF(left + col * STEP_X, HEIGHT - 16 - row * STEP_Y, WIN_W, WIN_H)
                    self._windows.append((rect, i, row, col))
            under_moon = abs(x + w / 2 - self._moon_x()) < MOON_R + w / 2
            if antenna and not under_moon:
                self._antennas.append(QPointF(round(x + w * .4), HEIGHT - h - 13))
        self._place_agents()

    def _place_agents(self):
        """Each job keeps its window: the visible one that hashes lowest with its name."""
        self._agents = []
        spots = [s for s in self._windows
                 if self.width() * .5 < s[0].left() < self.width() - 12]
        for name in self._running:
            if not spots:
                break
            best = min(spots, key=lambda s: zlib.crc32(f"{name}/{s[1]}/{s[2]}/{s[3]}".encode()))
            spots.remove(best)
            self._agents.append((best[0], name))

    # --- events

    def resizeEvent(self, event):
        self._cache = None
        self._layout()
        super().resizeEvent(event)

    def showEvent(self, event):
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            for rect, name in self._agents:
                if rect.adjusted(-7, -7, 7, 7).contains(QPointF(event.pos())):
                    QToolTip.showText(event.globalPos(), f"{name} is running", self)
                    return True
            QToolTip.hideText()
            event.ignore()
            return True
        return super().event(event)

    def _on_tick(self):
        self._tick += 1
        self.update()

    # --- painting

    def _lamp_on(self, building, row, col):
        seed = zlib.crc32(f"lamp/{building}/{row}/{col}".encode())
        if seed % 100 >= 9:
            return False
        # Now and then somebody switches a lamp off for a while.
        return (self._tick + seed // 100) % 97 > 14

    @staticmethod
    def _glow(p, center, radius, color, alpha):
        g = QRadialGradient(center, radius)
        c = QColor(color)
        c.setAlpha(alpha)
        g.setColorAt(0, c)
        c.setAlpha(0)
        g.setColorAt(1, c)
        p.fillRect(QRectF(center.x() - radius, center.y() - radius, 2 * radius, 2 * radius), g)

    def _render(self):
        dpr = self.devicePixelRatioF()
        pm = QPixmap(math.ceil(self.width() * dpr), math.ceil(HEIGHT * dpr))
        pm.setDevicePixelRatio(dpr)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        w = self.width()

        sky = QLinearGradient(0, 0, 0, HEIGHT)
        for stop, color in ((0, "#04051a"), (.55, "#0a0f33"), (.82, "#1b1a3e"), (1, "#2b1f3a")):
            sky.setColorAt(stop, QColor(color))
        p.fillRect(QRectF(0, 0, w, HEIGHT), sky)
        for cx, cy, r, color in ((w * .78, 20, w * .42, QColor(70, 90, 200, 66)),
                                 (w * .1, HEIGHT, w * .34, QColor(255, 125, 31, 30))):
            g = QRadialGradient(cx, cy, r)
            g.setColorAt(0, color)
            g.setColorAt(1, QColor(color.red(), color.green(), color.blue(), 0))
            p.fillRect(QRectF(0, 0, w, HEIGHT), g)

        for x, y, r, a in self._stars:
            if x < w:
                p.setBrush(QColor(238, 243, 255, a))
                p.drawEllipse(QPointF(x, y), r, r)

        self._render_moon(p)

        for x, bw, r, _ in self._back:
            if x < w:
                h = self._height(x, bw, r)
                p.fillRect(QRectF(x, HEIGHT - h, bw, h), QColor("#131738"))
        for x, bw, r, _ in self._front:
            if x < w:
                h = self._height(x, bw, r)
                p.fillRect(QRectF(x, HEIGHT - h, bw, h), QColor("#090b20"))
        for a in self._antennas:
            p.fillRect(QRectF(a.x() - 1, a.y(), 2, 13), QColor("#090b20"))
        for rect, *_ in self._windows:
            p.fillRect(rect, QColor("#10142f"))
        p.end()
        return pm

    def _render_moon(self, p):
        c = QPointF(self._moon_x(), MOON_Y)
        disc = QRectF(c.x() - MOON_R, c.y() - MOON_R, 2 * MOON_R, 2 * MOON_R)
        # Start the glow at the rim so it does not wash over the dark side.
        g = QRadialGradient(c, MOON_R * 2.1)
        for stop, alpha in ((0, 60), (.47, 60), (.65, 24), (1, 0)):
            g.setColorAt(stop, QColor(230, 238, 255, alpha))
        p.setBrush(g)
        p.drawEllipse(c, MOON_R * 2.1, MOON_R * 2.1)
        p.setBrush(QColor("#141a3e"))
        p.drawEllipse(disc)

        if self._moon > 0:
            k = 1 - 2 * self._moon       # terminator: +1 new moon, -1 full
            lit = QPainterPath(QPointF(c.x(), disc.top()))
            lit.arcTo(disc, 90, -180)
            rx = abs(k) * MOON_R
            lit.arcTo(QRectF(c.x() - rx, disc.top(), 2 * rx, disc.height()), 270,
                      180 if k > 0 else -180)
            lit.closeSubpath()
            p.save()
            face = QRadialGradient(c - QPointF(MOON_R * .3, MOON_R * .3), MOON_R * 1.3)
            for stop, color in ((0, "#ffffff"), (.7, "#e3eaff"), (1, "#b7c3ee")):
                face.setColorAt(stop, QColor(color))
            p.setBrush(face)
            p.drawPath(lit)
            p.setClipPath(lit)
            s = MOON_R / 100
            for x, y, r, color in ((-30, -22, 16, "#cbd5f7"), (34, 28, 22, "#cdd6f6"),
                                   (-12, 46, 9, "#cbd5f7"), (40, -40, 8, "#d2dbf8")):
                p.setBrush(QColor(color))
                p.drawEllipse(c + QPointF(x * s, y * s), r * s, r * s)
            p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(230, 238, 255, 64), 1))
        p.drawEllipse(disc)
        p.setPen(Qt.PenStyle.NoPen)

    def paintEvent(self, event):
        if self._cache is None or self._cache.devicePixelRatio() != self.devicePixelRatioF():
            self._cache = self._render()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.drawPixmap(0, 0, self._cache)
        p.setPen(Qt.PenStyle.NoPen)

        moon = QPointF(self._moon_x(), MOON_Y)
        for x, y, phase in self._twinklers:
            d = QPointF(x, y) - moon
            if x < self.width() and math.hypot(d.x(), d.y()) > MOON_R + 4:
                p.setBrush(QColor(238, 243, 255, 90 if (self._tick + phase) % 5 else 230))
                p.drawEllipse(QPointF(x, y), 1.1, 1.1)

        taken = [rect for rect, _ in self._agents]
        for rect, building, row, col in self._windows:
            if rect not in taken and self._lamp_on(building, row, col):
                self._glow(p, rect.center(), 11, SODIUM, 80)
                p.fillRect(rect, QColor(SODIUM))
        for a in self._antennas:
            lit = (self._tick + int(a.x())) % 3
            if lit:
                self._glow(p, a, 8, ROSE, 90)
            p.fillRect(QRectF(a.x() - 2, a.y() - 1, 4, 3), QColor(ROSE if lit else "#6b2f4a"))
        for rect, _ in self._agents:
            self._glow(p, rect.center(), 26, SCREEN, 130)
            p.fillRect(rect.adjusted(-1, -1, 1, 1), QColor(SCREEN))
        p.end()
