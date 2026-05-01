<!-- markdownlint-disable-file -->
# Implementation Details: GPS Viewer — Native Python Raspberry Pi Application

## Context Reference

Sources:
* `.copilot-tracking/research/gps-viewer-research.md` — All hardware, NMEA, library, and UI patterns
* `LogViewer/mlg_log_viewer.py` — Workspace threading + queue + tkinter reference implementation
* `LogViewer/requirements.txt` — Workspace `requirements.txt` format convention

---

## Implementation Phase 1: Project Setup

<!-- parallelizable: false -->

### Step 1.1: Create `requirements.txt`

Create `c:\Workspaces\GPS-Viewer\requirements.txt` with the minimal direct dependencies only,
following the workspace convention from `LogViewer/requirements.txt`.

Files:
* `c:\Workspaces\GPS-Viewer\requirements.txt` — New file; two runtime dependencies

Content:

```
# GPS Viewer — Python Dependencies
# Python 3.9+ required
#
# Install with:
#   pip install -r requirements.txt
#
# On Raspberry Pi OS, tkinter is provided by the system package:
#   sudo apt install python3-tk

# Serial port communication (includes serial.tools.list_ports)
pyserial>=3.5

# NMEA 0183 sentence parsing
pynmea2>=1.18.0
```

Success criteria:
* File exists at `c:\Workspaces\GPS-Viewer\requirements.txt`
* `pip install -r requirements.txt` completes without error on Python 3.9+
* Only direct runtime dependencies listed (no stdlib, no tkinter — system package)

Dependencies:
* None

---

### Step 1.2: Create skeleton `gps_viewer.py`

Create `c:\Workspaces\GPS-Viewer\gps_viewer.py` with module docstring, all imports, and
all top-level constants. No class or function bodies yet — use `pass` or `...` placeholders
that will be filled in subsequent phases.

Files:
* `c:\Workspaces\GPS-Viewer\gps_viewer.py` — New file; skeleton only

Module docstring (top of file):

```python
"""
GPS Viewer

Real-time GPS data display for the VK-162 USB GPS Dongle (u-blox 7)
on a Raspberry Pi with the official 7-inch touchscreen (800x480).

Usage:
    python gps_viewer.py

Environment:
    GPS_PORT  — override serial device path (default: auto-detect, fallback /dev/ttyACM0)

Requirements:
    pyserial>=3.5, pynmea2>=1.18.0
    tkinter (stdlib / system package: sudo apt install python3-tk on Raspberry Pi OS)
"""
```

Imports block (ordered: stdlib, then third-party, then tkinter):

```python
import dataclasses
import io
import math
import os
import queue
import threading
from datetime import datetime, date, time as dt_time
from typing import Optional

import pynmea2
import serial
from serial.tools import list_ports
import tkinter as tk
from tkinter import font as tkfont
```

Constants block:

```python
# ── Hardware ───────────────────────────────────────────────────────────────────
VK162_VID: int = 0x1546        # U-Blox AG
VK162_PID: int = 0x01A7        # u-blox 7 CDC-ACM
DEFAULT_PORT: str = os.environ.get("GPS_PORT", "/dev/ttyACM0")
BAUD_RATE: int = 9600

# ── UI timing ─────────────────────────────────────────────────────────────────
POLL_INTERVAL_MS: int = 100    # queue drain interval (ms)

# ── Window ─────────────────────────────────────────────────────────────────────
WIN_WIDTH: int = 800
WIN_HEIGHT: int = 480

# ── Colors ─────────────────────────────────────────────────────────────────────
COLOR_BG: str     = "#1a1a2e"   # dark navy background
COLOR_PANEL: str  = "#16213e"   # panel backgrounds
COLOR_ACCENT: str = "#0f3460"   # accent / header bars
COLOR_VALUE: str  = "#00d4ff"   # bright cyan data values
COLOR_LABEL: str  = "#8892b0"   # muted label text
COLOR_GOOD: str   = "#2ecc71"   # green — valid fix
COLOR_WARN: str   = "#f39c12"   # amber — marginal / 2D fix
COLOR_BAD: str    = "#e74c3c"   # red — no fix
COLOR_COMPASS_RING: str = "#4ecdc4"   # teal compass ring
COLOR_NEEDLE: str = "#e94560"   # red heading needle
COLOR_TITLE: str  = "#ffffff"   # white titles

# ── Fonts ──────────────────────────────────────────────────────────────────────
FONT_TITLE  = ("Helvetica", 18, "bold")
FONT_HEADER = ("Helvetica", 13, "bold")
FONT_LABEL  = ("Helvetica", 12)
FONT_VALUE  = ("Helvetica", 15, "bold")
FONT_STATUS = ("Helvetica", 12, "bold")
FONT_SMALL  = ("Helvetica", 10)

# ── Fix quality / type maps ────────────────────────────────────────────────────
FIX_QUALITY_NAMES: dict = {0: "No Fix", 1: "GPS Fix", 2: "DGPS Fix"}
FIX_TYPE_NAMES: dict = {"1": "No Fix", "2": "2D Fix", "3": "3D Fix"}

# ── Compass ────────────────────────────────────────────────────────────────────
COMPASS_SIZE: int = 180   # canvas pixel dimensions (square)
```

Success criteria:
* `python -m py_compile gps_viewer.py` exits 0 (skeleton with `pass` bodies)
* All constants are present with correct types and values

Dependencies:
* Step 1.1 complete (requirements.txt must exist to verify install)

---

## Implementation Phase 2: GPSData Dataclass

<!-- parallelizable: false -->

### Step 2.1: Implement `GPSData` dataclass

Add the `GPSData` dataclass to `gps_viewer.py` after the constants block.

`GPSData` is a plain data container for all parsed GPS fields. It is created fresh in
`GPSReader.run()` and passed to the UI thread via the queue. The UI thread reads it but
never modifies it. The `@dataclasses.dataclass` decorator provides `__init__` and `__repr__`
automatically.

Files:
* `c:\Workspaces\GPS-Viewer\gps_viewer.py` — Add `GPSData` class after constants

Class definition:

```python
@dataclasses.dataclass
class GPSData:
    """Snapshot of all GPS fields parsed from a single NMEA update cycle."""

    # ── Position ───────────────────────────────────────────────────────────────
    latitude: Optional[float] = None          # decimal degrees, negative = S
    longitude: Optional[float] = None         # decimal degrees, negative = W
    altitude: Optional[float] = None          # meters above MSL (GGA)

    # ── Velocity ───────────────────────────────────────────────────────────────
    speed_knots: Optional[float] = None       # knots (RMC spd_over_grnd)
    speed_kmh: Optional[float] = None         # km/h (VTG spd_over_grnd_kmph preferred; RMC * 1.852 fallback)
    true_course: Optional[float] = None       # degrees true (RMC true_course / VTG true_track)

    # ── Time ───────────────────────────────────────────────────────────────────
    utc_time: Optional[dt_time] = None        # datetime.time (UTC)
    utc_date: Optional[date] = None           # datetime.date (UTC)

    # ── Fix quality ────────────────────────────────────────────────────────────
    fix_quality: int = 0                      # GGA gps_qual: 0=none, 1=GPS, 2=DGPS
    fix_type: str = "1"                       # GSA mode_fix_type: "1"/"2"/"3"
    status: str = "V"                         # RMC status: "A"=active, "V"=void

    # ── Satellites ─────────────────────────────────────────────────────────────
    num_sats_used: str = "0"                  # GGA num_sats (str — may be zero-padded)
    sats_in_view: int = 0                     # GSV num_sv_in_view (from first GSV msg)

    # ── Dilution of precision ──────────────────────────────────────────────────
    hdop: Optional[float] = None              # GSA hdop
    vdop: Optional[float] = None              # GSA vdop
    pdop: Optional[float] = None              # GSA pdop

    # ── Magnetic variation ────────────────────────────────────────────────────
    mag_variation: Optional[str] = None       # RMC mag_variation (degrees string)
    mag_var_dir: Optional[str] = None         # RMC mag_var_dir ("E" or "W")
```

**Design note:** `GPSData` is a snapshot object. `GPSReader` keeps a **single mutable**
`GPSData` instance internally and calls `queue.put(dataclasses.replace(self._data))`
after processing each sentence batch to put a shallow copy. This avoids creating a new
object on every sentence.

Success criteria:
* `GPSData()` instantiates with all-`None` / default values
* All 14 user-visible fields are present as attributes
* `dataclasses.replace(GPSData())` works for shallow copy

Dependencies:
* Phase 1 complete

---

## Implementation Phase 3: GPSReader Thread

<!-- parallelizable: false -->

### Step 3.1: Implement `find_gps_port()`

Add `find_gps_port()` to `gps_viewer.py` after the `GPSData` class.

```python
def find_gps_port() -> str:
    """
    Return the serial device path for the VK-162 GPS dongle.

    Detection order:
    1. Match USB VID=0x1546 / PID=0x01A7 via serial.tools.list_ports
    2. Return GPS_PORT env var / DEFAULT_PORT (/dev/ttyACM0) as fallback
    """
    for port_info in list_ports.comports():
        if port_info.vid == VK162_VID and port_info.pid == VK162_PID:
            return port_info.device
    return DEFAULT_PORT
```

Files:
* `c:\Workspaces\GPS-Viewer\gps_viewer.py` — Add `find_gps_port` function

Success criteria:
* Returns a string device path
* Does not raise when no GPS device is connected (falls back gracefully)

Dependencies:
* Phase 2 complete

---

### Step 3.2: Implement `GPSReader(threading.Thread)`

Add `GPSReader` class to `gps_viewer.py` after `find_gps_port()`.

`GPSReader` is a daemon thread. It opens the serial port, wraps it in a `TextIOWrapper`
for line-based reading, and loops parsing NMEA sentences. Each parsed sentence updates
the shared `_data` snapshot. After each sentence, it puts a copy of `_data` into the
queue. The thread terminates cleanly when `stop_event` is set or a `SerialException` occurs.

```python
class GPSReader(threading.Thread):
    """
    Background daemon thread that reads NMEA sentences from the GPS serial port
    and pushes GPSData snapshots to a queue for the UI thread to consume.
    """

    def __init__(self, port: str, q: queue.Queue, stop_event: threading.Event) -> None:
        super().__init__(daemon=True, name="GPSReader")
        self._port = port
        self._q = q
        self._stop = stop_event
        self._data = GPSData()

    def run(self) -> None:
        try:
            ser = serial.Serial(self._port, BAUD_RATE, timeout=1.0)
        except serial.SerialException as exc:
            self._q.put(("error", str(exc)))
            return

        sio = io.TextIOWrapper(io.BufferedRWPair(ser, ser), encoding="ascii", errors="replace")
        try:
            while not self._stop.is_set():
                try:
                    raw = sio.readline()
                    if not raw.strip():
                        continue
                    msg = pynmea2.parse(raw)
                    self._handle_sentence(msg)
                    self._q.put_nowait(dataclasses.replace(self._data))
                except pynmea2.ParseError:
                    continue
                except pynmea2.ChecksumError:
                    continue
                except UnicodeDecodeError:
                    continue
        except serial.SerialException as exc:
            self._q.put(("error", str(exc)))
        finally:
            try:
                ser.close()
            except Exception:
                pass

    def _handle_sentence(self, msg: pynmea2.NMEASentence) -> None:
        """Update _data fields based on the sentence type."""
        d = self._data

        if isinstance(msg, pynmea2.GGA):
            if msg.latitude is not None:
                d.latitude = msg.latitude
            if msg.longitude is not None:
                d.longitude = msg.longitude
            if msg.altitude is not None:
                d.altitude = float(msg.altitude)
            d.fix_quality = int(msg.gps_qual) if msg.gps_qual is not None else 0
            d.num_sats_used = msg.num_sats or "0"
            if msg.timestamp:
                d.utc_time = msg.timestamp
            # HDOP from GGA as fallback only (GSA is preferred)
            if msg.horizontal_dil and d.hdop is None:
                try:
                    d.hdop = float(msg.horizontal_dil)
                except (ValueError, TypeError):
                    pass

        elif isinstance(msg, pynmea2.RMC):
            d.status = msg.status or "V"
            if msg.status == "A":
                if msg.latitude is not None:
                    d.latitude = msg.latitude
                if msg.longitude is not None:
                    d.longitude = msg.longitude
                if msg.spd_over_grnd is not None:
                    d.speed_knots = float(msg.spd_over_grnd)
                    d.speed_kmh = float(msg.spd_over_grnd) * 1.852
                if msg.true_course is not None:
                    d.true_course = float(msg.true_course)
            if msg.timestamp:
                d.utc_time = msg.timestamp
            if msg.datestamp:
                d.utc_date = msg.datestamp
            d.mag_variation = msg.mag_variation or None
            d.mag_var_dir = msg.mag_var_dir or None

        elif isinstance(msg, pynmea2.GSA):
            d.fix_type = msg.mode_fix_type or "1"
            try:
                d.pdop = float(msg.pdop) if msg.pdop else None
            except (ValueError, TypeError):
                pass
            try:
                d.hdop = float(msg.hdop) if msg.hdop else None
            except (ValueError, TypeError):
                pass
            try:
                d.vdop = float(msg.vdop) if msg.vdop else None
            except (ValueError, TypeError):
                pass

        elif isinstance(msg, pynmea2.GSV):
            # Only read satellite count from first message in cycle
            if msg.msg_num == "1":
                try:
                    d.sats_in_view = int(msg.num_sv_in_view or 0)
                except (ValueError, TypeError):
                    pass

        elif isinstance(msg, pynmea2.VTG):
            # VTG provides higher-precision speed; prefer over RMC
            if msg.spd_over_grnd_kmph is not None:
                try:
                    d.speed_kmh = float(msg.spd_over_grnd_kmph)
                except (ValueError, TypeError):
                    pass
            if msg.true_track is not None:
                try:
                    d.true_course = float(msg.true_track)
                except (ValueError, TypeError):
                    pass
```

Files:
* `c:\Workspaces\GPS-Viewer\gps_viewer.py` — Add `GPSReader` class

Success criteria:
* `GPSReader` is a `threading.Thread` subclass with `daemon=True`
* Never calls any tkinter widget method
* Handles `ParseError`, `ChecksumError`, `UnicodeDecodeError`, `SerialException` without crashing
* Puts `("error", str)` sentinel tuple on disconnect, not a bare exception
* `run()` exits cleanly when `stop_event.is_set()` is True

Dependencies:
* Phase 2 complete (requires `GPSData`, `find_gps_port` constants)

---

## Implementation Phase 4: CompassWidget

<!-- parallelizable: false -->

### Step 4.1: Implement `CompassWidget(tk.Canvas)`

Add `CompassWidget` class to `gps_viewer.py` after `GPSReader`.

`CompassWidget` is a self-contained `tk.Canvas` subclass. Callers invoke `set_bearing(deg)`
to update the heading; the widget redraws itself immediately. If `set_bearing(None)` is
called (no fix), the needle is hidden and "---" is shown at center.

```python
class CompassWidget(tk.Canvas):
    """
    A circular compass rose drawn on a tk.Canvas.
    Call set_bearing(degrees) to update the heading needle.
    """

    _CARDINALS = [("N", 0), ("E", 90), ("S", 180), ("W", 270)]
    _INTERCARDINALS = [("NE", 45), ("SE", 135), ("SW", 225), ("NW", 315)]

    def __init__(self, parent: tk.Widget, size: int = COMPASS_SIZE, **kwargs) -> None:
        super().__init__(
            parent,
            width=size,
            height=size,
            bg=COLOR_PANEL,
            highlightthickness=0,
            **kwargs,
        )
        self._size = size
        self._cx = size // 2
        self._cy = size // 2
        self._radius = self._cx - 12
        self._bearing: Optional[float] = None
        self._draw()

    def set_bearing(self, bearing: Optional[float]) -> None:
        """Set compass heading in degrees (0–360 true north) and redraw."""
        self._bearing = bearing
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        cx, cy, r = self._cx, self._cy, self._radius

        # Outer ring
        self.create_oval(cx - r, cy - r, cx + r, cy + r,
                         outline=COLOR_COMPASS_RING, width=2)

        # Tick marks (every 30°)
        for deg in range(0, 360, 30):
            rad = math.radians(deg - 90)
            x_outer = cx + r * math.cos(rad)
            y_outer = cy + r * math.sin(rad)
            inner_r = r - 8 if deg % 90 == 0 else r - 5
            x_inner = cx + inner_r * math.cos(rad)
            y_inner = cy + inner_r * math.sin(rad)
            self.create_line(x_inner, y_inner, x_outer, y_outer,
                             fill=COLOR_COMPASS_RING, width=1)

        # Cardinal labels
        label_r = r - 20
        for label, deg in self._CARDINALS:
            rad = math.radians(deg - 90)
            lx = cx + label_r * math.cos(rad)
            ly = cy + label_r * math.sin(rad)
            self.create_text(lx, ly, text=label,
                             fill=COLOR_COMPASS_RING,
                             font=("Helvetica", 10, "bold"))

        # Heading needle
        if self._bearing is not None:
            needle_r = r - 28
            rad = math.radians(self._bearing - 90)
            nx = cx + needle_r * math.cos(rad)
            ny = cy + needle_r * math.sin(rad)
            # Tail (opposite direction, shorter)
            tail_r = r - 55
            tx = cx - (tail_r * 0.4) * math.cos(rad)
            ty = cy - (tail_r * 0.4) * math.sin(rad)
            self.create_line(tx, ty, nx, ny,
                             fill=COLOR_NEEDLE, width=3, arrow=tk.LAST, arrowshape=(10, 12, 4))
            # Bearing text below center
            self.create_text(cx, cy + r - 18,
                             text=f"{self._bearing:.1f}\u00b0",
                             fill=COLOR_VALUE,
                             font=("Helvetica", 10, "bold"))
        else:
            self.create_text(cx, cy,
                             text="---",
                             fill=COLOR_LABEL,
                             font=("Helvetica", 14))
```

Files:
* `c:\Workspaces\GPS-Viewer\gps_viewer.py` — Add `CompassWidget` class

Success criteria:
* `CompassWidget` inherits `tk.Canvas`; accepts `size` parameter
* `set_bearing(None)` draws "---" without raising
* `set_bearing(0.0)` through `set_bearing(359.9)` all draw the needle at the correct angle
* Widget has no external state dependencies; can be tested standalone

Dependencies:
* Phase 1 complete (constants required: `COMPASS_SIZE`, color constants, `FONT_*`)

---

## Implementation Phase 5: GPSApp Main UI

<!-- parallelizable: false -->

### Step 5.1: Implement `GPSApp.__init__` and `_build_ui`

Add `GPSApp` class to `gps_viewer.py` after `CompassWidget`.

`GPSApp` owns the tkinter root window. `__init__` sets up the window, builds the UI via
`_build_ui()`, starts the `GPSReader` thread, and schedules the queue poll.

#### `__init__` method

```python
class GPSApp:
    """Main GPS Viewer application class."""

    def __init__(self, root: tk.Tk) -> None:
        self._root = root
        self._root.title("GPS Viewer")
        self._root.configure(bg=COLOR_BG)
        self._root.geometry(f"{WIN_WIDTH}x{WIN_HEIGHT}")
        self._root.resizable(False, False)

        self._queue: queue.Queue = queue.Queue()
        self._stop_event = threading.Event()
        self._data = GPSData()

        # StringVars for label widgets (avoids widget.config() lookups)
        self._sv = self._make_stringvars()

        self._build_ui()

        # Start GPS reader thread
        port = find_gps_port()
        self._reader = GPSReader(port, self._queue, self._stop_event)
        self._reader.start()

        # Keyboard and close bindings
        self._root.bind("<Escape>", self._on_escape)
        self._root.bind("q", lambda _e: self._on_close())
        self._root.protocol("WM_DELETE_WINDOW", self._on_close)

        # Begin polling
        self._root.after(POLL_INTERVAL_MS, self._poll_queue)
```

#### `_make_stringvars` helper

```python
    def _make_stringvars(self) -> dict:
        """Create one tk.StringVar per displayed field."""
        keys = [
            "latitude", "longitude", "altitude",
            "speed_kmh", "speed_knots", "true_course",
            "utc_time", "utc_date",
            "fix_status", "fix_type",
            "num_sats_used", "sats_in_view",
            "hdop", "vdop", "pdop",
            "mag_variation",
            "port_status",
        ]
        return {k: tk.StringVar(value="---") for k in keys}
```

#### `_build_ui` — layout

The window is divided into a title bar at the top, a two-column content area in the
middle, and a status/DOP bar at the bottom.

Layout grid (all inside `self._root`):

```
Row 0 (height ~40px): Title bar spanning full width
Row 1 (height ~360px):
    Column 0 (width ~480px): Position + Navigation panel (left)
    Column 1 (width ~320px): Compass panel (right)
Row 2 (height ~60px): Accuracy / DOP bar spanning full width
```

```python
    def _build_ui(self) -> None:
        self._root.rowconfigure(0, weight=0)
        self._root.rowconfigure(1, weight=1)
        self._root.rowconfigure(2, weight=0)
        self._root.columnconfigure(0, weight=1)
        self._root.columnconfigure(1, weight=0)

        self._build_title_bar()
        self._build_left_panel()
        self._build_compass_panel()
        self._build_status_bar()
```

#### `_build_title_bar`

```python
    def _build_title_bar(self) -> None:
        bar = tk.Frame(self._root, bg=COLOR_ACCENT, height=42)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew")
        bar.grid_propagate(False)

        tk.Label(bar, text="GPS VIEWER", font=FONT_TITLE,
                 bg=COLOR_ACCENT, fg=COLOR_TITLE).pack(side=tk.LEFT, padx=16, pady=8)

        status_lbl = tk.Label(bar, textvariable=self._sv["fix_status"],
                              font=FONT_STATUS, bg=COLOR_ACCENT, fg=COLOR_GOOD)
        status_lbl.pack(side=tk.RIGHT, padx=16, pady=8)
        self._fix_status_label = status_lbl
```

#### `_build_left_panel` — Position + Navigation fields

The left panel contains two sub-sections stacked vertically: **Position** (lat, lon, alt)
and **Navigation** (speed km/h, speed knots, course, time, date, magnetic variation).

Each field is a row of two labels: a muted label on the left, a bright StringVar-bound
value on the right. Use `grid()` within each frame for column alignment.

```python
    def _build_left_panel(self) -> None:
        frame = tk.Frame(self._root, bg=COLOR_BG)
        frame.grid(row=1, column=0, sticky="nsew", padx=(8, 4), pady=4)
        frame.columnconfigure(0, weight=0, minsize=160)
        frame.columnconfigure(1, weight=1)

        fields = [
            ("Latitude",          "latitude",     "°"),
            ("Longitude",         "longitude",    "°"),
            ("Altitude",          "altitude",     " m"),
            ("Speed",             "speed_kmh",    " km/h"),
            ("Speed",             "speed_knots",  " kts"),
            ("Course (true)",     "true_course",  "°"),
            ("UTC Time",          "utc_time",     ""),
            ("UTC Date",          "utc_date",     ""),
            ("Sats Used",         "num_sats_used",""),
            ("Sats in View",      "sats_in_view", ""),
            ("Mag Variation",     "mag_variation",""),
        ]

        for row_idx, (label_text, sv_key, unit) in enumerate(fields):
            tk.Label(frame, text=label_text + ":", font=FONT_LABEL,
                     bg=COLOR_BG, fg=COLOR_LABEL, anchor="w") \
                .grid(row=row_idx, column=0, sticky="w", padx=(4, 8), pady=2)

            val_frame = tk.Frame(frame, bg=COLOR_BG)
            val_frame.grid(row=row_idx, column=1, sticky="w", pady=2)
            tk.Label(val_frame, textvariable=self._sv[sv_key],
                     font=FONT_VALUE, bg=COLOR_BG, fg=COLOR_VALUE, anchor="w") \
                .pack(side=tk.LEFT)
            if unit:
                tk.Label(val_frame, text=unit, font=FONT_LABEL,
                         bg=COLOR_BG, fg=COLOR_LABEL) \
                    .pack(side=tk.LEFT)
```

#### `_build_compass_panel`

```python
    def _build_compass_panel(self) -> None:
        frame = tk.Frame(self._root, bg=COLOR_PANEL, width=320)
        frame.grid(row=1, column=1, sticky="nsew", padx=(4, 8), pady=4)
        frame.grid_propagate(False)
        frame.columnconfigure(0, weight=1)

        tk.Label(frame, text="HEADING", font=FONT_HEADER,
                 bg=COLOR_PANEL, fg=COLOR_COMPASS_RING).pack(pady=(10, 4))

        self._compass = CompassWidget(frame, size=COMPASS_SIZE)
        self._compass.pack(pady=4)

        tk.Label(frame, text="Fix Type", font=FONT_LABEL,
                 bg=COLOR_PANEL, fg=COLOR_LABEL).pack()
        tk.Label(frame, textvariable=self._sv["fix_type"],
                 font=FONT_VALUE, bg=COLOR_PANEL, fg=COLOR_VALUE).pack()
```

#### `_build_status_bar` — DOP values

```python
    def _build_status_bar(self) -> None:
        bar = tk.Frame(self._root, bg=COLOR_ACCENT, height=52)
        bar.grid(row=2, column=0, columnspan=2, sticky="ew")
        bar.grid_propagate(False)

        dop_fields = [
            ("HDOP", "hdop"), ("VDOP", "vdop"), ("PDOP", "pdop"),
        ]
        for label_text, sv_key in dop_fields:
            grp = tk.Frame(bar, bg=COLOR_ACCENT)
            grp.pack(side=tk.LEFT, padx=24, pady=6)
            tk.Label(grp, text=label_text, font=FONT_LABEL,
                     bg=COLOR_ACCENT, fg=COLOR_LABEL).pack(side=tk.LEFT, padx=(0, 4))
            tk.Label(grp, textvariable=self._sv[sv_key],
                     font=FONT_STATUS, bg=COLOR_ACCENT, fg=COLOR_VALUE).pack(side=tk.LEFT)

        tk.Label(bar, textvariable=self._sv["port_status"],
                 font=FONT_SMALL, bg=COLOR_ACCENT, fg=COLOR_LABEL) \
            .pack(side=tk.RIGHT, padx=12, pady=6)
```

Files:
* `c:\Workspaces\GPS-Viewer\gps_viewer.py` — Add `GPSApp` class with `__init__`, `_make_stringvars`, `_build_ui`, and all panel builder methods

Success criteria:
* Window renders at 800×480 with correct background colors
* All StringVars display "---" on startup before any GPS data arrives
* `CompassWidget` is embedded in the right panel
* Title bar, left panel, compass panel, and status bar all render without error

Dependencies:
* Phase 3 complete (requires `GPSReader`, `find_gps_port`, `GPSData`)
* Phase 4 complete (requires `CompassWidget`)

---

### Step 5.2: Implement `GPSApp._poll_queue` and `_update_display`

#### `_poll_queue`

```python
    def _poll_queue(self) -> None:
        """Drain the GPS queue and update the UI. Reschedule via after()."""
        latest: Optional[GPSData] = None
        error_msg: Optional[str] = None

        try:
            while True:
                item = self._queue.get_nowait()
                if isinstance(item, tuple) and item[0] == "error":
                    error_msg = item[1]
                elif isinstance(item, GPSData):
                    latest = item   # keep only the most recent snapshot per poll tick
        except queue.Empty:
            pass

        if error_msg:
            self._sv["port_status"].set(f"Error: {error_msg[:60]}")

        if latest is not None:
            self._data = latest
            self._update_display()

        self._root.after(POLL_INTERVAL_MS, self._poll_queue)
```

**Key design note:** Only the *last* `GPSData` item per poll tick drives a display update.
This prevents UI thrash when the queue backs up (e.g., >1 sentence per 100 ms tick).

#### `_update_display`

```python
    def _update_display(self) -> None:
        """Refresh all StringVars and compass from self._data."""
        d = self._data

        def fmt_float(val: Optional[float], decimals: int = 6) -> str:
            return f"{val:.{decimals}f}" if val is not None else "---"

        def fmt_dop(val: Optional[float]) -> str:
            return f"{val:.1f}" if val is not None else "---"

        # Position
        self._sv["latitude"].set(fmt_float(d.latitude, 6))
        self._sv["longitude"].set(fmt_float(d.longitude, 6))
        self._sv["altitude"].set(fmt_float(d.altitude, 1))

        # Velocity
        self._sv["speed_kmh"].set(fmt_float(d.speed_kmh, 1))
        self._sv["speed_knots"].set(fmt_float(d.speed_knots, 1))
        self._sv["true_course"].set(fmt_float(d.true_course, 1))

        # Time
        self._sv["utc_time"].set(d.utc_time.strftime("%H:%M:%S") if d.utc_time else "---")
        self._sv["utc_date"].set(str(d.utc_date) if d.utc_date else "---")

        # Fix status text and label color
        fix_label = FIX_TYPE_NAMES.get(d.fix_type, "Unknown")
        qual_label = FIX_QUALITY_NAMES.get(d.fix_quality, "Unknown")
        status_text = f"{fix_label}  |  {int(d.num_sats_used or 0)} sats"
        self._sv["fix_status"].set(status_text)
        self._sv["fix_type"].set(fix_label)
        fix_color = COLOR_GOOD if d.fix_type == "3" else COLOR_WARN if d.fix_type == "2" else COLOR_BAD
        self._fix_status_label.configure(fg=fix_color)

        # Satellites
        self._sv["num_sats_used"].set(str(d.num_sats_used))
        self._sv["sats_in_view"].set(str(d.sats_in_view))

        # DOP
        self._sv["hdop"].set(fmt_dop(d.hdop))
        self._sv["vdop"].set(fmt_dop(d.vdop))
        self._sv["pdop"].set(fmt_dop(d.pdop))

        # Magnetic variation
        if d.mag_variation and d.mag_var_dir:
            self._sv["mag_variation"].set(f"{d.mag_variation}° {d.mag_var_dir}")
        else:
            self._sv["mag_variation"].set("---")

        # Compass
        self._compass.set_bearing(d.true_course)
```

Files:
* `c:\Workspaces\GPS-Viewer\gps_viewer.py` — Add `_poll_queue` and `_update_display` methods to `GPSApp`

Success criteria:
* `_poll_queue` drains the full queue each tick without blocking
* `_update_display` updates all 14+ StringVars and the compass
* Fix status label changes color based on fix type
* No widget method is called from the `GPSReader` thread

Dependencies:
* Step 5.1 complete

---

### Step 5.3: Implement `GPSApp._on_close` and keyboard bindings

```python
    def _on_escape(self, _event=None) -> None:
        """Toggle fullscreen off on Escape (useful during development)."""
        if self._root.attributes("-fullscreen"):
            self._root.attributes("-fullscreen", False)
        else:
            self._on_close()

    def _on_close(self) -> None:
        """Stop the reader thread and destroy the root window."""
        self._stop_event.set()
        self._root.after(150, self._root.destroy)   # brief wait for thread to exit run()
```

**Design note:** `after(150, destroy)` gives the daemon thread ~150 ms to exit its read
loop after `stop_event.is_set()` returns True. The `timeout=1.0` on `serial.Serial` means
the thread will notice the stop event within at most 1 second even without the delay.

Files:
* `c:\Workspaces\GPS-Viewer\gps_viewer.py` — Add `_on_escape` and `_on_close` methods to `GPSApp`

Success criteria:
* ESC when fullscreen → exit fullscreen; ESC when windowed → close app
* `q` keypress → clean shutdown
* Window close button → clean shutdown
* `stop_event` is set before `destroy()` is called

Dependencies:
* Step 5.1 complete

---

## Implementation Phase 6: Entry Point and Fullscreen

<!-- parallelizable: false -->

### Step 6.1: Implement `if __name__ == "__main__"` block

Add the entry point at the bottom of `gps_viewer.py`:

```python
if __name__ == "__main__":
    root = tk.Tk()

    # Fullscreen on Raspberry Pi; windowed on desktop for development
    import sys
    is_pi = sys.platform == "linux" and os.path.exists("/proc/device-tree/model")
    if is_pi or "--fullscreen" in sys.argv:
        root.attributes("-fullscreen", True)

    app = GPSApp(root)
    root.mainloop()
```

**Raspberry Pi detection:** Checking `/proc/device-tree/model` is a reliable, read-only
test that does not require subprocess or any privilege. On any Pi it contains a string
like "Raspberry Pi 4 Model B Rev 1.4". On non-Pi Linux and Windows it does not exist.

**Command-line override:** `--fullscreen` argument forces fullscreen on any platform,
useful for testing the exact Pi layout on a development machine with an 800×480 window.

Files:
* `c:\Workspaces\GPS-Viewer\gps_viewer.py` — Add `__main__` block at end of file

Success criteria:
* `python gps_viewer.py` starts the application without error on desktop
* `python gps_viewer.py --fullscreen` enables fullscreen
* On Raspberry Pi, fullscreen is automatic
* No fullscreen on Windows/macOS during development (unless `--fullscreen` passed)

Dependencies:
* Phase 5 complete

---

## Implementation Phase 7: Validation

<!-- parallelizable: false -->

### Step 7.1: Run full project validation

```
cd c:\Workspaces\GPS-Viewer
python -m py_compile gps_viewer.py
pip install -r requirements.txt
python -c "import pynmea2, serial; print('imports OK')"
python -c "from gps_viewer import GPSData, find_gps_port, GPSReader, CompassWidget, GPSApp; print('classes OK')"
```

### Step 7.2: Fix minor validation issues

Apply direct fixes for any import errors, `NameError`, `AttributeError`, or missing
`import` statements discovered in Step 7.1. All such issues should be resolvable with
1–3 line edits.

### Step 7.3: Report blocking issues

When issues require more than minor fixes (e.g., `pynmea2` API changes, tkinter
version incompatibilities on Pi OS), document the issue and provide the user with
targeted research steps rather than attempting large-scale inline rewrites.

---

## Dependencies

* Python 3.9+ with stdlib: `tkinter`, `threading`, `queue`, `math`, `io`, `dataclasses`, `datetime`, `os`, `sys`
* `pyserial>=3.5` — `serial.Serial`, `serial.tools.list_ports`
* `pynmea2>=1.18.0` — `pynmea2.parse()`, sentence type classes (`GGA`, `RMC`, `GSA`, `GSV`, `VTG`)
* Raspberry Pi OS: `sudo apt install python3-tk` (tkinter system package)
* Hardware: VK-162 USB GPS Dongle; user must be in `dialout` group on Linux

## Success Criteria

* `python -m py_compile gps_viewer.py` exits with code 0
* All 14 required GPS fields have `StringVar`-bound display labels with correct update logic
* `GPSReader` never calls any tkinter widget method directly
* `CompassWidget` redraws correctly for any heading 0–360° and for `None` (no fix)
* Application exits cleanly on ESC, `q` keypress, and window close
* Single-file implementation requiring only `requirements.txt` for dependencies
