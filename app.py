#!/usr/bin/env python3
"""Nightshift Control: see, read the logs of, and control scheduled systemd jobs."""
import signal
import socket
import sys
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import (QEvent, QObject, QProcess, QRect, QRunnable, QSize, Qt,
                            QThreadPool, QTimer, Signal)
from PySide6.QtGui import (QColor, QFontMetrics, QIcon, QPainter, QShortcut, QTextCharFormat,
                           QTextCursor)
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit,
                               QPushButton, QSizePolicy, QSplitter, QStyle, QStyledItemDelegate,
                               QVBoxLayout, QWidget)

import jobs
import theme as t
from scene import NightScene

HERE = Path(__file__).parent
JOB = Qt.ItemDataRole.UserRole
MAX_LOG = 5000


# --- helpers --------------------------------------------------------------

def when(d):
    if not d:
        return "Not scheduled"
    days = (d.date() - datetime.now().date()).days
    if days in (0, 1, -1):
        return {0: "Today", 1: "Tomorrow", -1: "Yesterday"}[days] + d.strftime(" %H:%M")
    if 1 < days < 7:
        return d.strftime("%a %H:%M")
    return f"{d.day} {d:%b %H:%M}"


def span(delta):
    s = max(0, int(delta.total_seconds()))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m {s % 60:02}s" if s < 600 else f"{s // 60}m"
    if s < 86400:
        return f"{s // 3600}h {s % 3600 // 60:02}m"
    return f"{s // 86400}d {s % 86400 // 3600}h"


def label(text="", font=None, color=None, wrap=False, selectable=False):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    if font:
        w.setFont(font)
    if color:
        w.setStyleSheet(f"color: {color};")
    w.setWordWrap(wrap)
    if selectable:
        w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return w


def button(text, kind="", slot=None):
    b = QPushButton(text)
    b.setProperty("kind", kind)
    b.setFont(t.mono(12, 700, 0.6, upper=True))
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if slot:
        b.clicked.connect(lambda: slot())
    return b


class Task(QRunnable):
    """Run fn off the GUI thread; done(result, error) arrives back on it."""
    class Signals(QObject):
        done = Signal(object, str)

    live = set()

    def __init__(self, fn, done):
        super().__init__()
        self.setAutoDelete(False)
        self.fn, self.signals = fn, Task.Signals()
        self.signals.done.connect(lambda r, e: (Task.live.discard(self), done(r, e)))
        Task.live.add(self)
        QThreadPool.globalInstance().start(self)

    def run(self):
        result, error = None, ""
        try:
            result = self.fn()
        except Exception as e:  # shown to the user, never swallowed
            error = str(e) or type(e).__name__
        try:
            self.signals.done.emit(result, error)
        except RuntimeError:    # app is shutting down
            pass


# --- job list -------------------------------------------------------------

class JobDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(100, 60 if index.data(JOB) else 40)

    def paint(self, p, option, index):
        job, r = index.data(JOB), option.rect
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not job:
            p.setFont(t.mono(11, 500, 2))
            p.setPen(QColor(t.MUTE))
            p.drawText(r.adjusted(20, 0, -16, -8), Qt.AlignmentFlag.AlignBottom, index.data())
            p.restore()
            return

        selected = option.state & QStyle.StateFlag.State_Selected
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            p.fillRect(r, QColor(t.INK4 if selected else t.INK3))
        if selected:
            p.fillRect(QRect(r.left(), r.top(), 3, r.height()), QColor(t.SODIUM))

        # A window in the city: lit when the job is armed, cyan while it works.
        lamp = QColor(t.STATE[job.state])
        win = QRect(r.left() + 20, r.top() + 15, 9, 12)
        if job.state != "off":
            glow = QColor(lamp)
            glow.setAlpha(45)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(glow)
            p.drawRoundedRect(win.adjusted(-4, -4, 4, 4), 4, 4)
        p.fillRect(win, lamp)

        if job.running:
            big, small = "Running", span(datetime.now() - job.started) if job.started else ""
        elif not job.armed:
            big, small = "Off", ""
        elif job.next:
            big, small = f"{job.next:%H:%M}", "in " + span(job.next - datetime.now())
        else:
            big, small = "Waiting", ""
        right = r.adjusted(0, 11, -16, 0)
        big_font, small_font = t.mono(13, 500), t.mono(11)
        p.setFont(big_font)
        p.setPen(QColor(t.SCREEN if job.running else t.MUTE if not job.armed else t.MOON))
        p.drawText(right, Qt.AlignmentFlag.AlignRight, big)
        p.setFont(small_font)
        p.setPen(QColor(t.MUTE))
        p.drawText(right.adjusted(0, 21, 0, 0), Qt.AlignmentFlag.AlignRight, small)

        x = r.left() + 44
        for text, font, color, y, other in (
                (job.name, t.mono(13, 500), t.MOON if job.armed or job.running else t.MUTE, 11,
                 QFontMetrics(big_font).horizontalAdvance(big)),
                (("User · " if job.scope == "user" else "") + job.description, t.sans(12), t.MUTE, 31,
                 QFontMetrics(small_font).horizontalAdvance(small))):
            w = r.right() - 16 - other - 12 - x
            p.setFont(font)
            p.setPen(QColor(color))
            p.drawText(QRect(x, r.top() + y, w, 20), Qt.AlignmentFlag.AlignLeft,
                       QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, w))
        p.restore()


# --- dialogs --------------------------------------------------------------

class Dialog(QDialog):
    def __init__(self, parent, title, text):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(480)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(28, 26, 28, 24)
        self.box.setSpacing(14)
        self.box.addWidget(label(title, t.display(30), t.MOON, wrap=True))
        self.box.addWidget(label(text, t.sans(14), t.TEXT, wrap=True))

    def buttons(self, *widgets):
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch()
        for w in widgets:
            row.addWidget(w)
        self.box.addSpacing(6)
        self.box.addLayout(row)


def confirm(parent, title, text, action, kind):
    d = Dialog(parent, title, text)
    ok, cancel = button(action, kind, d.accept), button("Cancel", slot=d.reject)
    d.buttons(cancel, ok)
    cancel.setFocus()
    return d.exec() == QDialog.DialogCode.Accepted


class ScheduleDialog(Dialog):
    RESET = 2

    def __init__(self, parent, job):
        super().__init__(parent, "Change schedule",
                         "Write a systemd calendar expression, such as “*-*-* 03:00:00” for every "
                         "night at 03:00, or “Mon..Fri 22:30” for weekdays. It replaces the job's "
                         "current schedule.")
        self.edit = QLineEdit()
        self.edit.setFont(t.mono(15))
        # Only calendar entries can be edited as text; "15min after boot" is not one.
        current = [s for s in job.schedule if " after " not in s]
        self.edit.setText(current[0] if current else "")
        self.info = label("", t.mono(12), t.MUTE, wrap=True)
        self.info.setMinimumHeight(72)
        self.info.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.box.addWidget(self.edit)
        self.box.addWidget(self.info)
        self.save = button("Save schedule", "primary", self.accept)
        self.save.setDefault(True)
        row = [button("Cancel", slot=self.reject), self.save]
        if job.edited:
            row.insert(0, button("Restore original", slot=lambda: self.done(self.RESET)))
        self.buttons(*row)
        self.edit.textChanged.connect(self.check)
        self.check()

    def check(self):
        try:
            runs = jobs.preview(self.edit.text())
            text, color, ok = "Next runs\n" + "\n".join(runs or ["Never"]), t.MINT, bool(runs)
        except jobs.CommandError as e:
            text, color, ok = str(e).splitlines()[0], t.ROSE, False
        self.info.setText(text)
        self.info.setStyleSheet(f"color: {color};")
        self.save.setEnabled(ok)


# --- log view -------------------------------------------------------------

class LogView(QWidget):
    def __init__(self):
        super().__init__()
        self.entries, self.proc, self.buffer = [], None, b""
        self.job = None
        self.last_run = None

        title = label("Night log", t.mono(11, 700, 1.8, upper=True))
        title.setStyleSheet(f"background: {t.SODIUM}; color: {t.INK}; padding: 7px 12px;")
        self.count = label("", t.mono(12), t.MUTE)
        self.filter = QLineEdit(placeholderText="Filter log")
        self.filter.setFont(t.mono(12))
        self.filter.setClearButtonEnabled(True)
        self.filter.setMaximumWidth(240)
        self.filter.textChanged.connect(self.render_all)
        self.text = QPlainTextEdit(readOnly=True)
        self.text.setFont(t.mono(12))
        self.text.setMaximumBlockCount(MAX_LOG * 2)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)

        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(title)
        head.addWidget(self.count, 1)
        head.addWidget(self.filter)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        box.addLayout(head)
        box.addWidget(self.text, 1)

    def follow(self, job):
        self.close_stream()
        self.job, self.entries, self.buffer = job, [], b""
        self.text.setPlaceholderText("Loading log…")
        self.render_all()
        if not job:
            return
        cmd = jobs.follow_command(job)
        proc = self.proc = QProcess(self)
        proc.readyReadStandardOutput.connect(lambda: self.read(proc))
        proc.finished.connect(lambda code, _: self.ended(proc, code))
        proc.errorOccurred.connect(lambda _: self.ended(proc, 1))
        proc.start(cmd[0], cmd[1:])
        QTimer.singleShot(1500, lambda: proc is self.proc and self.text.setPlaceholderText(
            "Nothing logged yet. Output shows up here as soon as the job runs."))

    def close_stream(self, wait=False):
        proc, self.proc = self.proc, None
        if proc and proc.state() != QProcess.ProcessState.NotRunning:
            proc.finished.connect(proc.deleteLater)
            proc.closeWriteChannel()     # tells the helper shell to stop journalctl
            if wait:
                proc.waitForFinished(2000)

    def ended(self, proc, code):
        if proc is self.proc:
            err = bytes(proc.readAllStandardError()).decode("utf-8", "replace").strip()
            self.text.setPlaceholderText(f"The log could not be read. {err or f'Exit code {code}.'}")
            self.count.setText("Log stream stopped")
            self.proc = None

    def read(self, proc):
        data = bytes(proc.readAllStandardOutput())
        if proc is not self.proc:
            return
        *lines, self.buffer = (self.buffer + data).split(b"\n")
        new = [e for line in lines if (e := jobs.parse_log(line))]
        self.entries += new
        if len(self.entries) > MAX_LOG:
            del self.entries[:-MAX_LOG]
        self.append(new)

    def render_all(self):
        self.text.clear()
        self.last_run = None
        self.append(self.entries, to_end=True)

    def append(self, entries, to_end=False):
        needle = self.filter.text().lower()
        bar = self.text.verticalScrollBar()
        stick = to_end or bar.value() >= bar.maximum() - 4
        old = bar.value()
        cur = QTextCursor(self.text.document())
        cur.movePosition(QTextCursor.MoveOperation.End)
        cur.beginEditBlock()

        def put(text, color, bold=False):
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            if bold:
                f.setFontWeight(700)
            cur.insertText(text, f)

        for e in entries:
            if needle and needle not in e["message"].lower():
                continue
            if not self.text.document().isEmpty():
                put("\n", t.TEXT)
            if e["run"] and e["run"] != self.last_run:
                if self.last_run:
                    put("\n", t.TEXT)
                self.last_run = e["run"]
                put(f"── Run {e['time']:%a} {e['time'].day} {e['time']:%b %Y, %H:%M} ", t.SODIUM, True)
                put("─" * 24 + "\n", t.INK4)
            system = e["ident"] == "systemd"
            color = (t.ROSE if e["priority"] <= 3 else t.SODIUM if e["priority"] == 4
                     else t.MUTE if system else t.TEXT)
            put(f"{e['time']:%H:%M:%S}  ", "#5d679f")
            put(e["message"].replace("\n", "\n          "), color)
        cur.endEditBlock()
        bar.setValue(bar.maximum() if stick else old)
        n = len(self.entries)
        self.count.setText(f"{n} line{'' if n == 1 else 's'}" if n else "")


# --- detail pane ----------------------------------------------------------

class Detail(QWidget):
    def __init__(self, window):
        super().__init__()
        self.job, self.window_ = None, window
        self.name = label("", t.display(44), t.MOON, selectable=True)
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.desc = label("", t.sans(15), t.TEXT, wrap=True)
        self.warn = label("", t.sans(13), wrap=True, selectable=True)
        self.warn.setObjectName("warn")
        self.error = label("", t.sans(13), wrap=True, selectable=True)
        self.error.setObjectName("error")
        self.warn.hide()
        self.error.hide()

        facts = QGridLayout()
        facts.setHorizontalSpacing(28)
        facts.setVerticalSpacing(5)
        self.facts = {}
        for col, key in enumerate(("Next run", "Schedule", "Last run")):
            big = label("", t.sans(16, 600), t.MOON, wrap=True, selectable=True)
            sub = label("", t.mono(12), t.MUTE, wrap=True)
            facts.addWidget(label(key, t.mono(11, 500, 1.5, upper=True), t.MUTE), 0, col)
            facts.addWidget(big, 1, col, Qt.AlignmentFlag.AlignTop)
            facts.addWidget(sub, 2, col, Qt.AlignmentFlag.AlignTop)
            facts.setColumnStretch(col, 1)
            self.facts[key] = big, sub

        self.run = button("Run now", "primary", self.on_run)
        self.stop = button("Stop", "danger", self.on_stop)
        self.toggle = button("", slot=self.on_toggle)
        self.edit = button("Change schedule", slot=self.on_edit)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        for b in (self.run, self.stop, self.toggle, self.edit):
            actions.addWidget(b)
        actions.addStretch()

        self.log = LogView()
        box = QVBoxLayout(self)
        box.setContentsMargins(32, 24, 32, 24)
        box.setSpacing(0)
        box.addWidget(self.name)
        box.addWidget(self.desc)
        for w in (self.warn, self.error):
            box.addSpacing(10)
            box.addWidget(w)
        box.addSpacing(12)
        box.addLayout(facts)
        box.addSpacing(20)
        box.addLayout(actions)
        box.addSpacing(24)
        box.addWidget(self.log, 1)

    def show_job(self, job):
        changed = not self.job or not job or self.job.key != job.key
        self.job = job
        if changed:
            self.error.hide()
            self.warn.hide()
            self.log.follow(job)
            self.check_conditions()
        self.refresh()

    def check_conditions(self):
        job = self.job
        if not job:
            return

        def done(missing, error):
            if not self.job or self.job.key != job.key:
                return
            text = ""
            if missing:
                text = f"The next run will be skipped, because {' and '.join(missing)} does not exist."
                if "/etc/nightshift/claude.env" in missing:
                    text += "\nTo save the Claude token, run this in a terminal: sudo nightshift-set-token"
            self.warn.setText(text)
            self.warn.setVisible(bool(text))
        Task(lambda: jobs.missing_paths(job), done)

    def refresh(self):
        j = self.job
        self.setEnabled(bool(j))
        if not j:
            return
        now = datetime.now()
        self.name.setText(j.name)
        self.desc.setText(j.description + ("" if j.scope == "system" else "  (your user account)"))

        def fact(key, big, sub, color=t.MOON):
            a, b = self.facts[key]
            a.setText(big)
            b.setText(sub)
            a.setStyleSheet(f"color: {color};")

        if j.next and j.armed:
            fact("Next run", when(j.next), "in " + span(j.next - now), t.SODIUM)
        elif j.armed:
            fact("Next run", "Waiting", "No time set yet")
        else:
            fact("Next run", "Schedule is off", "Only runs when you start it", t.MUTE)
        fact("Schedule", "\n".join(j.schedule) or "None", "Changed from the original" if j.edited else "")
        self.facts["Schedule"][0].setFont(t.mono(13, 500))

        text, kind = j.last_run
        if j.running:
            sub = f"for {span(now - j.started)}" if j.started else "Starting"
        elif j.finished and j.started and j.finished >= j.started and not j.skipped:
            sub = f"{when(j.started)}, took {span(j.finished - j.started)}"
        else:
            sub = when(j.last) if j.last else ""
        fact("Last run", text, sub, t.MUTE if kind == "off" else t.STATE[kind])

        busy = self.window_.busy
        self.run.setVisible(not j.running)
        self.stop.setVisible(j.running)
        self.toggle.setText("Turn schedule off" if j.armed else "Turn schedule on")
        for b in (self.run, self.stop, self.toggle, self.edit):
            b.setEnabled(not busy)

    def act(self, fn):
        self.error.hide()
        self.window_.set_busy(True)

        def done(_, error):
            self.window_.set_busy(False)
            if error:
                self.error.setText(error)
                self.error.show()
            self.check_conditions()
            self.window_.reload()
        Task(fn, done)

    def on_run(self):
        j = self.job
        if confirm(self, "Run it now?", f"{j.name} starts right away. Its schedule stays the same.",
                   "Run now", "primary"):
            self.act(lambda: jobs.start(j))

    def on_stop(self):
        j = self.job
        if confirm(self, "Stop this run?", f"{j.name} is stopped in the middle of its work. "
                   "Its schedule stays the same.", "Stop run", "danger"):
            self.act(lambda: jobs.stop(j))

    def on_toggle(self):
        j = self.job
        self.act(lambda: jobs.set_enabled(j, not j.armed))

    def on_edit(self):
        j = self.job
        d = ScheduleDialog(self, j)
        code, text = d.exec(), d.edit.text()
        if code == ScheduleDialog.RESET:
            self.act(lambda: jobs.reset_schedule(j))
        elif code:
            self.act(lambda: jobs.set_schedule(j, text))


# --- main window ----------------------------------------------------------

class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.jobs, self.busy, self.loading, self.again = [], False, False, False
        self.setWindowTitle("Nightshift Control")
        self.resize(1240, 860)
        self.setMinimumSize(980, 760)

        nav = QFrame(objectName="nav")
        nav.setFixedHeight(56)
        logo = QLabel()
        logo.setPixmap(QIcon(str(HERE / "icon.svg")).pixmap(26, 26))
        self.clock = label("", t.mono(12), t.MUTE)
        row = QHBoxLayout(nav)
        row.setContentsMargins(20, 0, 24, 0)
        row.setSpacing(10)
        row.addWidget(logo)
        row.addWidget(label("Nightshift Control", t.display(24), t.MOON))
        row.addStretch()
        row.addWidget(self.clock)

        self.scene = NightScene()
        self.line1 = label("", t.display(52), t.MOON)
        self.line2 = label("", t.display(52), t.SODIUM)
        hero = QVBoxLayout(self.scene)
        hero.setContentsMargins(32, 20, 220, 0)
        hero.setSpacing(0)
        hero.addWidget(label(f"Scheduled jobs on {socket.gethostname()}",
                             t.mono(12, 500, 2.4, upper=True), t.SODIUM))
        hero.addSpacing(4)
        for w in (self.line1, self.line2):
            w.setFixedHeight(54)
            w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            hero.addWidget(w)
        hero.addStretch()

        self.list = QListWidget()
        self.list.setItemDelegate(JobDelegate(self.list))
        self.list.setMouseTracking(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list.currentItemChanged.connect(self.selected)
        side = QFrame(objectName="side")
        side.setMinimumWidth(300)
        sbox = QVBoxLayout(side)
        sbox.setContentsMargins(0, 0, 1, 0)
        sbox.addWidget(self.list)

        self.detail = Detail(self)
        split = QSplitter()
        split.setChildrenCollapsible(False)
        split.addWidget(side)
        split.addWidget(self.detail)
        split.setStretchFactor(1, 1)
        split.setSizes([370, 870])

        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        for w in (nav, self.scene):
            box.addWidget(w)
        box.addWidget(split, 1)

        QShortcut("Ctrl+F", self, activated=self.detail.log.filter.setFocus)
        QShortcut("F5", self, activated=self.reload)
        QShortcut("Ctrl+Q", self, activated=self.close)
        self.poll = QTimer(self, interval=4000, timeout=self.reload)
        self.poll.start()
        self.tick_timer = QTimer(self, interval=1000, timeout=self.tick)
        self.tick_timer.start()
        self.tick()
        self.reload()

    def set_busy(self, busy):
        self.busy = busy
        self.detail.refresh()

    def reload(self):
        if self.isMinimized():
            return
        if self.loading:
            self.again = True
            return
        self.loading = True
        Task(jobs.load_all, self.loaded)

    def loaded(self, result, error):
        self.loading = False
        if self.again:
            self.again = False
            self.reload()
        found, errors = result or ([], [error])
        if errors:
            self.detail.error.setText("Some jobs could not be read. " + "\n".join(errors))
            self.detail.error.show()
        if found or not errors:
            self.fill(found)

    def fill(self, found):
        rows = []
        for title, mine in (("YOUR JOBS", True), ("SYSTEM MAINTENANCE", False)):
            group = [j for j in found if j.mine == mine]
            rows += [title, *group] if group else []
        old = [self.list.item(i).data(JOB) or self.list.item(i).text() for i in range(self.list.count())]
        ident = lambda r: r if isinstance(r, str) else r.key
        self.jobs = found
        if [ident(r) for r in rows] == [ident(r) for r in old]:
            for i, r in enumerate(rows):          # same rows: keep scroll and selection
                if not isinstance(r, str):
                    self.list.item(i).setData(JOB, r)
        else:
            keep = self.detail.job.key if self.detail.job else None
            self.list.blockSignals(True)
            self.list.clear()
            for r in rows:
                item = QListWidgetItem(r if isinstance(r, str) else "")
                if isinstance(r, str):
                    item.setFlags(Qt.ItemFlag.NoItemFlags)
                else:
                    item.setData(JOB, r)
                    item.setData(Qt.ItemDataRole.AccessibleTextRole, r.name)
                    item.setToolTip(r.timer)
                self.list.addItem(item)
            pick = [i for i, r in enumerate(rows) if not isinstance(r, str)]
            row = next((i for i in pick if rows[i].key == keep), pick[0] if pick else -1)
            self.list.setCurrentRow(row)
            self.list.blockSignals(False)
        item = self.list.currentItem()
        self.detail.show_job(item.data(JOB) if item else None)
        self.scene.set_running([j.name for j in found if j.running])
        self.tick()

    def selected(self, item, _=None):
        if item and item.data(JOB):
            self.detail.show_job(item.data(JOB))

    def tick(self):
        """Once a second: clock, countdowns and headline."""
        now = datetime.now()
        self.clock.setText(f"{now:%H:%M:%S} local")
        running = [j for j in self.jobs if j.running]
        waiting = [j for j in self.jobs if j.armed and j.next and j.next > now]
        upcoming = min([j for j in waiting if j.mine] or waiting, key=lambda j: j.next, default=None)
        if len(running) == 1:
            self.line1.setText(f"{running[0].name} is on shift.")
        elif running:
            self.line1.setText(f"{len(running)} jobs on shift.")
        else:
            self.line1.setText("All quiet." if self.jobs else "")
        self.line1.setStyleSheet(f"color: {t.SCREEN if running else t.MOON};")
        if upcoming:
            self.line2.setText(f"{upcoming.name} in {span(upcoming.next - now)}.")
            # The moon fills up over the last 24 hours before the next shift.
            self.scene.set_moon(1 - min((upcoming.next - now) / timedelta(hours=24), 1))
        else:
            self.line2.setText("Nothing scheduled." if self.jobs else "")
            self.scene.set_moon(0)
        self.list.viewport().update()
        if self.detail.job:
            self.detail.refresh()

    def changeEvent(self, e):
        # Coming back from a terminal is when a missing file is likely to have been fixed.
        if e.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and self.jobs:
            self.detail.check_conditions()
            self.reload()
        super().changeEvent(e)

    def closeEvent(self, e):
        self.poll.stop()
        self.tick_timer.stop()
        self.detail.log.close_stream(wait=True)
        QThreadPool.globalInstance().waitForDone(5000)
        super().closeEvent(e)


def main():
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("Nightshift Control")
    app.setDesktopFileName("nightshift-control")
    app.setWindowIcon(QIcon(str(HERE / "icon.svg")))
    t.load_fonts()
    app.setFont(t.sans(14))
    app.setPalette(t.palette())
    app.setStyleSheet(t.QSS)
    w = Window()
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
