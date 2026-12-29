# Nightshift Control

Shows every systemd timer (system and your user account), its log, and controls for it.
Look borrowed from https://nightshift-home.com/.

    ./app.py

Needs `python3-pyside6.qtwidgets`, `python3-pyside6.qtsvg` and `qt6-svg-plugins`.

- System jobs are controlled through passwordless `sudo`, or a polkit prompt without it.
- "Change schedule" writes `90-nightshift-control.conf` in the timer's drop-in directory.
  The original file is untouched, and "Restore original" removes the drop-in.
- Cron jobs are not shown.
- `jobs.py` talks to systemd, `app.py` is the window, `scene.py` the skyline, `theme.py` the look.
- Fonts in `fonts/` (Big Shoulders Display, IBM Plex) are under the SIL Open Font License.

F5 refreshes, Ctrl+F filters the log, Ctrl+Q quits.
