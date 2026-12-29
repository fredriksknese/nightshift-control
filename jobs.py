"""Everything that talks to systemd. No Qt in here.

Reading job state needs no privileges, so the periodic refresh never uses sudo.
Only system-wide logs and control actions do.
"""
import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime

DROPIN = "90-nightshift-control.conf"
RUNNING = {"active", "activating", "deactivating", "reloading"}

TIMER_PROPS = ("Id,Description,LoadState,ActiveState,UnitFileState,Unit,"
               "TimersCalendar,TimersMonotonic,FragmentPath,DropInPaths")
SERVICE_PROPS = ("Id,Description,LoadState,ActiveState,Type,Result,ExecMainStatus,"
                 "ConditionResult,ConditionTimestamp,ExecMainStartTimestamp,"
                 "ExecMainExitTimestamp")


class CommandError(Exception):
    pass


@dataclass
class Job:
    timer: str
    scope: str                       # "system" or "user"
    service: str = ""
    description: str = ""
    enabled: str = ""                # enabled / disabled / static / ...
    armed: bool = False              # timer is active, so it will fire
    running: bool = False
    schedule: list = field(default_factory=list)
    next: datetime | None = None
    last: datetime | None = None     # last time the timer fired
    started: datetime | None = None
    finished: datetime | None = None
    result: str = ""
    exit_status: str = "0"
    skipped: bool = False
    path: str = ""
    edited: bool = False             # our schedule drop-in is in place

    @property
    def key(self):
        return (self.scope, self.timer)

    @property
    def name(self):
        return self.timer.removesuffix(".timer")

    @property
    def mine(self):
        """Added on this machine rather than shipped by a package."""
        return not self.path.startswith(("/usr/lib/", "/lib/"))

    @property
    def stopped(self):
        """Ended by SIGTERM, which is what a manual stop looks like to systemd."""
        return self.result == "signal" and self.exit_status == "15"

    @property
    def failed(self):
        return self.result not in ("", "success") and not self.stopped

    @property
    def state(self):
        if self.running:
            return "running"
        if self.failed:
            return "failed"
        return "scheduled" if self.armed else "off"

    @property
    def last_run(self):
        """(text, kind) describing how the latest run went."""
        if self.running:
            return "Running now", "running"
        if self.stopped:
            return "Stopped before it finished", "warn"
        if self.failed:
            return f"Failed: {self.result} (exit {self.exit_status})", "failed"
        if self.skipped:
            return "Skipped: a start condition was not met", "warn"
        if self.finished or self.started:
            return "Succeeded", "ok"
        if self.last:
            return "Ran before this boot", "off"
        return "Has not run yet", "off"


def _env():
    return {**os.environ, "LC_ALL": "C.UTF-8", "SYSTEMD_COLORS": "0", "SYSTEMD_PAGER": ""}


def run(args, stdin=None, timeout=60):
    try:
        p = subprocess.run(args, input=stdin, capture_output=True, text=True,
                           timeout=timeout, env=_env(),
                           stdin=subprocess.DEVNULL if stdin is None else None)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise CommandError(str(e)) from e
    if p.returncode:
        raise CommandError((p.stderr or p.stdout).strip() or f"{args[0]} exited {p.returncode}")
    return p.stdout


def systemctl(scope, *args):
    return ["systemctl", *(["--user"] if scope == "user" else []), *args]


_root = None


def as_root(args):
    """sudo when it needs no password, otherwise a graphical polkit prompt."""
    global _root
    if _root is None:
        ok = subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0
        _root = ["sudo", "-n"] if ok else ["pkexec"]
    return [*_root, *args]


def parse_blocks(text):
    """`systemctl show` output: one KEY=VALUE block per unit. Keys may repeat."""
    for block in re.split(r"\n\s*\n", text.strip()):
        d = {}
        for line in block.splitlines():
            k, sep, v = line.partition("=")
            if sep:
                d.setdefault(k, []).append(v)
        if d:
            yield d


def _ts(value):
    m = re.fullmatch(r"@(\d+)", value or "")
    return datetime.fromtimestamp(int(m[1])) if m and int(m[1]) else None


def _usec(value):
    return datetime.fromtimestamp(value / 1e6) if value else None


def parse_schedule(calendar, monotonic):
    out = [m[1].strip() for v in calendar if (m := re.search(r"OnCalendar=(.*?) ;", v))]
    labels = {"OnBootUSec": "after boot", "OnStartupUSec": "after startup",
              "OnActiveUSec": "after the timer starts",
              "OnUnitActiveUSec": "after the last start",
              "OnUnitInactiveUSec": "after the last finish"}
    for v in monotonic:
        if m := re.search(r"(On\w+)=(.*?) ;", v):
            out.append(f"{m[2].strip()} {labels.get(m[1], m[1])}")
    return out


def load(scope):
    files = json.loads(run(systemctl(scope, "list-unit-files", "--type=timer", "--output=json")) or "[]")
    listed = json.loads(run(systemctl(scope, "list-timers", "--all", "--output=json")) or "[]")
    times = {t["unit"]: t for t in listed}
    # Templates (foo@.timer) cannot run by themselves.
    names = sorted({f["unit_file"] for f in files if "@." not in f["unit_file"]} | set(times))
    if not names:
        return []

    jobs = []
    show = run(systemctl(scope, "show", "--timestamp=unix", "-p", TIMER_PROPS, "--", *names))
    for d in parse_blocks(show):
        one = lambda k: d.get(k, [""])[0]
        if one("LoadState") != "loaded":     # e.g. referenced but not installed
            continue
        t = times.get(one("Id"), {})
        jobs.append(Job(
            timer=one("Id"), scope=scope,
            # systemd leaves Unit= empty on some unloaded timers
            service=one("Unit") or one("Id").removesuffix(".timer") + ".service",
            description=one("Description"), enabled=one("UnitFileState"),
            armed=one("ActiveState") == "active",
            schedule=parse_schedule(d.get("TimersCalendar", []), d.get("TimersMonotonic", [])),
            next=_usec(t.get("next")), last=_usec(t.get("last")),
            path=one("FragmentPath"), edited=DROPIN in one("DropInPaths")))

    services = sorted({j.service for j in jobs})
    if services:
        show = run(systemctl(scope, "show", "--timestamp=unix", "-p", SERVICE_PROPS, "--", *services))
        info = {d["Id"][0]: d for d in parse_blocks(show) if "Id" in d}
        for j in jobs:
            d = info.get(j.service, {})
            one = lambda k: d.get(k, [""])[0]
            j.running = one("ActiveState") in RUNNING
            j.started, j.finished = _ts(one("ExecMainStartTimestamp")), _ts(one("ExecMainExitTimestamp"))
            j.result, j.exit_status = one("Result"), one("ExecMainStatus")
            checked = _ts(one("ConditionTimestamp"))
            j.skipped = bool(checked and one("ConditionResult") == "no")
            if one("Description") and one("Description") != j.service:
                j.description = one("Description")
    return jobs


def load_all():
    """All jobs, plus a list of problems. A missing user manager is not fatal."""
    jobs, errors = [], []
    for scope in ("system", "user"):
        try:
            jobs += load(scope)
        except (CommandError, ValueError, KeyError) as e:
            errors.append(f"{scope}: {e}")
    far = datetime.max
    jobs.sort(key=lambda j: (not j.mine, j.next or far, j.name))
    return jobs, errors


def missing_paths(job):
    """ConditionPathExists= paths that are absent, meaning the next run will be skipped."""
    text = run(systemctl(job.scope, "cat", "--", job.service))
    missing = []
    for path in re.findall(r"^\s*ConditionPathExists=\s*(/\S+)", text, re.M):
        test = ["test", "-e", path]
        if job.scope == "system" and not os.path.exists(path):
            test = as_root(test)
        if subprocess.run(test, capture_output=True).returncode == 1:
            missing.append(path)
    return missing


# --- control -------------------------------------------------------------

def control(job, *args, stdin=None):
    cmd = systemctl(job.scope, *args)
    return run(as_root(cmd) if job.scope == "system" else cmd, stdin=stdin)


def start(job):
    control(job, "start", "--no-block", "--", job.service)


def stop(job):
    control(job, "stop", "--no-block", "--", job.service)


def set_enabled(job, on):
    # Static timers have no [Install] section: they can only be started or stopped.
    if job.enabled in ("enabled", "disabled"):
        control(job, "enable" if on else "disable", "--now", "--", job.timer)
    else:
        control(job, "start" if on else "stop", "--", job.timer)


def preview(expression):
    """Next three run times for an OnCalendar expression. Raises if it is invalid."""
    if not expression.strip():
        raise CommandError("Enter a schedule")
    if "\n" in expression.strip():
        raise CommandError("Enter the schedule on one line")
    out = run(["systemd-analyze", "calendar", "--iterations=3", "--", expression.strip()])
    times = [m.strip() for m in re.findall(r"(?:Next elapse|Iteration #\d+): (.*)", out)]
    if times == ["never"]:
        raise CommandError("This schedule is in the past, so it would never run")
    return times


def set_schedule(job, expression):
    preview(expression)
    # The empty assignment clears the original schedule before adding the new one.
    text = f"[Timer]\nOnCalendar=\nOnCalendar={expression.strip()}\n"
    control(job, "edit", "--stdin", f"--drop-in={DROPIN}", "--", job.timer, stdin=text)
    _rearm(job)


def reset_schedule(job):
    base = "/etc/systemd/system" if job.scope == "system" else os.path.expanduser("~/.config/systemd/user")
    rm = ["rm", "-f", "--", f"{base}/{job.timer}.d/{DROPIN}"]
    run(as_root(rm) if job.scope == "system" else rm)
    control(job, "daemon-reload")
    _rearm(job)


def _rearm(job):
    if job.armed:
        control(job, "restart", "--", job.timer)


# --- logs ----------------------------------------------------------------

def follow_command(job, lines=1000):
    """Follow a job's journal as JSON until our stdin closes.

    journalctl may run as root, where we could not signal it. Tying it to stdin
    means it also goes away if the app crashes.
    """
    script = 'journalctl "$@" & p=$!; cat >/dev/null; kill $p 2>/dev/null'
    args = ["-f", "-q", "-n", str(lines), "-o", "json", "--output-fields=MESSAGE,PRIORITY,"
            "_SYSTEMD_INVOCATION_ID,INVOCATION_ID,USER_INVOCATION_ID,SYSLOG_IDENTIFIER"]
    unit = "--user-unit" if job.scope == "user" else "--unit"
    cmd = ["sh", "-c", script, "sh", *args, f"{unit}={job.service}"]
    return as_root(cmd) if job.scope == "system" else cmd


def parse_log(line):
    try:
        d = json.loads(line)
    except ValueError:
        return None
    msg = d.get("MESSAGE") or ""
    if isinstance(msg, list):            # journald sends non-UTF-8 text as byte values
        msg = bytes(b for b in msg if isinstance(b, int)).decode("utf-8", "replace")
    msg = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", msg)
    invocation = d.get("_SYSTEMD_INVOCATION_ID")
    ident = d.get("SYSLOG_IDENTIFIER") or ""
    if ident == "systemd":
        invocation = d.get("INVOCATION_ID") or d.get("USER_INVOCATION_ID")
    return {"time": _usec(int(d.get("__REALTIME_TIMESTAMP", 0))), "message": msg,
            "priority": int(d.get("PRIORITY") or 6), "ident": ident, "run": invocation}
