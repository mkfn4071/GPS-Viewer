<!-- markdownlint-disable-file -->
# Task Research: GPS Viewer — Raspberry Pi Native Python Application

A native Python application that reads live NMEA 0183 data from a VK-162 USB GPS Dongle
and displays all GPS telemetry in real-time on a tkinter UI sized for the Raspberry Pi
official 7" touchscreen (800×480).

## Task Implementation Requests

* Create `c:\Workspaces\GPS-Viewer\gps_viewer.py` — the single-file application
* Create `c:\Workspaces\GPS-Viewer\requirements.txt` — pinned dependencies

## Scope and Success Criteria

* Scope: Hardware interface (VK-162 serial), NMEA parsing (pynmea2), native tkinter UI
* Assumptions: Python 3.9+, Raspberry Pi OS (Debian Bullseye/Bookworm), u-blox 7 CDC-ACM device
* Success Criteria:
  * Auto-detects the VK-162 by USB VID/PID `1546:01A7` via `serial.tools.list_ports`
  * Falls back to `/dev/ttyACM0` at 9600 baud when auto-detect fails
  * Parses GGA, RMC, GSA, GSV, VTG, GLL sentences in a background daemon thread
  * Pushes parsed data to the main thread via `queue.Queue` (thread-safe)
  * UI polls the queue with `after(100, ...)` every 100 ms
  * Displays all meaningful GPS fields in a readable, touch-friendly layout
  * Draws a compass rose on a Canvas widget using the RMC true course bearing
  * Application runs fullscreen on 800×480 and exits cleanly

## Outline

1. Hardware: VK-162 USB GPS Dongle (u-blox 7 chipset)
2. NMEA 0183 Protocol — sentence field reference
3. Python libraries — `pyserial`, `pynmea2`, `serial.tools.list_ports`
4. tkinter UI architecture — threading model, Canvas compass, `after()` pattern
5. Raspberry Pi 7" display — sizing and fullscreen
6. Project structure and implementation plan

---

## Research Executed

### File Analysis — Workspace Conventions

* [LogViewer/mlg_log_viewer.py](../../../../LogViewer/mlg_log_viewer.py)
  * Lines 1–30: Single-file Python application, tkinter + ttk, `threading`, `queue`, `PIL`
  * Uses `threading.Thread(target=..., daemon=True)` for background work
  * Uses `queue.Queue()` to pass data to the UI; UI calls `after()` to drain it
  * `matplotlib` embedded via `FigureCanvasTkAgg` for charts; not needed here
  * Single `.py` file, `requirements.txt`, `README.md` at project root
* [LogViewer/requirements.txt](../../../../LogViewer/requirements.txt)
  * Minimal: only non-stdlib dependencies listed, one per line with `>=` version pins
  * Comment header explains each dependency and installation instructions
* [Budget-App/finances/requirements.txt](../../../../Budget-App/finances/requirements.txt)
  * Single dependency `flask>=2.0.0`; confirms minimal, direct-dependency style

### Project Structure Convention (verified from workspace)

```text
GPS-Viewer/
├── gps_viewer.py          # single application file
├── requirements.txt       # pyserial, pynmea2
└── README.md              # optional
```

### External Research

* **devicehunt.com** `https://devicehunt.com/view/type/usb/vendor/1546/device/01A7`
  * Confirmed: USB VID = `1546` (U-Blox AG), PID = `01A7` (u-blox 7)
  * HWID string on Windows: `USB\VID_1546&PID_01A7`
  * On Linux, `serial.tools.list_ports` reports `USB VID:PID=1546:01A7`

* **Amazon VK-162 product page** `https://www.amazon.com/dp/B01EROIUEW`
  * Confirmed: u-blox 7 chipset, WAAS-capable, IPX6 waterproof
  * Works on Raspberry Pi, Linux, Windows — plug-and-play
  * Verified in customer reviews: works on Linux with gpsd / pyserial at 9600 baud
  * Chrony / Raspberry Pi usage confirmed by multiple verified purchasers

* **pynmea2 GitHub** `https://github.com/Knio/pynmea2`
  * `pynmea2.parse(line)` returns a typed `NMEASentence` subclass
  * GGA, RMC, GSA, GSV, VTG, GLL all implemented as `TalkerSentence` subclasses
  * `msg.latitude` / `msg.longitude` convenience properties return float decimal degrees
  * Exception types: `pynmea2.ParseError`, `pynmea2.ChecksumError`
  * `checksums='check'` is the default; set `'my_data_is_corrupt'` to accept all
  * pySerial example uses `io.TextIOWrapper(io.BufferedRWPair(ser, ser))` for line reads

* **pynmea2 talker.py** (raw source)
  * GGA, RMC, GSA, GSV, VTG, GLL field definitions confirmed (see below)

* **pyserial docs** `https://pyserial.readthedocs.io/en/latest/tools.html`
  * `serial.tools.list_ports.comports()` returns `ListPortInfo` objects
  * `ListPortInfo.vid` (int), `.pid` (int), `.device` (string path like `/dev/ttyACM0`)
  * `serial.tools.list_ports.grep(regexp)` — search by regex against name/description/hwid
  * Use `grep('1546:01A7')` to find the VK-162 specifically

---

## Key Discoveries

### VK-162 Hardware Details

| Property | Value |
|---|---|
| Chipset | u-blox 7 (UBX-G7020-KT) |
| USB Vendor ID | `0x1546` (1546 decimal) — U-Blox AG |
| USB Product ID | `0x01A7` (423 decimal) |
| Linux driver | `cdc_acm` (kernel module, built-in since kernel 3.x) |
| Device path | `/dev/ttyACM0` (first device); may be `ttyACM1` if conflict |
| Baud rate | 9600 (NMEA default; u-blox 7 default) |
| Data bits | 8, no parity, 1 stop bit (8N1) |
| Output rate | 1 Hz (1 position fix per second) |
| NMEA sentences | GGA, RMC, GSA, GSV (×N messages), VTG, GLL |
| Cold start TTFF | ~30 s (with clear sky); warm start ~1 s |
| Linux group | User must be in `dialout` group: `sudo usermod -aG dialout $USER` |

**Port auto-detection code pattern:**

```python
from serial.tools import list_ports

def find_gps_port() -> str:
    """Return the serial device path for the VK-162 (u-blox 7)."""
    for port in list_ports.comports():
        if port.vid == 0x1546 and port.pid == 0x01A7:
            return port.device
    return "/dev/ttyACM0"  # fallback
```

### NMEA 0183 Sentence Field Reference (verified from pynmea2 talker.py)

#### GGA — Global Positioning System Fix Data (primary position sentence)

```
$GPGGA,184353.07,1929.045,S,02410.506,E,1,04,2.6,100.00,M,-33.9,M,,0000*6D
```

| pynmea2 attribute | Type | Description |
|---|---|---|
| `msg.timestamp` | `datetime.time` | UTC time of fix (hhmmss.ss) |
| `msg.lat` | `str` | Raw latitude in DDDMM.MMMM |
| `msg.lat_dir` | `str` | `'N'` or `'S'` |
| `msg.lon` | `str` | Raw longitude in DDDMM.MMMM |
| `msg.lon_dir` | `str` | `'E'` or `'W'` |
| `msg.latitude` | `float` | Decimal degrees (signed, negative = S) |
| `msg.longitude` | `float` | Decimal degrees (signed, negative = W) |
| `msg.gps_qual` | `int` | 0=invalid, 1=GPS fix, 2=DGPS |
| `msg.num_sats` | `str` | Satellites used in fix (e.g. `'04'`) |
| `msg.horizontal_dil` | `str` | HDOP value (horizontal dilution of precision) |
| `msg.altitude` | `float` | Altitude above mean sea level (meters) |
| `msg.altitude_units` | `str` | Always `'M'` (meters) |
| `msg.geo_sep` | `str` | Geoidal separation (meters) |
| `msg.age_gps_data` | `str` | Age of DGPS data (seconds); empty if no DGPS |
| `msg.ref_station_id` | `str` | DGPS reference station ID |

#### RMC — Recommended Minimum Specific GPS Data (speed and course)

```
$GPRMC,184353.07,A,1929.045,S,02410.506,E,0.0,360.0,300426,,,A*1F
```

| pynmea2 attribute | Type | Description |
|---|---|---|
| `msg.timestamp` | `datetime.time` | UTC time |
| `msg.status` | `str` | `'A'` = active/valid, `'V'` = void/no fix |
| `msg.latitude` | `float` | Decimal degrees |
| `msg.longitude` | `float` | Decimal degrees |
| `msg.spd_over_grnd` | `float` | Speed over ground in **knots** |
| `msg.true_course` | `float` | True course/heading in degrees (0–360) |
| `msg.datestamp` | `datetime.date` | UTC date |
| `msg.mag_variation` | `str` | Magnetic variation (degrees) |
| `msg.mag_var_dir` | `str` | `'E'` or `'W'` |
| `msg.mode_indicator` | `str` | `'A'`=Autonomous, `'D'`=DGPS, `'N'`=No fix |

**Speed conversion:** `speed_kmh = msg.spd_over_grnd * 1.852`

#### GSA — GPS DOP and Active Satellites (fix quality)

```
$GPGSA,A,3,04,05,,09,12,,,24,,,,2.5,1.3,2.1*39
```

| pynmea2 attribute | Type | Description |
|---|---|---|
| `msg.mode` | `str` | `'A'`=Automatic (auto 2D/3D), `'M'`=Manual |
| `msg.mode_fix_type` | `str` | `'1'`=No fix, `'2'`=2D fix, `'3'`=3D fix |
| `msg.sv_id01`…`sv_id12` | `str` | Satellite PRN IDs used in fix (up to 12) |
| `msg.pdop` | `str` | PDOP — positional dilution of precision |
| `msg.hdop` | `str` | HDOP — horizontal dilution of precision |
| `msg.vdop` | `str` | VDOP — vertical dilution of precision |

#### GSV — Satellites in View

```
$GPGSV,3,1,11,03,03,111,00,04,15,270,00,06,01,010,00,13,06,292,00*74
```

| pynmea2 attribute | Type | Description |
|---|---|---|
| `msg.num_messages` | `str` | Total number of GSV messages in this cycle |
| `msg.msg_num` | `str` | Message number (1..N) |
| `msg.num_sv_in_view` | `str` | Total satellites in view |
| `msg.sv_prn_num_1`…`_4` | `str` | PRN number for each satellite (up to 4 per msg) |
| `msg.elevation_deg_1`…`_4` | `str` | Elevation in degrees (0–90) |
| `msg.azimuth_1`…`_4` | `str` | Azimuth from true north (0–359) |
| `msg.snr_1`…`_4` | `str` | SNR in dB (00–99); empty = not tracking |

**Note:** Multiple GSV messages arrive per cycle. Accumulate `num_sv_in_view` from the
first message in each cycle.

#### VTG — Track Made Good and Ground Speed

```
$GPVTG,054.7,T,034.4,M,005.5,N,010.2,K,A*27
```

| pynmea2 attribute | Type | Description |
|---|---|---|
| `msg.true_track` | `float` | True track made good (degrees) |
| `msg.mag_track` | `Decimal` | Magnetic track made good (degrees) |
| `msg.spd_over_grnd_kts` | `Decimal` | Speed over ground in knots |
| `msg.spd_over_grnd_kmph` | `float` | Speed over ground in **km/h** |
| `msg.faa_mode` | `str` | FAA mode indicator |

#### GLL — Geographic Position, Latitude/Longitude

```
$GPGLL,1929.045,S,02410.506,E,184353.07,A,A*6D
```

| pynmea2 attribute | Type | Description |
|---|---|---|
| `msg.latitude` | `float` | Decimal degrees |
| `msg.longitude` | `float` | Decimal degrees |
| `msg.timestamp` | `datetime.time` | UTC time |
| `msg.status` | `str` | `'A'`=valid, `'V'`=invalid |

### Python Libraries

#### pyserial

```python
import serial

ser = serial.Serial(
    port="/dev/ttyACM0",
    baudrate=9600,
    timeout=1.0          # seconds; None blocks forever
)
# Always use a context manager or explicit close()
```

#### pynmea2 — Parsing Pattern

```python
import io
import serial
import pynmea2

ser = serial.Serial("/dev/ttyACM0", 9600, timeout=1.0)
sio = io.TextIOWrapper(io.BufferedRWPair(ser, ser))

while True:
    try:
        line = sio.readline()
        msg = pynmea2.parse(line)
        print(type(msg).__name__, repr(msg))
    except serial.SerialException as e:
        break          # device disconnected
    except pynmea2.ParseError:
        continue       # malformed sentence; skip
```

**Sentence type identification:**

```python
msg = pynmea2.parse(line)
if isinstance(msg, pynmea2.GGA):
    lat = msg.latitude        # float decimal degrees
    lon = msg.longitude
    alt = msg.altitude        # float, meters
    sats = msg.num_sats       # str
    qual = msg.gps_qual       # int: 0=none, 1=GPS, 2=DGPS
elif isinstance(msg, pynmea2.RMC):
    if msg.status == 'A':
        speed_kmh = msg.spd_over_grnd * 1.852
        heading = msg.true_course   # float degrees
elif isinstance(msg, pynmea2.GSA):
    fix_type = msg.mode_fix_type    # '1','2','3'
    hdop = float(msg.hdop or 99)
elif isinstance(msg, pynmea2.GSV):
    total_sats_visible = int(msg.num_sv_in_view or 0)
elif isinstance(msg, pynmea2.VTG):
    speed_kmh = msg.spd_over_grnd_kmph  # float
```

**Talker prefixes:** The VK-162 emits `$GP...` prefix sentences (GPS only). Some u-blox
devices also emit `$GN...` (GNSS combined) and `$GL...` (GLONASS). pynmea2 handles all
talkers automatically — the sentence type class is determined by the three-letter type
code, not the two-letter talker.

### Threading Model

The workspace pattern in `LogViewer/mlg_log_viewer.py` (lines 1–30) uses the canonical
approach:

1. **Main thread** owns the tkinter `root` and all widgets.
2. **Background thread** reads from the serial port, is marked `daemon=True` so it dies
   with the process.
3. **`queue.Queue`** is the only communication channel. The reader thread calls
   `q.put(data)` and never touches widgets.
4. **`root.after(100, poll_queue)`** schedules `poll_queue` to run every 100 ms on the
   main thread. `poll_queue` drains the queue and updates labels/canvas.

```python
import threading
import queue

gps_queue: queue.Queue = queue.Queue()

def serial_reader(port: str, baud: int, q: queue.Queue, stop_event: threading.Event):
    """Background thread: reads NMEA sentences and pushes parsed dicts to queue."""
    import io, serial, pynmea2
    try:
        ser = serial.Serial(port, baud, timeout=1.0)
        sio = io.TextIOWrapper(io.BufferedRWPair(ser, ser))
        while not stop_event.is_set():
            try:
                line = sio.readline()
                msg = pynmea2.parse(line)
                q.put(msg)         # push to UI thread
            except pynmea2.ParseError:
                continue
            except serial.SerialException:
                q.put(None)        # signal disconnect
                break
    except serial.SerialException as e:
        q.put(("error", str(e)))

stop_event = threading.Event()
thread = threading.Thread(target=serial_reader, args=("/dev/ttyACM0", 9600, gps_queue, stop_event), daemon=True)
thread.start()

def poll_queue():
    try:
        while True:
            msg = gps_queue.get_nowait()
            update_ui(msg)
    except queue.Empty:
        pass
    root.after(100, poll_queue)  # re-schedule

root.after(100, poll_queue)
root.mainloop()
stop_event.set()
```

### tkinter UI Architecture

#### Root window setup for 800×480 touchscreen

```python
import tkinter as tk
from tkinter import ttk

root = tk.Tk()
root.title("GPS Viewer")
root.geometry("800x480")
root.configure(bg="#1a1a2e")

# Fullscreen on Raspberry Pi:
root.attributes("-fullscreen", True)

# Allow ESC to exit fullscreen during development:
root.bind("<Escape>", lambda e: root.attributes("-fullscreen", False))
root.bind("q", lambda e: root.destroy())
```

#### Canvas Compass Rose

The compass rose is drawn on a `tk.Canvas` widget using trigonometry to position the
needle based on the current `true_course` from RMC.

```python
import math

COMPASS_SIZE = 160   # canvas width/height in pixels
CENTER = COMPASS_SIZE // 2
RADIUS = CENTER - 10

compass_canvas = tk.Canvas(root, width=COMPASS_SIZE, height=COMPASS_SIZE,
                            bg="#16213e", highlightthickness=0)

def draw_compass(bearing_deg: float):
    compass_canvas.delete("all")
    # Outer ring
    compass_canvas.create_oval(10, 10, COMPASS_SIZE - 10, COMPASS_SIZE - 10,
                                outline="#4ecdc4", width=2)
    # Cardinal labels
    for label, angle in [("N", 0), ("E", 90), ("S", 180), ("W", 270)]:
        rad = math.radians(angle - 90)
        lx = CENTER + (RADIUS - 15) * math.cos(rad)
        ly = CENTER + (RADIUS - 15) * math.sin(rad)
        compass_canvas.create_text(lx, ly, text=label, fill="#4ecdc4", font=("Helvetica", 10, "bold"))
    # Bearing needle (red = forward)
    rad = math.radians(bearing_deg - 90)
    nx = CENTER + (RADIUS - 25) * math.cos(rad)
    ny = CENTER + (RADIUS - 25) * math.sin(rad)
    compass_canvas.create_line(CENTER, CENTER, nx, ny, fill="#e94560", width=3, arrow=tk.LAST)
    # Bearing value text
    compass_canvas.create_text(CENTER, CENTER + RADIUS - 8,
                                text=f"{bearing_deg:.1f}°", fill="#ffffff",
                                font=("Helvetica", 9))
```

#### Layout Strategy for 800×480

Use a two-column grid or frame layout:

```
┌────────────────────────────────────────────────────────────────┐
│  GPS VIEWER                        [STATUS: 3D FIX | 8 sats]  │  ← title bar, row 0
├──────────────────────────────┬─────────────────────────────────┤
│  Latitude:  -19.484083°      │   ┌─────────────────────────┐   │
│  Longitude: 24.175100°       │   │    COMPASS ROSE         │   │
│  Altitude:  100.0 m          │   │       (canvas)          │   │
│  Speed:     10.2 km/h        │   └─────────────────────────┘   │
│  Course:    054.7°           │                                  │
│  Time (UTC):18:43:53         │   Heading: 054.7°  (true)       │
│  Date:      2026-04-30       │                                  │
├──────────────────────────────┴─────────────────────────────────┤
│  HDOP: 1.3  PDOP: 2.5  VDOP: 2.1  Fix: 3D  Sats in view: 11  │  ← bottom bar
└────────────────────────────────────────────────────────────────┘
```

Touch-friendly minimum font sizes: labels 14pt, values 16–18pt bold.

#### Font and Color Recommendations for Dark Theme (Pi touchscreen)

```python
FONT_LABEL = ("Helvetica", 13)
FONT_VALUE = ("Helvetica", 16, "bold")
FONT_TITLE = ("Helvetica", 18, "bold")

COLOR_BG     = "#1a1a2e"   # dark navy
COLOR_PANEL  = "#16213e"   # slightly lighter panels
COLOR_ACCENT = "#4ecdc4"   # cyan/teal labels
COLOR_VALUE  = "#ffffff"   # white values
COLOR_GOOD   = "#2ecc71"   # green — valid fix
COLOR_WARN   = "#f39c12"   # amber — marginal
COLOR_BAD    = "#e74c3c"   # red — no fix
```

### Raspberry Pi Display Considerations

| Property | Value |
|---|---|
| Display | Official Raspberry Pi 7" Touchscreen |
| Resolution | 800 × 480 pixels |
| Interface | DSI (ribbon cable to Pi header) |
| Touch | 10-point capacitive |
| Framebuffer | `/dev/fb0`; X11 or Wayland both work |
| Python fullscreen | `root.attributes("-fullscreen", True)` |
| Touch events | tkinter receives standard mouse events from the touchscreen driver |
| DPI | ~133 PPI; use minimum 14pt fonts for comfortable touch use |

**Raspberry Pi OS environment variables** — on Raspberry Pi OS Lite or headless, set
`DISPLAY=:0` before running; on desktop it is set automatically.

---

## Technical Scenarios

### Serial Port Auto-Detection

**Requirements:** Application must work without hardcoded paths; warn user if device not found.

**Preferred Approach:**

1. Enumerate ports with `serial.tools.list_ports.comports()`
2. Match `vid == 0x1546 and pid == 0x01A7`
3. Fall back to `/dev/ttyACM0` with a logged warning
4. Present error in UI if port cannot be opened

```python
from serial.tools import list_ports

VK162_VID = 0x1546
VK162_PID = 0x01A7

def find_gps_port() -> str:
    for port in list_ports.comports():
        if port.vid == VK162_VID and port.pid == VK162_PID:
            return port.device
    return "/dev/ttyACM0"
```

#### Considered Alternatives

* **`/dev/serial/by-id/` symlinks** — stable names but only exist after udev rule setup
* **`gpsd` daemon** — adds complexity; unnecessary for a single-consumer reader
* **Environment variable override** — `GPS_PORT` env var as fallback for testing on non-Pi

---

### Threading and Queue Pattern

**Requirements:** No GUI freeze; serial read is blocking; UI must remain responsive.

**Preferred Approach:** Background daemon thread + `queue.Queue` + `after(100)` polling.

This is the exact pattern used in the existing `LogViewer` workspace project
(see [mlg_log_viewer.py](../../../../LogViewer/mlg_log_viewer.py), lines 14–15).

Key rules:
* Never call tkinter widget methods from the background thread
* Use `queue.Queue.put_nowait()` in the reader; `get_nowait()` in the UI poller
* Drain the entire queue each `after()` tick to handle bursts (1 Hz GPS = ~6 sentences/tick)
* Signal disconnect by putting `None` or a sentinel object

#### Considered Alternatives

* **`threading.Event` + polling** — less clean; polling the shared state risks race conditions
* **`tkinter.after_idle()`** — fires as fast as possible; wastes CPU for 1 Hz GPS data
* **`asyncio`** — overly complex; tkinter has its own event loop

---

### Satellite SNR Bar Chart (optional enhancement)

**Requirements:** Visual indicator of satellite signal quality.

**Preferred Approach:** Draw SNR bars on a secondary Canvas widget using GSV data.

```python
def draw_snr_bars(canvas: tk.Canvas, satellites: list[dict]):
    """
    satellites: [{"prn": "04", "snr": "45", "elev": "15", "az": "270"}, ...]
    """
    canvas.delete("all")
    bar_width = 18
    max_snr = 50
    h = int(canvas.cget("height"))
    for i, sat in enumerate(satellites[:12]):
        snr = int(sat.get("snr") or 0)
        bar_h = int((snr / max_snr) * (h - 30))
        x = 5 + i * (bar_width + 4)
        color = "#2ecc71" if snr >= 30 else "#f39c12" if snr >= 15 else "#e74c3c"
        canvas.create_rectangle(x, h - 20 - bar_h, x + bar_width, h - 20, fill=color, outline="")
        canvas.create_text(x + bar_width // 2, h - 10, text=sat["prn"], fill="#aaa", font=("Helvetica", 7))
```

---

## Complete Implementation Reference

### `requirements.txt`

```
# GPS Viewer — Python Dependencies
# Python 3.9+ required
#
# Install with:
#   pip install -r requirements.txt

# Serial port communication
pyserial>=3.5

# NMEA 0183 sentence parsing
pynmea2>=1.18.0
```

### `gps_viewer.py` — Top-Level Structure

```python
"""
GPS Viewer

Real-time GPS data display for the VK-162 USB GPS Dongle (u-blox 7)
on a Raspberry Pi with the official 7" touchscreen (800x480).

Author: ...
"""

import io
import math
import queue
import threading
from datetime import datetime
from typing import Optional

import pynmea2
import serial
from serial.tools import list_ports
import tkinter as tk
from tkinter import ttk

# ── Constants ──────────────────────────────────────────────────────────────────
VK162_VID = 0x1546
VK162_PID = 0x01A7
DEFAULT_PORT = "/dev/ttyACM0"
BAUD_RATE = 9600
POLL_INTERVAL_MS = 100   # UI queue poll interval

# ── Port detection ─────────────────────────────────────────────────────────────
def find_gps_port() -> str: ...

# ── GPS data state ─────────────────────────────────────────────────────────────
class GpsState:
    """Mutable GPS data snapshot updated by the UI thread from queue messages."""
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    altitude: Optional[float] = None
    speed_kmh: Optional[float] = None
    true_course: Optional[float] = None
    fix_quality: int = 0
    fix_type: str = "1"    # from GSA mode_fix_type
    num_sats: str = "0"
    hdop: str = "--"
    pdop: str = "--"
    vdop: str = "--"
    sats_in_view: int = 0
    timestamp: Optional[datetime] = None
    datestamp: Optional[str] = None
    status: str = "No Fix"

# ── Background serial reader ───────────────────────────────────────────────────
def serial_reader(port: str, baud: int, q: queue.Queue, stop: threading.Event): ...

# ── UI ─────────────────────────────────────────────────────────────────────────
class GpsViewerApp:
    def __init__(self, root: tk.Tk): ...
    def _build_ui(self): ...
    def _poll_queue(self): ...
    def _update_display(self): ...
    def _draw_compass(self): ...
    def _draw_snr_bars(self): ...

# ── Entry point ────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    root = tk.Tk()
    app = GpsViewerApp(root)
    root.mainloop()
```

### Pitfalls and Known Issues

| Issue | Cause | Mitigation |
|---|---|---|
| `PermissionError: /dev/ttyACM0` | User not in `dialout` group | `sudo usermod -aG dialout $USER` + logout |
| `serial.SerialException: device reports readiness` | Device just plugged in; CDC-ACM needs ~500 ms | Retry loop with `time.sleep(0.5)` |
| Empty `msg.true_course` | RMC course is empty when speed < 0.1 knots | Guard: `if msg.true_course is not None` |
| Multiple GSV messages per cycle | GSV splits sats across up to 4 messages | Collect all, use `num_sv_in_view` from first |
| `ParseError` on first line after connect | First read may be mid-sentence | Catch and continue in reader loop |
| tkinter `TclError` on shutdown | UI destroyed before `after()` fires | Catch `tk.TclError` in poll; test `root.winfo_exists()` |
| High CPU if polling too fast | `after(10)` on a 1 Hz signal | Use `after(100)` — 10 Hz is more than sufficient |

---

## Actionable Next Steps

1. Create `c:\Workspaces\GPS-Viewer\requirements.txt` using the template above
2. Create `c:\Workspaces\GPS-Viewer\gps_viewer.py`:
   - Implement `find_gps_port()` with VID/PID auto-detection
   - Implement `GpsState` dataclass
   - Implement `serial_reader()` background thread function
   - Implement `GpsViewerApp` with tkinter grid layout
   - Implement `draw_compass()` using Canvas trigonometry
   - Wire `after(100, poll_queue)` to drain queue and update UI
3. Test on desktop with a simulated NMEA file piped through a virtual serial port
4. Deploy to Raspberry Pi: `pip install -r requirements.txt`, run with `python gps_viewer.py`
5. Add `DISPLAY=:0` launcher script for autostart via `rc.local` or systemd unit
