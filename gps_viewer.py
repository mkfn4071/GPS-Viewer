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

import collections
import dataclasses
import io
import json
import math
import os
import queue
import sqlite3
import threading
import time
from datetime import date
from datetime import datetime
from datetime import time as dt_time
from typing import Optional

import pynmea2
import requests
import serial
from serial.tools import list_ports
import tkinter as tk
import tkintermapview
from pathlib import Path

# ── Hardware ───────────────────────────────────────────────────────────────────
VK162_VID: int = 0x1546        # U-Blox AG
VK162_PID: int = 0x01A7        # u-blox 7 CDC-ACM
DEFAULT_PORT: str = os.environ.get("GPS_PORT", "/dev/ttyACM0")
BAUD_RATE: int = 9600

# ── UI timing ─────────────────────────────────────────────────────────────────
POLL_INTERVAL_MS: int = 100    # queue drain interval (ms)

# ── Window ─────────────────────────────────────────────────────────────────────
WIN_WIDTH: int = 900
WIN_HEIGHT: int = 680

# ── Colors ─────────────────────────────────────────────────────────────────────
COLOR_BG: str     = "#1a1a2e"   # dark navy background
COLOR_PANEL: str  = "#16213e"   # panel backgrounds
COLOR_ACCENT: str = "#0f3460"   # accent / header bars
COLOR_VALUE: str  = "#00d4ff"   # bright cyan data values
COLOR_LABEL: str  = "#8892b0"   # muted label text
COLOR_GOOD: str   = "#00ff88"   # green — valid fix
COLOR_WARN: str   = "#ffcc00"   # amber — marginal / 2D fix
COLOR_BAD: str    = "#ff4444"   # red — no fix
COLOR_COMPASS_RING: str = "#4ecdc4"   # teal compass ring
COLOR_NEEDLE: str = "#e94560"   # red heading needle
COLOR_TITLE: str  = "#e0e0e0"   # light titles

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

# ── Map ────────────────────────────────────────────────────────────────────────
MAP_DB_PATH: str = str(Path(__file__).parent / "offline_tiles.db")
MAP_TILE_SERVER: str = "https://a.tile.openstreetmap.org/{z}/{x}/{y}.png"
MAP_ZOOM_DEFAULT: int = 14
SAVED_ROUTES_DIR: Path = Path(__file__).parent / "saved_routes"
MAP_ZOOM_MAX: int = 17

# ── Analytics / DB ─────────────────────────────────────────────────────────────
GPS_DB_PATH: str = str(Path(__file__).parent / "gps_tracks.db")
DB_WRITE_INTERVAL_S: float = 5.0   # seconds between track_point inserts
MIN_MOVE_M: float = 3.0             # minimum movement to trigger a write
AUTO_TRIP_GAP_S: float = 900.0      # 15 min gap → auto-start new trip
CHART_POINTS: int = 200             # rolling window for canvas charts


# ─────────────────────────────────────────────────────────────────────────────
# Data Model
# ─────────────────────────────────────────────────────────────────────────────

@dataclasses.dataclass
class GPSData:
    """Snapshot of all GPS fields parsed from a single NMEA update cycle."""

    # ── Position ───────────────────────────────────────────────────────────────
    latitude: Optional[float] = None          # decimal degrees, negative = S
    longitude: Optional[float] = None         # decimal degrees, negative = W
    altitude: Optional[float] = None          # meters above MSL (GGA)

    # ── Velocity ───────────────────────────────────────────────────────────────
    speed_knots: Optional[float] = None       # knots (RMC spd_over_grnd)
    speed_kmh: Optional[float] = None         # km/h (VTG preferred; RMC * 1.852 fallback)
    true_course: Optional[float] = None       # degrees true (RMC / VTG)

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


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return great-circle distance in metres between two WGS-84 points."""
    R = 6_371_000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


# ─────────────────────────────────────────────────────────────────────────────
# Port Detection
# ─────────────────────────────────────────────────────────────────────────────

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
    # Also check description-based fallback for compatible devices
    for port_info in list_ports.comports():
        desc = (port_info.description or "").lower()
        if any(kw in desc for kw in ("gps", "u-blox", "gnss")):
            return port_info.device
    return DEFAULT_PORT


# ─────────────────────────────────────────────────────────────────────────────
# Analytics Manager
# ─────────────────────────────────────────────────────────────────────────────

class AnalyticsManager:
    """
    Manages SQLite persistence for GPS track data and trip odometry.
    All public methods are safe to call from the main (UI) thread only.
    """

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._conn: Optional[sqlite3.Connection] = None
        self._current_trip_id: Optional[int] = None
        self._trip_distance_m: float = 0.0
        self._total_distance_m: float = 0.0
        self._last_lat: Optional[float] = None
        self._last_lon: Optional[float] = None
        self._last_write_time: float = 0.0
        self._last_point_time: Optional[float] = None  # unix ts of last recorded point
        self._trip_max_speed: float = 0.0
        self._trip_speed_sum: float = 0.0
        self._trip_speed_count: int = 0
        self._open_db()

    def _open_db(self) -> None:
        """Open (or create) the database and ensure schema exists."""
        try:
            self._conn = sqlite3.connect(self._db_path, check_same_thread=True)
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript("""
                CREATE TABLE IF NOT EXISTS trips (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    name            TEXT,
                    started_at      TEXT,
                    ended_at        TEXT,
                    distance_m      REAL DEFAULT 0,
                    max_speed_kmh   REAL DEFAULT 0,
                    avg_speed_kmh   REAL DEFAULT 0,
                    point_count     INTEGER DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS track_points (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    trip_id     INTEGER REFERENCES trips(id),
                    recorded_at TEXT,
                    latitude    REAL,
                    longitude   REAL,
                    altitude_m  REAL,
                    speed_kmh   REAL,
                    course_deg  REAL,
                    fix_type    TEXT,
                    hdop        REAL,
                    num_sats    INTEGER
                );
                CREATE TABLE IF NOT EXISTS odometer (
                    id               INTEGER PRIMARY KEY,
                    total_distance_m REAL DEFAULT 0
                );
                INSERT OR IGNORE INTO odometer (id, total_distance_m) VALUES (1, 0);
            """)
            self._conn.commit()
            # Load persisted odometer
            row = self._conn.execute("SELECT total_distance_m FROM odometer WHERE id=1").fetchone()
            self._total_distance_m = row[0] if row else 0.0
        except Exception:
            self._conn = None

    def start_trip(self, name: Optional[str] = None) -> int:
        """Create a new trip row and return its id."""
        if self._conn is None:
            return -1
        # End previous trip first
        self._end_current_trip()
        now = datetime.utcnow().isoformat(timespec="seconds")
        trip_num = (self._conn.execute("SELECT COUNT(*) FROM trips").fetchone()[0] or 0) + 1
        trip_name = name or f"Trip {trip_num}"
        cur = self._conn.execute(
            "INSERT INTO trips (name, started_at) VALUES (?, ?)",
            (trip_name, now),
        )
        self._conn.commit()
        self._current_trip_id = cur.lastrowid
        self._trip_distance_m = 0.0
        self._last_lat = None
        self._last_lon = None
        self._last_write_time = 0.0
        self._trip_max_speed = 0.0
        self._trip_speed_sum = 0.0
        self._trip_speed_count = 0
        return self._current_trip_id

    def _end_current_trip(self) -> None:
        if self._conn is None or self._current_trip_id is None:
            return
        now = datetime.utcnow().isoformat(timespec="seconds")
        avg = (self._trip_speed_sum / self._trip_speed_count) if self._trip_speed_count else 0.0
        self._conn.execute(
            "UPDATE trips SET ended_at=?, distance_m=?, max_speed_kmh=?, avg_speed_kmh=? WHERE id=?",
            (now, self._trip_distance_m, self._trip_max_speed, avg, self._current_trip_id),
        )
        self._conn.commit()

    def record_point(self, d: "GPSData") -> bool:
        """
        Conditionally record a track point.
        Returns True if a point was written, False otherwise.
        Only writes when:
          - Valid 3D fix
          - DB is open
          - DB_WRITE_INTERVAL_S elapsed since last write
          - Moved at least MIN_MOVE_M from last recorded position
        """
        if self._conn is None:
            return False
        if d.fix_type != "3" or d.latitude is None or d.longitude is None:
            return False

        now_ts = time.monotonic()
        if now_ts - self._last_write_time < DB_WRITE_INTERVAL_S:
            return False

        # Auto-trip-gap detection
        if self._last_point_time is not None:
            gap = now_ts - self._last_point_time
            if gap > AUTO_TRIP_GAP_S:
                self.start_trip()

        # Ensure a trip exists
        if self._current_trip_id is None:
            self.start_trip()

        # Distance filter
        dist = 0.0
        if self._last_lat is not None:
            dist = haversine_m(self._last_lat, self._last_lon, d.latitude, d.longitude)
            if dist < MIN_MOVE_M:
                return False

        # Write the point
        now_iso = datetime.utcnow().isoformat(timespec="seconds")
        try:
            self._conn.execute(
                """INSERT INTO track_points
                   (trip_id, recorded_at, latitude, longitude, altitude_m,
                    speed_kmh, course_deg, fix_type, hdop, num_sats)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    self._current_trip_id, now_iso,
                    d.latitude, d.longitude, d.altitude,
                    d.speed_kmh, d.true_course, d.fix_type,
                    d.hdop, int(d.num_sats_used or 0),
                ),
            )
            # Update trip stats
            self._trip_distance_m += dist
            self._total_distance_m += dist
            if d.speed_kmh is not None:
                if d.speed_kmh > self._trip_max_speed:
                    self._trip_max_speed = d.speed_kmh
                self._trip_speed_sum += d.speed_kmh
                self._trip_speed_count += 1

            self._conn.execute(
                "UPDATE trips SET distance_m=?, max_speed_kmh=?, point_count=point_count+1 WHERE id=?",
                (self._trip_distance_m, self._trip_max_speed, self._current_trip_id),
            )
            self._conn.execute(
                "UPDATE odometer SET total_distance_m=? WHERE id=1",
                (self._total_distance_m,),
            )
            self._conn.commit()
        except Exception:
            return False

        self._last_lat = d.latitude
        self._last_lon = d.longitude
        self._last_write_time = now_ts
        self._last_point_time = now_ts
        return True

    @property
    def trip_distance_m(self) -> float:
        return self._trip_distance_m

    @property
    def total_distance_m(self) -> float:
        return self._total_distance_m

    @property
    def current_trip_id(self) -> Optional[int]:
        return self._current_trip_id

    def get_trip_list(self) -> list:
        """Return all trips as list of dicts, newest first."""
        if self._conn is None:
            return []
        rows = self._conn.execute(
            "SELECT id, name, started_at, ended_at, distance_m, max_speed_kmh, avg_speed_kmh, point_count "
            "FROM trips ORDER BY id DESC"
        ).fetchall()
        keys = ["id", "name", "started_at", "ended_at", "distance_m", "max_speed_kmh", "avg_speed_kmh", "point_count"]
        return [dict(zip(keys, r)) for r in rows]

    def close(self) -> None:
        """Flush final stats and close the DB connection."""
        self._end_current_trip()
        if self._conn:
            self._conn.close()
            self._conn = None


# ─────────────────────────────────────────────────────────────────────────────
# GPS Reader Thread
# ─────────────────────────────────────────────────────────────────────────────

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

    _RECONNECT_DELAY: float = 5.0   # seconds to wait between reconnect attempts

    def run(self) -> None:
        while not self._stop.is_set():
            self._q.put(("status", f"Connecting to {self._port}..."))
            try:
                ser = serial.Serial(self._port, BAUD_RATE, timeout=1.0)
            except serial.SerialException as exc:
                self._q.put(("error", f"Connect failed: {exc}"))
                # Wait before retrying, but respect stop signal
                for _ in range(int(self._RECONNECT_DELAY * 10)):
                    if self._stop.is_set():
                        return
                    time.sleep(0.1)
                continue

            self._q.put(("status", f"Connected: {self._port}"))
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
                self._q.put(("error", f"Disconnected: {exc}. Reconnecting in {self._RECONNECT_DELAY:.0f}s..."))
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
            # Also capture knots from VTG if available
            if msg.spd_over_grnd_kts is not None:
                try:
                    d.speed_knots = float(msg.spd_over_grnd_kts)
                except (ValueError, TypeError):
                    pass


# ─────────────────────────────────────────────────────────────────────────────
# Compass Widget
# ─────────────────────────────────────────────────────────────────────────────

class CompassWidget(tk.Canvas):
    """
    A circular compass rose drawn on a tk.Canvas.
    Call set_bearing(degrees) to update the heading needle.
    """

    _CARDINALS = [("N", 0), ("E", 90), ("S", 180), ("W", 270)]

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

        # Inner dot
        self.create_oval(cx - 3, cy - 3, cx + 3, cy + 3,
                         fill=COLOR_COMPASS_RING, outline="")

        # Tick marks (every 30°, major at 90°)
        for deg in range(0, 360, 30):
            rad = math.radians(deg - 90)
            x_outer = cx + r * math.cos(rad)
            y_outer = cy + r * math.sin(rad)
            inner_r = r - 10 if deg % 90 == 0 else r - 5
            x_inner = cx + inner_r * math.cos(rad)
            y_inner = cy + inner_r * math.sin(rad)
            tick_width = 2 if deg % 90 == 0 else 1
            self.create_line(x_inner, y_inner, x_outer, y_outer,
                             fill=COLOR_COMPASS_RING, width=tick_width)

        # Cardinal labels
        label_r = r - 22
        for label, deg in self._CARDINALS:
            rad = math.radians(deg - 90)
            lx = cx + label_r * math.cos(rad)
            ly = cy + label_r * math.sin(rad)
            color = COLOR_BAD if label == "N" else COLOR_TITLE
            self.create_text(lx, ly, text=label,
                             fill=color,
                             font=("Helvetica", 10, "bold"))

        # Heading needle
        if self._bearing is not None:
            needle_r = r - 20
            rad = math.radians(self._bearing - 90)
            nx = cx + needle_r * math.cos(rad)
            ny = cy + needle_r * math.sin(rad)
            # Tail (opposite direction, shorter)
            tx = cx - (r * 0.25) * math.cos(rad)
            ty = cy - (r * 0.25) * math.sin(rad)
            self.create_line(tx, ty, nx, ny,
                             fill=COLOR_VALUE, width=3,
                             arrow=tk.LAST, arrowshape=(10, 12, 4))
            # Bearing text near bottom
            self.create_text(cx, cy + r - 16,
                             text=f"{self._bearing:.1f}\u00b0",
                             fill=COLOR_VALUE,
                             font=("Helvetica", 10, "bold"))
        else:
            self.create_text(cx, cy,
                             text="---",
                             fill=COLOR_LABEL,
                             font=("Helvetica", 14))


# ─────────────────────────────────────────────────────────────────────────────
# Map Window
# ─────────────────────────────────────────────────────────────────────────────

class MapWindow(tk.Toplevel):
    """
    Offline map window.

    Opens as a Toplevel window. Tiles are loaded from a local SQLite
    database (offline_tiles.db). When no database exists, tiles show as
    blank grey — run scripts/download_offline_tiles.py first.
    """

    def __init__(self, master: tk.Misc, initial_pos: Optional[tuple] = None) -> None:
        super().__init__(master)
        self.title("Map \u2014 GPS Viewer")
        self.configure(bg=COLOR_BG)
        self.geometry("800x480")
        self.resizable(True, True)

        self._marker = None
        self._last_pos: Optional[tuple] = initial_pos
        self._follow_gps: bool = True

        # Routing state
        self._routing_mode: bool = False
        self._route_points: list = []
        self._route_markers: list = []
        self._route_path = None
        self._route_status_var = tk.StringVar(value="")
        self._route_btn: Optional[tk.Button] = None

        self._build_ui()

        if initial_pos:
            self._set_initial_position(*initial_pos)

    def _build_ui(self) -> None:
        # Button bar at top
        bar = tk.Frame(self, bg=COLOR_ACCENT, height=42)
        bar.pack(side=tk.TOP, fill=tk.X)
        bar.pack_propagate(False)

        tk.Label(bar, text="MAP", font=FONT_HEADER,
                 bg=COLOR_ACCENT, fg=COLOR_TITLE).pack(side=tk.LEFT, padx=12, pady=8)

        tk.Button(
            bar, text="Centre", font=FONT_SMALL,
            bg=COLOR_PANEL, fg=COLOR_VALUE, relief=tk.FLAT,
            activebackground=COLOR_ACCENT, activeforeground=COLOR_VALUE,
            command=self._centre_on_gps,
        ).pack(side=tk.LEFT, padx=6, pady=6)

        tk.Button(
            bar, text="  +  ", font=FONT_STATUS,
            bg=COLOR_PANEL, fg=COLOR_VALUE, relief=tk.FLAT,
            activebackground=COLOR_ACCENT, activeforeground=COLOR_VALUE,
            command=lambda: self._map.set_zoom(min(self._map.zoom + 1, MAP_ZOOM_MAX)),
        ).pack(side=tk.LEFT, padx=2, pady=6)

        tk.Button(
            bar, text="  \u2212  ", font=FONT_STATUS,
            bg=COLOR_PANEL, fg=COLOR_VALUE, relief=tk.FLAT,
            activebackground=COLOR_ACCENT, activeforeground=COLOR_VALUE,
            command=lambda: self._map.set_zoom(max(self._map.zoom - 1, 0)),
        ).pack(side=tk.LEFT, padx=2, pady=6)

        self._follow_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            bar, text="Follow GPS", font=FONT_SMALL,
            variable=self._follow_var,
            bg=COLOR_ACCENT, fg=COLOR_TITLE,
            selectcolor=COLOR_PANEL,
            activebackground=COLOR_ACCENT,
            relief=tk.FLAT,
            command=self._toggle_follow,
        ).pack(side=tk.LEFT, padx=8, pady=6)

        self._route_btn = tk.Button(
            bar, text="Route", font=FONT_SMALL,
            bg=COLOR_PANEL, fg=COLOR_VALUE, relief=tk.FLAT,
            activebackground=COLOR_ACCENT, activeforeground=COLOR_VALUE,
            command=self._toggle_routing,
        )
        self._route_btn.pack(side=tk.LEFT, padx=6, pady=6)

        tk.Button(
            bar, text="Load Route", font=FONT_SMALL,
            bg=COLOR_PANEL, fg=COLOR_LABEL, relief=tk.FLAT,
            activebackground=COLOR_ACCENT, activeforeground=COLOR_VALUE,
            command=self._load_saved_route,
        ).pack(side=tk.LEFT, padx=2, pady=6)

        tk.Label(
            bar, textvariable=self._route_status_var, font=FONT_SMALL,
            bg=COLOR_ACCENT, fg=COLOR_WARN,
        ).pack(side=tk.LEFT, padx=4)

        # Full-screen toggle (right-aligned)
        tk.Button(
            bar, text="\u26f6", font=FONT_STATUS,
            bg=COLOR_PANEL, fg=COLOR_VALUE, relief=tk.FLAT,
            activebackground=COLOR_ACCENT, activeforeground=COLOR_VALUE,
            command=self._toggle_fullscreen,
        ).pack(side=tk.RIGHT, padx=6, pady=6)

        # Coordinate display (right-aligned, next to fullscreen button)
        self._coord_var = tk.StringVar(value="No Fix")
        tk.Label(bar, textvariable=self._coord_var, font=FONT_SMALL,
                 bg=COLOR_ACCENT, fg=COLOR_LABEL).pack(side=tk.RIGHT, padx=12)

        # Map widget — offline SQLite tile database only
        self._map = tkintermapview.TkinterMapView(
            self,
            width=800,
            height=438,
            corner_radius=0,
            database_path=MAP_DB_PATH,
            use_database_only=True,
            max_zoom=MAP_ZOOM_MAX,
        )
        self._map.pack(fill=tk.BOTH, expand=True)
        self._map.add_left_click_map_command(self._on_map_click)

        # Escape closes this window
        self.bind("<Escape>", lambda _e: self.destroy())

    def _set_initial_position(self, lat: float, lon: float) -> None:
        """Centre map and place the GPS marker on first valid fix."""
        self._map.set_position(lat, lon)
        self._map.set_zoom(MAP_ZOOM_DEFAULT)
        self._marker = self._map.set_marker(
            lat, lon,
            text="GPS",
            marker_color_circle=COLOR_NEEDLE,
            marker_color_outside=COLOR_BAD,
        )

    def update_position(self, lat: float, lon: float) -> None:
        """Call from GPSApp._update_display() on every valid fix. Main thread only."""
        self._coord_var.set(f"{lat:.5f}\u00b0, {lon:.5f}\u00b0")
        if self._marker is None:
            self._set_initial_position(lat, lon)
        else:
            self._marker.set_position(lat, lon)
        if self._follow_gps:
            self._map.set_position(lat, lon)
        self._last_pos = (lat, lon)

    def _centre_on_gps(self) -> None:
        if self._last_pos:
            self._map.set_position(*self._last_pos)

    def _toggle_follow(self) -> None:
        self._follow_gps = self._follow_var.get()

    def _toggle_fullscreen(self) -> None:
        current = bool(self.attributes("-fullscreen"))
        self.attributes("-fullscreen", not current)

    # ── Routing ───────────────────────────────────────────────────────────────

    def _toggle_routing(self) -> None:
        """Toggle road-routing mode on/off. Clears any existing route when turning off."""
        self._routing_mode = not self._routing_mode
        if self._routing_mode:
            self._route_status_var.set("Click start point")
            self._route_btn.configure(fg=COLOR_GOOD)
        else:
            self._clear_route()
            self._route_status_var.set("")
            self._route_btn.configure(fg=COLOR_VALUE)

    def _on_map_click(self, coords: tuple) -> None:
        """Handle left-click on the map. Only active in routing mode."""
        if not self._routing_mode:
            return
        lat, lon = coords
        # Starting a new pair — clear the previous one first
        if len(self._route_points) >= 2:
            self._clear_route()
        self._route_points.append((lat, lon))
        is_start = len(self._route_points) == 1
        label = "A" if is_start else "B"
        color = COLOR_GOOD if is_start else COLOR_BAD
        marker = self._map.set_marker(
            lat, lon,
            text=label,
            marker_color_circle=color,
            marker_color_outside=color,
        )
        self._route_markers.append(marker)
        if len(self._route_points) == 2:
            self._route_status_var.set("Fetching route…")
            threading.Thread(target=self._fetch_route, daemon=True).start()
        else:
            self._route_status_var.set("Click end point")

    def _fetch_route(self) -> None:
        """Call the OSRM routing API in a background thread and schedule the result."""
        lat1, lon1 = self._route_points[0]
        lat2, lon2 = self._route_points[1]
        url = (
            f"https://router.project-osrm.org/route/v1/driving/"
            f"{lon1},{lat1};{lon2},{lat2}"
            f"?overview=full&geometries=geojson"
        )
        try:
            resp = requests.get(url, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            if data.get("code") != "Ok" or not data.get("routes"):
                self.after(0, lambda: self._route_status_var.set("No route found"))
                return
            # OSRM GeoJSON encodes coordinates as [lon, lat]; flip to (lat, lon)
            coords = data["routes"][0]["geometry"]["coordinates"]
            path = [(lat, lon) for lon, lat in coords]
            distance_km = data["routes"][0]["distance"] / 1000
            duration_min = int(data["routes"][0]["duration"] / 60)
            summary = f"{distance_km:.1f} km  \u2022  {duration_min} min"
            self.after(0, lambda: self._draw_route(path, summary))
        except Exception as exc:
            msg = str(exc)[:60]
            self.after(0, lambda: self._route_status_var.set(f"Error: {msg}"))

    def _draw_route(self, path: list, summary: str) -> None:
        """Draw the route polyline on the map. Must run on the main thread."""
        if self._route_path is not None:
            self._route_path.delete()
        self._route_path = self._map.set_path(path, color=COLOR_VALUE, width=4)
        self._route_status_var.set(summary)
        # Auto-save so the route survives a connection loss or app restart
        self._save_route_to_disk(path, summary)

    def _save_route_to_disk(self, path: list, summary: str) -> None:
        """Persist the current route as a JSON file in saved_routes/."""
        try:
            SAVED_ROUTES_DIR.mkdir(parents=True, exist_ok=True)
            timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            start = self._route_points[0] if self._route_points else (0, 0)
            end   = self._route_points[1] if len(self._route_points) > 1 else (0, 0)
            payload = {
                "summary": summary,
                "saved_at": timestamp,
                "start": list(start),
                "end": list(end),
                "path": path,
            }
            dest = SAVED_ROUTES_DIR / f"route_{timestamp}.json"
            dest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except Exception:
            pass  # never crash the UI over a save failure

    def _clear_route(self) -> None:
        """Remove all route markers and the route path from the map."""
        for marker in self._route_markers:
            marker.delete()
        self._route_markers.clear()
        self._route_points.clear()
        if self._route_path is not None:
            self._route_path.delete()
            self._route_path = None

    def _load_saved_route(self) -> None:
        """Open a file picker to load a previously saved route JSON and display it."""
        import tkinter.filedialog as fd
        initial = str(SAVED_ROUTES_DIR) if SAVED_ROUTES_DIR.exists() else str(Path(__file__).parent)
        path = fd.askopenfilename(
            parent=self,
            title="Load saved route",
            initialdir=initial,
            filetypes=[("Route files", "*.json"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            coords = [tuple(pt) for pt in data["path"]]
            summary = data.get("summary", "Saved route")
            start = tuple(data["start"]) if "start" in data else coords[0]
            end   = tuple(data["end"])   if "end"   in data else coords[-1]
        except Exception as exc:
            self._route_status_var.set(f"Load error: {str(exc)[:50]}")
            return

        # Clear any current route / routing mode
        if self._routing_mode:
            self._routing_mode = False
            self._route_btn.configure(fg=COLOR_VALUE)
        self._clear_route()

        # Re-draw markers and path
        m_a = self._map.set_marker(*start, text="A",
                                   marker_color_circle=COLOR_GOOD,
                                   marker_color_outside=COLOR_GOOD)
        m_b = self._map.set_marker(*end,   text="B",
                                   marker_color_circle=COLOR_BAD,
                                   marker_color_outside=COLOR_BAD)
        self._route_markers.extend([m_a, m_b])
        self._route_points.extend([start, end])
        self._route_path = self._map.set_path(coords, color=COLOR_VALUE, width=4)
        self._route_status_var.set(f"{summary}  (saved)")
        # Centre the map on the start point
        self._map.set_position(*start)


# ─────────────────────────────────────────────────────────────────────────────
# Analytics Tab
# ─────────────────────────────────────────────────────────────────────────────

class AnalyticsTab(tk.Frame):
    """
    Analytics panel displayed when the Analytics tab is active.
    Shows live trip stats, odometer, speed chart, and altitude chart.
    """

    def __init__(self, parent: tk.Widget, manager: "AnalyticsManager", **kwargs) -> None:
        super().__init__(parent, bg=COLOR_BG, **kwargs)
        self._mgr = manager
        self._speed_data: collections.deque = collections.deque(maxlen=CHART_POINTS)
        self._alt_data: collections.deque = collections.deque(maxlen=CHART_POINTS)
        self._build_ui()

    def _build_ui(self) -> None:
        # Top: stats row
        stats = tk.Frame(self, bg=COLOR_BG)
        stats.pack(fill=tk.X, padx=8, pady=(8, 4))

        # --- Odometer panel ---
        odo_frame = tk.Frame(stats, bg=COLOR_PANEL, relief=tk.FLAT, bd=0)
        odo_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 4))

        tk.Label(odo_frame, text="ODOMETER", font=FONT_HEADER,
                 bg=COLOR_PANEL, fg=COLOR_COMPASS_RING).pack(pady=(6, 2))
        self._odo_var = tk.StringVar(value="0.00 km")
        tk.Label(odo_frame, textvariable=self._odo_var, font=FONT_VALUE,
                 bg=COLOR_PANEL, fg=COLOR_VALUE).pack()
        tk.Label(odo_frame, text="Total (all trips)", font=FONT_SMALL,
                 bg=COLOR_PANEL, fg=COLOR_LABEL).pack(pady=(0, 6))

        # --- Current trip panel ---
        trip_frame = tk.Frame(stats, bg=COLOR_PANEL, relief=tk.FLAT, bd=0)
        trip_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 4))

        tk.Label(trip_frame, text="CURRENT TRIP", font=FONT_HEADER,
                 bg=COLOR_PANEL, fg=COLOR_COMPASS_RING).pack(pady=(6, 2))
        self._trip_dist_var = tk.StringVar(value="0.00 km")
        tk.Label(trip_frame, textvariable=self._trip_dist_var, font=FONT_VALUE,
                 bg=COLOR_PANEL, fg=COLOR_GOOD).pack()
        self._trip_name_var = tk.StringVar(value="No trip")
        tk.Label(trip_frame, textvariable=self._trip_name_var, font=FONT_SMALL,
                 bg=COLOR_PANEL, fg=COLOR_LABEL).pack()
        tk.Button(
            trip_frame, text="New Trip", font=FONT_SMALL,
            bg=COLOR_ACCENT, fg=COLOR_VALUE, relief=tk.FLAT,
            activebackground=COLOR_BG, activeforeground=COLOR_VALUE,
            command=self._on_new_trip,
        ).pack(pady=(4, 6))

        # --- Max/Avg speed panel ---
        spd_frame = tk.Frame(stats, bg=COLOR_PANEL, relief=tk.FLAT, bd=0)
        spd_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 0))

        tk.Label(spd_frame, text="TRIP SPEED", font=FONT_HEADER,
                 bg=COLOR_PANEL, fg=COLOR_COMPASS_RING).pack(pady=(6, 2))
        self._max_spd_var = tk.StringVar(value="Max: --- km/h")
        tk.Label(spd_frame, textvariable=self._max_spd_var, font=FONT_SMALL,
                 bg=COLOR_PANEL, fg=COLOR_VALUE).pack()
        tk.Button(
            spd_frame, text="Trip History", font=FONT_SMALL,
            bg=COLOR_ACCENT, fg=COLOR_LABEL, relief=tk.FLAT,
            activebackground=COLOR_BG, activeforeground=COLOR_VALUE,
            command=self._show_trip_history,
        ).pack(pady=(4, 6))

        # Speed chart
        tk.Label(self, text="SPEED  (km/h)", font=FONT_HEADER,
                 bg=COLOR_BG, fg=COLOR_COMPASS_RING).pack(anchor="w", padx=8)
        self._speed_canvas = tk.Canvas(self, bg=COLOR_PANEL, height=120,
                                       highlightthickness=0)
        self._speed_canvas.pack(fill=tk.X, padx=8, pady=(2, 6))

        # Altitude chart
        tk.Label(self, text="ALTITUDE  (m)", font=FONT_HEADER,
                 bg=COLOR_BG, fg=COLOR_COMPASS_RING).pack(anchor="w", padx=8)
        self._alt_canvas = tk.Canvas(self, bg=COLOR_PANEL, height=120,
                                     highlightthickness=0)
        self._alt_canvas.pack(fill=tk.X, padx=8, pady=(2, 6))

    def _on_new_trip(self) -> None:
        self._mgr.start_trip()
        self._speed_data.clear()
        self._alt_data.clear()
        self._redraw_chart(self._speed_canvas, self._speed_data, COLOR_VALUE, "km/h")
        self._redraw_chart(self._alt_canvas, self._alt_data, COLOR_GOOD, "m")
        self.update_stats()

    def _show_trip_history(self) -> None:
        """Pop up a simple Toplevel listing all trips."""
        trips = self._mgr.get_trip_list()
        win = tk.Toplevel(self)
        win.title("Trip History")
        win.configure(bg=COLOR_BG)
        win.geometry("560x400")

        tk.Label(win, text="TRIP HISTORY", font=FONT_HEADER,
                 bg=COLOR_BG, fg=COLOR_COMPASS_RING).pack(pady=(8, 4))

        cols = ("Name", "Started", "Distance", "Max km/h", "Points")
        frame = tk.Frame(win, bg=COLOR_BG)
        frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=4)

        # Headers
        for c, col in enumerate(cols):
            tk.Label(frame, text=col, font=FONT_LABEL,
                     bg=COLOR_ACCENT, fg=COLOR_TITLE, width=12, anchor="w").grid(
                row=0, column=c, padx=1, pady=1, sticky="ew")

        for r, t in enumerate(trips, start=1):
            dist_km = (t["distance_m"] or 0) / 1000
            vals = [
                t["name"] or "",
                (t["started_at"] or "")[:16],
                f"{dist_km:.2f} km",
                f"{t['max_speed_kmh'] or 0:.1f}",
                str(t["point_count"] or 0),
            ]
            bg = COLOR_PANEL if r % 2 == 0 else COLOR_BG
            for c, v in enumerate(vals):
                tk.Label(frame, text=v, font=FONT_SMALL,
                         bg=bg, fg=COLOR_VALUE, width=12, anchor="w").grid(
                    row=r, column=c, padx=1, pady=1, sticky="ew")

        tk.Button(win, text="Close", font=FONT_SMALL,
                  bg=COLOR_ACCENT, fg=COLOR_VALUE, relief=tk.FLAT,
                  command=win.destroy).pack(pady=8)
        win.bind("<Escape>", lambda _: win.destroy())

    def update_stats(self) -> None:
        """Refresh odometer and current-trip stats labels."""
        total_km = self._mgr.total_distance_m / 1000
        trip_km = self._mgr.trip_distance_m / 1000
        self._odo_var.set(f"{total_km:.2f} km")
        self._trip_dist_var.set(f"{trip_km:.2f} km")
        trips = self._mgr.get_trip_list()
        if trips:
            current = next((t for t in trips if t["id"] == self._mgr.current_trip_id), None)
            if current:
                self._trip_name_var.set(current["name"] or "")
                spd = current["max_speed_kmh"] or 0
                self._max_spd_var.set(f"Max: {spd:.1f} km/h")

    def push_data(self, d: "GPSData") -> None:
        """Called every poll tick to update chart deques (no DB writes here)."""
        if d.speed_kmh is not None:
            self._speed_data.append(d.speed_kmh)
        if d.altitude is not None:
            self._alt_data.append(d.altitude)
        self._redraw_chart(self._speed_canvas, self._speed_data, COLOR_VALUE, "km/h")
        self._redraw_chart(self._alt_canvas, self._alt_data, COLOR_GOOD, "m")

    @staticmethod
    def _redraw_chart(canvas: tk.Canvas, data: collections.deque,
                      line_color: str, unit: str) -> None:
        """Draw a simple line chart on *canvas* from *data*."""
        canvas.delete("all")
        w = canvas.winfo_width()
        h = canvas.winfo_height()
        if w < 10 or h < 10 or len(data) < 2:
            if w >= 10 and h >= 10:
                canvas.create_text(w // 2, h // 2, text="Waiting for data…",
                                   fill=COLOR_LABEL, font=("Helvetica", 10))
            return
        vals = list(data)
        lo, hi = min(vals), max(vals)
        span = hi - lo if hi != lo else 1.0
        pad_y = 10
        usable_h = h - 2 * pad_y
        xs = [int(i * (w - 1) / (len(vals) - 1)) for i in range(len(vals))]
        ys = [int(pad_y + usable_h * (1.0 - (v - lo) / span)) for v in vals]
        points = []
        for x, y in zip(xs, ys):
            points.extend([x, y])
        canvas.create_line(points, fill=line_color, width=2, smooth=True)
        # Min / max labels
        canvas.create_text(4, h - 4, text=f"{lo:.1f} {unit}",
                           anchor="sw", fill=COLOR_LABEL, font=("Helvetica", 9))
        canvas.create_text(4, 4, text=f"{hi:.1f} {unit}",
                           anchor="nw", fill=COLOR_LABEL, font=("Helvetica", 9))


# ─────────────────────────────────────────────────────────────────────────────
# Main Application
# ─────────────────────────────────────────────────────────────────────────────

class GPSApp:
    """Main GPS Viewer application class."""

    def __init__(self, root: tk.Tk) -> None:
        self._root = root
        self._root.title("GPS Live Viewer \u2014 VK-162")
        self._root.configure(bg=COLOR_BG)
        self._root.geometry(f"{WIN_WIDTH}x{WIN_HEIGHT}")
        self._root.resizable(True, True)

        self._queue: queue.Queue = queue.Queue()
        self._stop_event = threading.Event()
        self._data = GPSData()
        self._port_label_text = DEFAULT_PORT
        self._analytics = AnalyticsManager(GPS_DB_PATH)
        self._analytics.start_trip()
        self._active_tab: str = "live"   # "live" or "analytics"

        # StringVars for label widgets
        self._sv = self._make_stringvars()

        self._build_ui()
        self._map_window: Optional[MapWindow] = None

        # Start GPS reader thread
        port = find_gps_port()
        self._port_label_text = port
        self._sv["port_status"].set(f"Port: {port}")
        self._reader = GPSReader(port, self._queue, self._stop_event)
        self._reader.start()

        # Keyboard bindings
        self._root.bind("<Escape>", self._on_escape)
        self._root.bind("<F11>", self._toggle_fullscreen)
        self._root.bind("q", lambda _e: self._on_close())
        self._root.bind("<Control-q>", lambda _e: self._on_close())
        self._root.protocol("WM_DELETE_WINDOW", self._on_close)

        # Begin polling
        self._root.after(POLL_INTERVAL_MS, self._poll_queue)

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

    def _build_ui(self) -> None:
        self._root.rowconfigure(0, weight=0)  # title bar
        self._root.rowconfigure(1, weight=0)  # tab bar
        self._root.rowconfigure(2, weight=1)  # content
        self._root.rowconfigure(3, weight=0)  # status bar
        self._root.columnconfigure(0, weight=1)
        self._root.columnconfigure(1, weight=0)

        self._build_title_bar()
        self._build_tab_bar()
        self._build_live_frame()
        self._build_analytics_frame()
        self._build_status_bar()
        self._show_tab("live")

    def _build_title_bar(self) -> None:
        bar = tk.Frame(self._root, bg=COLOR_ACCENT, height=42)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew")
        bar.grid_propagate(False)

        tk.Label(bar, text="GPS LIVE VIEWER", font=FONT_TITLE,
                 bg=COLOR_ACCENT, fg=COLOR_TITLE).pack(side=tk.LEFT, padx=16, pady=8)

        tk.Button(
            bar, text="Map", font=FONT_STATUS,
            bg=COLOR_PANEL, fg=COLOR_VALUE, relief=tk.FLAT,
            activebackground=COLOR_BG, activeforeground=COLOR_VALUE,
            command=self._open_map,
        ).pack(side=tk.LEFT, padx=8, pady=6)

        utc_lbl = tk.Label(bar, textvariable=self._sv["utc_time"],
                           font=FONT_STATUS, bg=COLOR_ACCENT, fg=COLOR_VALUE)
        utc_lbl.pack(side=tk.RIGHT, padx=16, pady=8)

        tk.Label(bar, text="UTC:", font=FONT_LABEL,
                 bg=COLOR_ACCENT, fg=COLOR_LABEL).pack(side=tk.RIGHT, pady=8)

        status_lbl = tk.Label(bar, textvariable=self._sv["fix_status"],
                              font=FONT_STATUS, bg=COLOR_ACCENT, fg=COLOR_GOOD)
        status_lbl.pack(side=tk.RIGHT, padx=16, pady=8)
        self._fix_status_label = status_lbl

    def _build_tab_bar(self) -> None:
        bar = tk.Frame(self._root, bg=COLOR_ACCENT, height=36)
        bar.grid(row=1, column=0, columnspan=2, sticky="ew")
        bar.grid_propagate(False)

        self._tab_live_btn = tk.Button(
            bar, text="Live", font=FONT_STATUS,
            bg=COLOR_BG, fg=COLOR_VALUE, relief=tk.FLAT,
            activebackground=COLOR_BG, activeforeground=COLOR_VALUE,
            command=lambda: self._show_tab("live"),
        )
        self._tab_live_btn.pack(side=tk.LEFT, padx=(8, 2), pady=4)

        self._tab_analytics_btn = tk.Button(
            bar, text="Analytics", font=FONT_STATUS,
            bg=COLOR_ACCENT, fg=COLOR_LABEL, relief=tk.FLAT,
            activebackground=COLOR_BG, activeforeground=COLOR_VALUE,
            command=lambda: self._show_tab("analytics"),
        )
        self._tab_analytics_btn.pack(side=tk.LEFT, padx=2, pady=4)

    def _build_live_frame(self) -> None:
        self._live_frame = tk.Frame(self._root, bg=COLOR_BG)
        self._live_frame.grid(row=2, column=0, columnspan=2, sticky="nsew")
        self._live_frame.rowconfigure(0, weight=1)
        self._live_frame.columnconfigure(0, weight=1)
        self._live_frame.columnconfigure(1, weight=0)
        self._build_left_panel(parent=self._live_frame)
        self._build_compass_panel(parent=self._live_frame)

    def _build_analytics_frame(self) -> None:
        self._analytics_tab = AnalyticsTab(self._root, self._analytics)
        self._analytics_tab.grid(row=2, column=0, columnspan=2, sticky="nsew")

    def _show_tab(self, name: str) -> None:
        self._active_tab = name
        if name == "live":
            self._live_frame.tkraise()
            self._tab_live_btn.configure(bg=COLOR_BG, fg=COLOR_VALUE)
            self._tab_analytics_btn.configure(bg=COLOR_ACCENT, fg=COLOR_LABEL)
        else:
            self._analytics_tab.tkraise()
            self._tab_analytics_btn.configure(bg=COLOR_BG, fg=COLOR_VALUE)
            self._tab_live_btn.configure(bg=COLOR_ACCENT, fg=COLOR_LABEL)
            self._analytics_tab.update_stats()

    def _build_left_panel(self, parent: tk.Widget = None) -> None:
        parent = parent or self._root
        frame = tk.Frame(parent, bg=COLOR_BG)
        frame.grid(row=0, column=0, sticky="nsew", padx=(8, 4), pady=4)
        frame.columnconfigure(0, weight=0, minsize=160)
        frame.columnconfigure(1, weight=1)

        # POSITION section header
        tk.Label(frame, text="POSITION", font=FONT_HEADER,
                 bg=COLOR_BG, fg=COLOR_COMPASS_RING).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=4, pady=(6, 2))

        pos_fields = [
            ("Latitude",  "latitude",  "\u00b0"),
            ("Longitude", "longitude", "\u00b0"),
            ("Altitude",  "altitude",  " m"),
        ]
        for i, (label_text, sv_key, unit) in enumerate(pos_fields, start=1):
            tk.Label(frame, text=label_text + ":", font=FONT_LABEL,
                     bg=COLOR_BG, fg=COLOR_LABEL, anchor="w").grid(
                row=i, column=0, sticky="w", padx=(4, 8), pady=2)
            val_frame = tk.Frame(frame, bg=COLOR_BG)
            val_frame.grid(row=i, column=1, sticky="w", pady=2)
            tk.Label(val_frame, textvariable=self._sv[sv_key],
                     font=FONT_VALUE, bg=COLOR_BG, fg=COLOR_VALUE, anchor="w").pack(side=tk.LEFT)
            if unit:
                tk.Label(val_frame, text=unit, font=FONT_LABEL,
                         bg=COLOR_BG, fg=COLOR_LABEL).pack(side=tk.LEFT)

        # NAVIGATION section header
        nav_row_start = len(pos_fields) + 2
        tk.Label(frame, text="NAVIGATION", font=FONT_HEADER,
                 bg=COLOR_BG, fg=COLOR_COMPASS_RING).grid(
            row=nav_row_start - 1, column=0, columnspan=2, sticky="w",
            padx=4, pady=(10, 2))

        nav_fields = [
            ("Speed",          "speed_kmh",    " km/h"),
            ("Speed",          "speed_knots",  " kts"),
            ("Course (true)",  "true_course",  "\u00b0"),
            ("UTC Date",       "utc_date",     ""),
            ("Sats Used",      "num_sats_used",""),
            ("Sats in View",   "sats_in_view", ""),
            ("Mag Variation",  "mag_variation",""),
        ]
        for j, (label_text, sv_key, unit) in enumerate(nav_fields, start=nav_row_start):
            tk.Label(frame, text=label_text + ":", font=FONT_LABEL,
                     bg=COLOR_BG, fg=COLOR_LABEL, anchor="w").grid(
                row=j, column=0, sticky="w", padx=(4, 8), pady=2)
            val_frame = tk.Frame(frame, bg=COLOR_BG)
            val_frame.grid(row=j, column=1, sticky="w", pady=2)
            tk.Label(val_frame, textvariable=self._sv[sv_key],
                     font=FONT_VALUE, bg=COLOR_BG, fg=COLOR_VALUE, anchor="w").pack(side=tk.LEFT)
            if unit:
                tk.Label(val_frame, text=unit, font=FONT_LABEL,
                         bg=COLOR_BG, fg=COLOR_LABEL).pack(side=tk.LEFT)

    def _build_compass_panel(self, parent: tk.Widget = None) -> None:
        parent = parent or self._root
        frame = tk.Frame(parent, bg=COLOR_PANEL, width=320)
        frame.grid(row=0, column=1, sticky="nsew", padx=(4, 8), pady=4)
        frame.grid_propagate(False)
        frame.columnconfigure(0, weight=1)

        tk.Label(frame, text="HEADING", font=FONT_HEADER,
                 bg=COLOR_PANEL, fg=COLOR_COMPASS_RING).pack(pady=(10, 4))

        self._compass = CompassWidget(frame, size=COMPASS_SIZE)
        self._compass.pack(pady=4)

        tk.Label(frame, text="Fix Type", font=FONT_LABEL,
                 bg=COLOR_PANEL, fg=COLOR_LABEL).pack(pady=(8, 0))
        self._fix_type_label = tk.Label(frame, textvariable=self._sv["fix_type"],
                                        font=FONT_VALUE, bg=COLOR_PANEL, fg=COLOR_BAD)
        self._fix_type_label.pack()

        # Accuracy sub-section
        tk.Label(frame, text="ACCURACY (DOP)", font=FONT_HEADER,
                 bg=COLOR_PANEL, fg=COLOR_COMPASS_RING).pack(pady=(14, 4))

        dop_fields = [("HDOP", "hdop"), ("VDOP", "vdop"), ("PDOP", "pdop")]
        for label_text, sv_key in dop_fields:
            row = tk.Frame(frame, bg=COLOR_PANEL)
            row.pack(fill=tk.X, padx=16, pady=2)
            tk.Label(row, text=label_text + ":", font=FONT_LABEL,
                     bg=COLOR_PANEL, fg=COLOR_LABEL, anchor="w", width=6).pack(side=tk.LEFT)
            tk.Label(row, textvariable=self._sv[sv_key],
                     font=FONT_STATUS, bg=COLOR_PANEL, fg=COLOR_VALUE, anchor="w").pack(side=tk.LEFT)

    def _build_status_bar(self) -> None:
        bar = tk.Frame(self._root, bg=COLOR_ACCENT, height=32)
        bar.grid(row=3, column=0, columnspan=2, sticky="ew")
        bar.grid_propagate(False)

        tk.Label(bar, textvariable=self._sv["port_status"],
                 font=FONT_SMALL, bg=COLOR_ACCENT, fg=COLOR_LABEL).pack(
            side=tk.LEFT, padx=12, pady=6)

    def _open_map(self) -> None:
        """Open (or raise) the offline map window."""
        if self._map_window is None or not self._map_window.winfo_exists():
            pos = None
            if self._data.latitude is not None and self._data.longitude is not None:
                pos = (self._data.latitude, self._data.longitude)
            self._map_window = MapWindow(self._root, initial_pos=pos)
        else:
            self._map_window.lift()
            self._map_window.focus_force()

    def _poll_queue(self) -> None:
        """Drain the GPS queue and update the UI. Reschedule via after()."""
        latest: Optional[GPSData] = None
        error_msg: Optional[str] = None
        status_msg: Optional[str] = None

        try:
            while True:
                item = self._queue.get_nowait()
                if isinstance(item, tuple):
                    if item[0] == "error":
                        error_msg = item[1]
                    elif item[0] == "status":
                        status_msg = item[1]
                elif isinstance(item, GPSData):
                    latest = item   # keep only the most recent snapshot per poll tick
        except queue.Empty:
            pass

        if error_msg:
            self._sv["port_status"].set(f"Error: {error_msg[:80]}")
        elif status_msg:
            self._sv["port_status"].set(status_msg)

        if latest is not None:
            self._data = latest
            self._update_display()

        self._root.after(POLL_INTERVAL_MS, self._poll_queue)

    @staticmethod
    def _fmt_ddm(decimal_deg: Optional[float], pos_dir: str, neg_dir: str) -> str:
        """Format decimal degrees as DD° MM.MMMM' N/S (degree-decimal-minutes)."""
        if decimal_deg is None:
            return "---"
        hemisphere = pos_dir if decimal_deg >= 0 else neg_dir
        abs_val = abs(decimal_deg)
        deg = int(abs_val)
        minutes = (abs_val - deg) * 60
        return f"{deg}\u00b0 {minutes:07.4f}\u2019 {hemisphere}"

    def _update_display(self) -> None:
        """Refresh all StringVars and compass from self._data."""
        d = self._data

        def fmt_float(val: Optional[float], decimals: int = 6) -> str:
            return f"{val:.{decimals}f}" if val is not None else "---"

        def fmt_dop(val: Optional[float]) -> str:
            return f"{val:.1f}" if val is not None else "---"

        # Position
        self._sv["latitude"].set(self._fmt_ddm(d.latitude, "N", "S"))
        self._sv["longitude"].set(self._fmt_ddm(d.longitude, "E", "W"))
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
        status_text = f"{fix_label}  |  {int(d.num_sats_used or 0)} sats"
        self._sv["fix_status"].set(status_text)
        self._sv["fix_type"].set(fix_label)

        if d.fix_type == "3":
            fix_color = COLOR_GOOD
        elif d.fix_type == "2":
            fix_color = COLOR_WARN
        else:
            fix_color = COLOR_BAD
        self._fix_status_label.configure(fg=fix_color)
        self._fix_type_label.configure(fg=fix_color)

        # Satellites
        self._sv["num_sats_used"].set(str(d.num_sats_used))
        self._sv["sats_in_view"].set(str(d.sats_in_view))

        # DOP
        self._sv["hdop"].set(fmt_dop(d.hdop))
        self._sv["vdop"].set(fmt_dop(d.vdop))
        self._sv["pdop"].set(fmt_dop(d.pdop))

        # Magnetic variation
        if d.mag_variation and d.mag_var_dir:
            self._sv["mag_variation"].set(f"{d.mag_variation}\u00b0 {d.mag_var_dir}")
        elif d.mag_variation:
            self._sv["mag_variation"].set(f"{d.mag_variation}\u00b0")
        else:
            self._sv["mag_variation"].set("---")

        # Compass rose
        self._compass.set_bearing(d.true_course)

        # Feed map window if open and a valid GPS fix exists
        if (
            self._map_window is not None
            and self._map_window.winfo_exists()
            and d.latitude is not None
            and d.longitude is not None
            and d.fix_quality > 0
        ):
            self._map_window.update_position(d.latitude, d.longitude)

        # Analytics: record point to DB and push to chart deques
        wrote = self._analytics.record_point(d)
        self._analytics_tab.push_data(d)
        if wrote:
            self._analytics_tab.update_stats()

    def _toggle_fullscreen(self, _event=None) -> None:
        """Toggle fullscreen mode."""
        current = bool(self._root.attributes("-fullscreen"))
        self._root.attributes("-fullscreen", not current)

    def _on_escape(self, _event=None) -> None:
        """Exit fullscreen on Escape; if already windowed, close the app."""
        if self._root.attributes("-fullscreen"):
            self._root.attributes("-fullscreen", False)
        else:
            self._on_close()

    def _on_close(self) -> None:
        """Stop the reader thread and destroy the root window."""
        self._analytics.close()
        self._stop_event.set()
        self._root.after(150, self._root.destroy)


# ─────────────────────────────────────────────────────────────────────────────
# Entry Point
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys

    root = tk.Tk()
    root.configure(bg=COLOR_BG)

    # Fullscreen on Raspberry Pi; windowed on desktop for development
    is_pi = sys.platform == "linux" and os.path.exists("/proc/device-tree/model")
    if is_pi or "--fullscreen" in sys.argv:
        root.attributes("-fullscreen", True)

    app = GPSApp(root)
    root.mainloop()
