---
title: "Analytics Tab Implementation Plan"
description: "Step-by-step implementation plan for adding a persistent GPS tracking database and Analytics tab to gps_viewer.py"
ms.date: 2026-05-01
---

## Overview

This plan covers all changes required to add a SQLite-backed Analytics tab to
`gps_viewer.py`. The implementation is split into six sequential phases. Each
phase is self-contained and testable before the next begins.

Files touched:

- **Create** `c:\Workspaces\GPS-Viewer\scripts\init_gps_db.py`
- **Modify** `c:\Workspaces\GPS-Viewer\gps_viewer.py`

No changes to `requirements.txt` are needed. All new code uses stdlib only
(`sqlite3`, `math`, `collections`, `datetime`).

---

## Phase 1: SQLite Schema Script (`init_gps_db.py`)

Create the file `c:\Workspaces\GPS-Viewer\scripts\init_gps_db.py` as a
standalone utility. Running it creates (or validates) `gps_tracks.db` next to
`offline_tiles.db` in the GPS-Viewer root.

### File structure

```python
#!/usr/bin/env python3
"""
init_gps_db.py

Creates the gps_tracks.db SQLite database schema used by the GPS Viewer
Analytics tab. Safe to run repeatedly (all statements use IF NOT EXISTS).

Usage:
    python scripts/init_gps_db.py
"""

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "gps_tracks.db"

CREATE_TRIPS = """
CREATE TABLE IF NOT EXISTS trips (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT,
    started_at    TEXT NOT NULL,
    ended_at      TEXT,
    distance_m    REAL NOT NULL DEFAULT 0,
    max_speed_kmh REAL NOT NULL DEFAULT 0,
    avg_speed_kmh REAL NOT NULL DEFAULT 0,
    point_count   INTEGER NOT NULL DEFAULT 0
);
"""

CREATE_TRACK_POINTS = """
CREATE TABLE IF NOT EXISTS track_points (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id     INTEGER NOT NULL REFERENCES trips(id),
    recorded_at TEXT NOT NULL,
    latitude    REAL NOT NULL,
    longitude   REAL NOT NULL,
    altitude_m  REAL,
    speed_kmh   REAL,
    course_deg  REAL,
    fix_type    TEXT,
    hdop        REAL,
    num_sats    INTEGER
);
"""

CREATE_ODOMETER = """
CREATE TABLE IF NOT EXISTS odometer (
    id               INTEGER PRIMARY KEY,
    total_distance_m REAL NOT NULL DEFAULT 0
);
"""

CREATE_IDX_TRIP = "CREATE INDEX IF NOT EXISTS idx_tp_trip ON track_points (trip_id);"
CREATE_IDX_TIME = "CREATE INDEX IF NOT EXISTS idx_tp_time ON track_points (recorded_at);"

SEED_ODOMETER = "INSERT OR IGNORE INTO odometer (id, total_distance_m) VALUES (1, 0);"


def main() -> None:
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    cur.executescript(
        CREATE_TRIPS
        + CREATE_TRACK_POINTS
        + CREATE_ODOMETER
        + CREATE_IDX_TRIP
        + CREATE_IDX_TIME
    )
    cur.execute(SEED_ODOMETER)
    con.commit()
    con.close()
    print(f"Database ready: {DB_PATH}")


if __name__ == "__main__":
    main()
```

Key details:

- `DB_PATH` resolves relative to the script's own location so the script works
  from any working directory.
- `INSERT OR IGNORE` seeds the single odometer row (id=1) without overwriting
  existing data.
- `executescript` is used for DDL; the odometer seed uses a separate `execute`
  so it is not part of an implicit `BEGIN` that `executescript` closes.

---

## Phase 2: `AnalyticsManager` Class in `gps_viewer.py`

### 2.1 New imports

At the top of `gps_viewer.py`, after the existing stdlib imports, add:

```python
import collections
import sqlite3
```

`math` and `datetime` are already imported. `collections` and `sqlite3` are the
only additions needed.

### 2.2 New constants

Insert the following block immediately after the `MAP_ZOOM_MAX` constant (around
line 70), before the `GPSData` dataclass:

```python
# ── Analytics / Tracking ──────────────────────────────────────────────────────
GPS_TRACKS_DB_PATH: str   = str(Path(__file__).parent / "gps_tracks.db")
DB_WRITE_INTERVAL_S: float = 5.0     # minimum seconds between DB writes
MIN_SEGMENT_M: float       = 3.0     # minimum metres to count as movement
TRIP_GAP_MINUTES: float    = 15.0    # idle minutes that trigger a new auto-trip
CHART_H: int               = 150     # canvas chart height in pixels
CHART_MAX_POINTS: int      = 200     # rolling deque depth
EARTH_RADIUS_M: float      = 6_371_000.0
```

### 2.3 `haversine_m()` module-level function

Place this function directly after the new constants, before the `GPSData`
class:

```python
def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = (math.sin(d_phi / 2) ** 2
         + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2) ** 2)
    return 2.0 * EARTH_RADIUS_M * math.asin(math.sqrt(a))
```

### 2.4 `AnalyticsManager` class

Insert the full class after `haversine_m` and before the `GPSData` dataclass.
The class wraps all SQLite operations. It must only be called from the UI
(main) thread.

```python
class AnalyticsManager:
    """Wraps gps_tracks.db SQLite operations. All methods run on the UI thread."""

    def __init__(self, db_path: str) -> None:
        self._path = db_path
        self._con: Optional[sqlite3.Connection] = None

    # ── Connection ────────────────────────────────────────────────────────────

    def open(self) -> None:
        """Open (or create) the database and ensure schema exists."""
        self._con = sqlite3.connect(self._path)
        self._con.row_factory = sqlite3.Row
        self._ensure_schema()

    def close(self) -> None:
        if self._con:
            self._con.close()
            self._con = None

    def _ensure_schema(self) -> None:
        """Create tables and seed odometer row if not present."""
        cur = self._con.cursor()
        cur.executescript("""
            CREATE TABLE IF NOT EXISTS trips (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                name          TEXT,
                started_at    TEXT NOT NULL,
                ended_at      TEXT,
                distance_m    REAL NOT NULL DEFAULT 0,
                max_speed_kmh REAL NOT NULL DEFAULT 0,
                avg_speed_kmh REAL NOT NULL DEFAULT 0,
                point_count   INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS track_points (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                trip_id     INTEGER NOT NULL REFERENCES trips(id),
                recorded_at TEXT NOT NULL,
                latitude    REAL NOT NULL,
                longitude   REAL NOT NULL,
                altitude_m  REAL,
                speed_kmh   REAL,
                course_deg  REAL,
                fix_type    TEXT,
                hdop        REAL,
                num_sats    INTEGER
            );
            CREATE TABLE IF NOT EXISTS odometer (
                id               INTEGER PRIMARY KEY,
                total_distance_m REAL NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_tp_trip ON track_points (trip_id);
            CREATE INDEX IF NOT EXISTS idx_tp_time ON track_points (recorded_at);
        """)
        cur.execute("INSERT OR IGNORE INTO odometer (id, total_distance_m) VALUES (1, 0)")
        self._con.commit()

    # ── Trip management ───────────────────────────────────────────────────────

    def start_trip(self, name: str, started_at: str) -> int:
        """Insert a new trip row and return its id."""
        cur = self._con.execute(
            "INSERT INTO trips (name, started_at) VALUES (?, ?)",
            (name, started_at),
        )
        self._con.commit()
        return cur.lastrowid

    def end_trip(self, trip_id: int, ended_at: str) -> None:
        self._con.execute(
            "UPDATE trips SET ended_at=? WHERE id=?",
            (ended_at, trip_id),
        )
        self._con.commit()

    def next_trip_number(self) -> int:
        """Return COUNT(*)+1 from trips for use in auto-generated trip names."""
        row = self._con.execute("SELECT COUNT(*) FROM trips").fetchone()
        return (row[0] or 0) + 1

    # ── Point recording ───────────────────────────────────────────────────────

    def insert_point(
        self,
        trip_id: int,
        recorded_at: str,
        lat: float,
        lon: float,
        altitude_m: Optional[float],
        speed_kmh: Optional[float],
        course_deg: Optional[float],
        fix_type: str,
        hdop: Optional[float],
        num_sats: int,
    ) -> None:
        self._con.execute(
            """INSERT INTO track_points
               (trip_id, recorded_at, latitude, longitude,
                altitude_m, speed_kmh, course_deg, fix_type, hdop, num_sats)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (trip_id, recorded_at, lat, lon,
             altitude_m, speed_kmh, course_deg, fix_type, hdop, num_sats),
        )
        self._con.commit()

    def update_trip_stats(
        self,
        trip_id: int,
        distance_m: float,
        max_speed_kmh: float,
        avg_speed_kmh: float,
        point_count: int,
    ) -> None:
        self._con.execute(
            """UPDATE trips
               SET distance_m=?, max_speed_kmh=?, avg_speed_kmh=?, point_count=?
               WHERE id=?""",
            (distance_m, max_speed_kmh, avg_speed_kmh, point_count, trip_id),
        )
        self._con.commit()

    def update_odometer(self, total_distance_m: float) -> None:
        self._con.execute(
            "UPDATE odometer SET total_distance_m=? WHERE id=1",
            (total_distance_m,),
        )
        self._con.commit()

    # ── Queries ───────────────────────────────────────────────────────────────

    def total_odometer_m(self) -> float:
        row = self._con.execute(
            "SELECT total_distance_m FROM odometer WHERE id=1"
        ).fetchone()
        return float(row[0]) if row else 0.0

    def get_trips(self, limit: int = 50) -> list:
        rows = self._con.execute(
            """SELECT id, name, started_at, ended_at, distance_m, point_count
               FROM trips ORDER BY id DESC LIMIT ?""",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def last_track_point_time(self) -> Optional[str]:
        row = self._con.execute(
            "SELECT recorded_at FROM track_points ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return row[0] if row else None
```

---

## Phase 3: Tab Bar UI Modification in `gps_viewer.py`

### 3.1 Changes to `_build_ui()`

Replace the current body of `_build_ui()` entirely:

```python
def _build_ui(self) -> None:
    self._root.rowconfigure(0, weight=0)   # title bar
    self._root.rowconfigure(1, weight=0)   # tab bar (NEW)
    self._root.rowconfigure(2, weight=1)   # content frames
    self._root.rowconfigure(3, weight=0)   # status bar
    self._root.columnconfigure(0, weight=1)
    self._root.columnconfigure(1, weight=0)

    self._build_title_bar()                # row=0, unchanged
    self._build_tab_bar()                  # row=1, NEW
    self._build_content_frames()           # row=2, NEW wrapper
    self._build_status_bar()               # row=3, updated
```

### 3.2 New `_build_content_frames()` method

Add this method to `GPSApp`. It creates the two tab frames and calls the
existing panel builders with a new `parent` argument:

```python
def _build_content_frames(self) -> None:
    # Live GPS frame — hosts the existing two-column layout
    self._live_frame = tk.Frame(self._root, bg=COLOR_BG)
    self._live_frame.grid(row=2, column=0, columnspan=2, sticky="nsew")
    self._live_frame.columnconfigure(0, weight=1)
    self._live_frame.columnconfigure(1, weight=0)
    self._live_frame.rowconfigure(0, weight=1)

    # Analytics frame — hosts the new analytics content
    self._analytics_frame = tk.Frame(self._root, bg=COLOR_BG)
    self._analytics_frame.grid(row=2, column=0, columnspan=2, sticky="nsew")
    self._analytics_frame.grid_remove()   # hidden initially

    self._build_left_panel(self._live_frame)
    self._build_compass_panel(self._live_frame)

    self._analytics_tab = AnalyticsTab(
        self._analytics_frame,
        self._analytics_mgr,
        on_new_trip=self._on_new_trip,
    )
    self._analytics_tab.pack(fill=tk.BOTH, expand=True)
```

### 3.3 `_build_tab_bar()` method

```python
def _build_tab_bar(self) -> None:
    bar = tk.Frame(self._root, bg=COLOR_ACCENT, height=36)
    bar.grid(row=1, column=0, columnspan=2, sticky="ew")
    bar.grid_propagate(False)

    self._tab_live_btn = tk.Button(
        bar, text="LIVE", font=FONT_LABEL,
        bg=COLOR_VALUE, fg=COLOR_BG,        # active tab: highlighted
        relief=tk.FLAT, width=8,
        activebackground=COLOR_VALUE, activeforeground=COLOR_BG,
        command=self._show_live_tab,
    )
    self._tab_live_btn.pack(side=tk.LEFT, padx=(8, 2), pady=4)

    self._tab_analytics_btn = tk.Button(
        bar, text="ANALYTICS", font=FONT_LABEL,
        bg=COLOR_PANEL, fg=COLOR_LABEL,     # inactive tab: muted
        relief=tk.FLAT, width=10,
        activebackground=COLOR_ACCENT, activeforeground=COLOR_VALUE,
        command=self._show_analytics_tab,
    )
    self._tab_analytics_btn.pack(side=tk.LEFT, padx=2, pady=4)
```

### 3.4 Tab switching methods

```python
def _show_live_tab(self) -> None:
    self._analytics_frame.grid_remove()
    self._live_frame.grid()
    self._tab_live_btn.configure(bg=COLOR_VALUE, fg=COLOR_BG)
    self._tab_analytics_btn.configure(bg=COLOR_PANEL, fg=COLOR_LABEL)

def _show_analytics_tab(self) -> None:
    self._live_frame.grid_remove()
    self._analytics_frame.grid()
    self._tab_live_btn.configure(bg=COLOR_PANEL, fg=COLOR_LABEL)
    self._tab_analytics_btn.configure(bg=COLOR_VALUE, fg=COLOR_BG)
    self._analytics_tab.refresh()
```

### 3.5 Updates to existing panel builders

Add a `parent` parameter to `_build_left_panel` and `_build_compass_panel`.
Change all references from `self._root` to `parent` inside each method, and
change `row=1` to `row=0`:

`_build_left_panel` signature: `def _build_left_panel(self, parent: tk.Widget) -> None:`

Inside it, change:

```python
frame = tk.Frame(self._root, bg=COLOR_BG)
frame.grid(row=1, column=0, sticky="nsew", padx=(8, 4), pady=4)
```

to:

```python
frame = tk.Frame(parent, bg=COLOR_BG)
frame.grid(row=0, column=0, sticky="nsew", padx=(8, 4), pady=4)
```

`_build_compass_panel` signature: `def _build_compass_panel(self, parent: tk.Widget) -> None:`

Inside it, change:

```python
frame = tk.Frame(self._root, bg=COLOR_PANEL, width=320)
frame.grid(row=1, column=1, sticky="nsew", padx=(4, 8), pady=4)
```

to:

```python
frame = tk.Frame(parent, bg=COLOR_PANEL, width=320)
frame.grid(row=0, column=1, sticky="nsew", padx=(4, 8), pady=4)
```

### 3.6 Status bar row number update

In `_build_status_bar()`, change `row=2` to `row=3`:

```python
bar.grid(row=3, column=0, columnspan=2, sticky="ew")
```

---

## Phase 4: `AnalyticsTab` Widget Class in `gps_viewer.py`

Add the `AnalyticsTab` class after `AnalyticsManager` and before `CompassWidget`
(to keep the class ordering logical: data layer, then UI components).

### 4.1 Class skeleton

```python
class AnalyticsTab(tk.Frame):
    """Analytics tab content: live stats, odometer, speed chart, altitude chart."""

    def __init__(
        self,
        parent: tk.Widget,
        mgr: AnalyticsManager,
        on_new_trip,
    ) -> None:
        super().__init__(parent, bg=COLOR_BG)
        self._mgr = mgr
        self._on_new_trip_cb = on_new_trip
        self._build()
```

### 4.2 `_build()` method

Lay out four sections inside the frame using `pack`:

1. Stats row (top, fixed height)
2. Speed chart canvas
3. Altitude chart canvas
4. Button row (bottom, fixed height)

```python
def _build(self) -> None:
    # ── Stats row ─────────────────────────────────────────────────────────
    stats = tk.Frame(self, bg=COLOR_PANEL)
    stats.pack(fill=tk.X, padx=8, pady=(8, 4))

    stat_defs = [
        ("Trip Dist",   "trip_dist",   "0.00 km"),
        ("Trip Time",   "trip_time",   "00:00:00"),
        ("Max Speed",   "trip_maxspd", "0.0 km/h"),
        ("Odometer",    "odo_total",   "0.00 km"),
        ("Points",      "trip_pts",    "0"),
    ]
    self._sv: dict = {}
    for col, (label, key, default) in enumerate(stat_defs):
        cell = tk.Frame(stats, bg=COLOR_PANEL)
        cell.grid(row=0, column=col, padx=12, pady=6, sticky="w")
        tk.Label(cell, text=label, font=FONT_SMALL,
                 bg=COLOR_PANEL, fg=COLOR_LABEL).pack(anchor="w")
        sv = tk.StringVar(value=default)
        self._sv[key] = sv
        tk.Label(cell, textvariable=sv, font=FONT_VALUE,
                 bg=COLOR_PANEL, fg=COLOR_VALUE).pack(anchor="w")

    # ── Speed chart ───────────────────────────────────────────────────────
    tk.Label(self, text="SPEED  (km/h)", font=FONT_SMALL,
             bg=COLOR_BG, fg=COLOR_LABEL).pack(anchor="w", padx=12, pady=(4, 0))
    self._speed_canvas = tk.Canvas(
        self, bg=COLOR_PANEL, height=CHART_H,
        highlightthickness=0,
    )
    self._speed_canvas.pack(fill=tk.X, padx=8, pady=(0, 4))

    # ── Altitude chart ────────────────────────────────────────────────────
    tk.Label(self, text="ALTITUDE  (m)", font=FONT_SMALL,
             bg=COLOR_BG, fg=COLOR_LABEL).pack(anchor="w", padx=12, pady=(4, 0))
    self._alt_canvas = tk.Canvas(
        self, bg=COLOR_PANEL, height=CHART_H,
        highlightthickness=0,
    )
    self._alt_canvas.pack(fill=tk.X, padx=8, pady=(0, 4))

    # ── Button row ────────────────────────────────────────────────────────
    btn_row = tk.Frame(self, bg=COLOR_BG)
    btn_row.pack(fill=tk.X, padx=8, pady=4)

    tk.Button(
        btn_row, text="New Trip", font=FONT_LABEL,
        bg=COLOR_ACCENT, fg=COLOR_WARN, relief=tk.FLAT,
        activebackground=COLOR_PANEL, activeforeground=COLOR_WARN,
        width=12, height=2,
        command=self._on_new_trip_click,
    ).pack(side=tk.LEFT, padx=(0, 8))

    tk.Button(
        btn_row, text="Trip History", font=FONT_LABEL,
        bg=COLOR_ACCENT, fg=COLOR_LABEL, relief=tk.FLAT,
        activebackground=COLOR_PANEL, activeforeground=COLOR_VALUE,
        width=14, height=2,
        command=self._show_trip_history,
    ).pack(side=tk.LEFT)
```

### 4.3 `update()` method (called from `_update_display`)

```python
def update(
    self,
    speed_history: collections.deque,
    alt_history: collections.deque,
    trip_distance_m: float,
    trip_start_time: Optional[float],
    trip_max_speed: float,
    odo_total_m: float,
    point_count: int,
) -> None:
    # Stats labels
    self._sv["trip_dist"].set(f"{trip_distance_m / 1000:.2f} km")
    if trip_start_time is not None:
        elapsed = int(time.monotonic() - trip_start_time)
        h, rem = divmod(elapsed, 3600)
        m, s = divmod(rem, 60)
        self._sv["trip_time"].set(f"{h:02d}:{m:02d}:{s:02d}")
    self._sv["trip_maxspd"].set(f"{trip_max_speed:.1f} km/h")
    self._sv["odo_total"].set(f"{odo_total_m / 1000:.2f} km")
    self._sv["trip_pts"].set(str(point_count))

    # Charts
    self._draw_line_chart(
        self._speed_canvas,
        list(speed_history),
        COLOR_VALUE,
        "km/h",
        y_min_override=60.0,
    )
    self._draw_line_chart(
        self._alt_canvas,
        list(alt_history),
        COLOR_GOOD,
        "m",
        y_min_override=None,
    )
```

### 4.4 `refresh()` method (called when tab becomes visible)

```python
def refresh(self) -> None:
    """Re-query odometer from DB and redraw charts on tab activation."""
    total = self._mgr.total_odometer_m()
    self._sv["odo_total"].set(f"{total / 1000:.2f} km")
```

### 4.5 `_draw_line_chart()` helper

```python
def _draw_line_chart(
    self,
    canvas: tk.Canvas,
    data: list,
    color: str,
    unit: str,
    y_min_override: Optional[float],
) -> None:
    canvas.delete("all")
    w = canvas.winfo_width()
    h = canvas.winfo_height() or CHART_H
    if w < 10:
        return

    # Background
    canvas.create_rectangle(0, 0, w, h, fill=COLOR_PANEL, outline="")

    if len(data) < 2:
        canvas.create_text(
            w // 2, h // 2, text="No data", fill=COLOR_LABEL, font=FONT_SMALL
        )
        return

    values = [v for _, v in data]
    y_max = max(values)
    y_min = min(values)

    if y_min_override is not None:
        y_max = max(y_max, y_min_override)
    y_range = max(y_max - y_min, 20.0)   # minimum 20-unit range to avoid jitter

    pad_l, pad_r, pad_t, pad_b = 40, 8, 8, 8
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b

    # Horizontal grid lines (4 lines at 25%, 50%, 75%, 100% of range)
    grid_color = "#2a2a4e"
    for fraction in (0.25, 0.50, 0.75, 1.0):
        gy = pad_t + plot_h * (1.0 - fraction)
        canvas.create_line(pad_l, gy, w - pad_r, gy, fill=grid_color)
        label_val = y_min + y_range * fraction
        canvas.create_text(
            pad_l - 4, gy, text=f"{label_val:.0f}",
            fill=COLOR_LABEL, font=FONT_SMALL, anchor="e",
        )

    # Data polyline
    times = [t for t, _ in data]
    t_min, t_max = times[0], times[-1]
    t_range = max(t_max - t_min, 1.0)

    coords = []
    for t, v in data:
        px = pad_l + (t - t_min) / t_range * plot_w
        py = pad_t + plot_h * (1.0 - (v - y_min) / y_range)
        coords.extend([px, py])

    if len(coords) >= 4:
        canvas.create_line(*coords, fill=color, width=2, smooth=True)

    # Last-value label (top-right)
    canvas.create_text(
        w - pad_r, pad_t,
        text=f"{values[-1]:.1f} {unit}",
        fill=color, font=FONT_SMALL, anchor="ne",
    )
```

### 4.6 Button callbacks

```python
def _on_new_trip_click(self) -> None:
    self._on_new_trip_cb()

def _show_trip_history(self) -> None:
    trips = self._mgr.get_trips(limit=50)
    win = tk.Toplevel(self)
    win.title("Trip History")
    win.configure(bg=COLOR_BG)
    win.geometry("520x340")
    win.resizable(True, True)

    text = tk.Text(
        win, bg=COLOR_PANEL, fg=COLOR_VALUE, font=FONT_SMALL,
        relief=tk.FLAT, wrap=tk.NONE,
    )
    sb = tk.Scrollbar(win, orient=tk.VERTICAL, command=text.yview)
    text.configure(yscrollcommand=sb.set)
    sb.pack(side=tk.RIGHT, fill=tk.Y)
    text.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

    header = f"{'#':<4} {'Name':<14} {'Started':<20} {'Distance':>10} {'Points':>8}\n"
    text.insert(tk.END, header)
    text.insert(tk.END, "-" * 60 + "\n")
    for row in trips:
        dist_km = (row["distance_m"] or 0) / 1000
        line = (
            f"{row['id']:<4} {(row['name'] or ''):<14}"
            f" {(row['started_at'] or '')[:19]:<20}"
            f" {dist_km:>9.2f}k"
            f" {row['point_count']:>8}\n"
        )
        text.insert(tk.END, line)
    text.configure(state=tk.DISABLED)
    win.bind("<Escape>", lambda _e: win.destroy())
```

---

## Phase 5: Wire `AnalyticsManager` into `GPSApp`

### 5.1 `__init__` additions

In `GPSApp.__init__`, before the call to `self._build_ui()`, add:

```python
# Analytics / DB state
self._analytics_mgr = AnalyticsManager(GPS_TRACKS_DB_PATH)
self._analytics_mgr.open()
self._active_trip_id: Optional[int] = None
self._trip_distance_m: float = 0.0
self._trip_start_time: Optional[float] = None
self._last_db_write: float = 0.0
self._last_write_lat: Optional[float] = None
self._last_write_lon: Optional[float] = None
self._trip_max_speed: float = 0.0
self._trip_point_count: int = 0
self._odo_total_m: float = self._analytics_mgr.total_odometer_m()

# Rolling chart buffers
self._speed_history: collections.deque = collections.deque(maxlen=CHART_MAX_POINTS)
self._alt_history: collections.deque   = collections.deque(maxlen=CHART_MAX_POINTS)
```

Also add `"trip_dist"`, `"trip_time"`, `"trip_maxspd"`, `"odo_total"`,
`"trip_pts"` to `_make_stringvars()` so they are available if needed.

### 5.2 New `_start_new_trip()` method

```python
def _start_new_trip(self) -> None:
    now_iso = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S")
    trip_num = self._analytics_mgr.next_trip_number()
    name = f"Trip {trip_num}"
    self._active_trip_id = self._analytics_mgr.start_trip(name, now_iso)
    self._trip_distance_m = 0.0
    self._trip_start_time = time.monotonic()
    self._last_write_lat = None
    self._last_write_lon = None
    self._trip_max_speed = 0.0
    self._trip_point_count = 0
```

### 5.3 New `_on_new_trip()` method (bound to the "New Trip" button)

```python
def _on_new_trip(self) -> None:
    if self._active_trip_id is not None:
        now_iso = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S")
        self._analytics_mgr.end_trip(self._active_trip_id, now_iso)
    self._start_new_trip()
```

### 5.4 DB write logic in `_update_display()`

At the end of the existing `_update_display()` method, append the following
block. It runs on every poll cycle (100 ms intervals) but only writes to the
database when the 5-second interval and movement threshold are met.

```python
# ── Analytics DB write ────────────────────────────────────────────────────
d = self._data
is_valid_fix = (
    d.fix_quality > 0
    and d.fix_type in ("2", "3")
    and d.latitude is not None
    and d.longitude is not None
)

now_mono = time.monotonic()

# Auto-start trip on first valid fix
if is_valid_fix and self._active_trip_id is None:
    # Check if there was a recent point in the DB (resume or new trip)
    last_pt_time = self._analytics_mgr.last_track_point_time()
    if last_pt_time is not None:
        last_dt = datetime.fromisoformat(last_pt_time)
        gap_min = (datetime.utcnow() - last_dt).total_seconds() / 60.0
        if gap_min < TRIP_GAP_MINUTES:
            # Resume: do not auto-start; wait for manual "New Trip"
            pass
        else:
            self._start_new_trip()
    else:
        self._start_new_trip()

# Append to rolling chart buffers on every valid fix (independent of DB write)
if is_valid_fix:
    if d.speed_kmh is not None:
        self._speed_history.append((now_mono, d.speed_kmh))
    if d.altitude is not None:
        self._alt_history.append((now_mono, d.altitude))

# DB write gated on interval and movement threshold
if (
    is_valid_fix
    and self._active_trip_id is not None
    and now_mono - self._last_db_write >= DB_WRITE_INTERVAL_S
):
    lat, lon = d.latitude, d.longitude
    should_write = True

    if self._last_write_lat is not None and self._last_write_lon is not None:
        dist = haversine_m(self._last_write_lat, self._last_write_lon, lat, lon)
        if dist < MIN_SEGMENT_M:
            should_write = False
        else:
            self._trip_distance_m += dist
    
    if should_write:
        now_iso = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S")
        speed = d.speed_kmh or 0.0
        self._trip_max_speed = max(self._trip_max_speed, speed)
        self._trip_point_count += 1

        # avg_speed_kmh: running mean = total_speed_sum / point_count
        # Approximate: maintain a running total in a private variable
        self._analytics_mgr.insert_point(
            trip_id=self._active_trip_id,
            recorded_at=now_iso,
            lat=lat,
            lon=lon,
            altitude_m=d.altitude,
            speed_kmh=d.speed_kmh,
            course_deg=d.true_course,
            fix_type=d.fix_type,
            hdop=d.hdop,
            num_sats=int(d.num_sats_used or 0),
        )
        self._analytics_mgr.update_trip_stats(
            trip_id=self._active_trip_id,
            distance_m=self._trip_distance_m,
            max_speed_kmh=self._trip_max_speed,
            avg_speed_kmh=speed,   # simplified: last-point speed as proxy
            point_count=self._trip_point_count,
        )
        self._odo_total_m += (
            haversine_m(
                self._last_write_lat or lat,
                self._last_write_lon or lon,
                lat, lon,
            )
            if self._last_write_lat is not None else 0.0
        )
        self._analytics_mgr.update_odometer(self._odo_total_m)

        self._last_db_write = now_mono
        self._last_write_lat = lat
        self._last_write_lon = lon

# Update analytics tab if it is visible
if self._analytics_frame.winfo_ismapped():
    self._analytics_tab.update(
        self._speed_history,
        self._alt_history,
        self._trip_distance_m,
        self._trip_start_time,
        self._trip_max_speed,
        self._odo_total_m,
        self._trip_point_count,
    )
```

### 5.5 `_on_close()` update

Replace the existing `_on_close()`:

```python
def _on_close(self) -> None:
    self._stop_event.set()
    if self._active_trip_id is not None:
        now_iso = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S")
        try:
            self._analytics_mgr.end_trip(self._active_trip_id, now_iso)
        except Exception:
            pass
    try:
        self._analytics_mgr.close()
    except Exception:
        pass
    self._root.after(150, self._root.destroy)
```

---

## Phase 6: Integration Testing Checklist

Run these manual checks after completing all phases.

### Schema and DB

- Run `python scripts/init_gps_db.py` independently. Verify `gps_tracks.db`
  is created in the GPS-Viewer root with the correct tables.
- Run it a second time. Confirm no errors (idempotent schema).

### App startup

- Launch `gps_viewer.py`. Confirm the tab bar appears between the title bar
  and the main content area.
- Both "LIVE" and "ANALYTICS" buttons are visible and touch-friendly (minimum
  36 px tall).
- "LIVE" tab is highlighted (bright background) on startup.

### Tab switching

- Click "ANALYTICS". The live panel disappears and the analytics panel appears.
- Click "LIVE". The live panel returns.
- Repeat rapidly. No visual glitches or layout reflow.

### Live data (with GPS connected)

- Confirm latitude, longitude, speed, compass, and DOP fields still update
  normally on the Live tab.
- With a valid 3D fix, wait 6 seconds. Open `gps_tracks.db` with any SQLite
  browser. Confirm one row in `trips` and at least one row in `track_points`.
- Drive or simulate movement. After 10 seconds the distance values in the
  `trips` table should be non-zero.

### Analytics tab live updates

- Switch to the Analytics tab while GPS has a fix.
- "Trip Dist", "Trip Time", "Points" values should update every 5 seconds.
- Speed chart canvas should show a line (not the "No data" placeholder) after
  at least 2 points have been recorded.
- Altitude chart updates similarly.

### "New Trip" button

- Press "New Trip". The trip distance resets to 0. A new row appears in
  `trips` with a fresh `started_at`. The previous trip's `ended_at` is set.

### "Trip History" popup

- Press "Trip History". A scrollable popup lists recorded trips with id, name,
  started date, distance, and point count.
- Press Escape. The popup closes.

### App close

- Close the app normally. The active trip's `ended_at` in `trips` is populated
  with a non-null ISO timestamp.

### No GPS connected

- Launch with no GPS device. The analytics tab shows "No data" on both charts.
  No crashes. The DB connection is still open and the odometer row exists.

### Pi resolution

- Test at 800×480 (or resize the window to that size). Both charts and the
  stats row must be fully visible without horizontal scrolling.

---

## Appendix: Code Insertion Order in `gps_viewer.py`

Maintain this top-to-bottom order after all phases are applied:

1. Module docstring
2. Stdlib imports (add `collections`, `sqlite3`)
3. Third-party imports (unchanged)
4. Hardware constants
5. UI timing constants
6. Window constants
7. Color constants
8. Font constants
9. Fix quality/type maps
10. Compass, Map, Analytics constants (new block)
11. `haversine_m()` function (new)
12. `AnalyticsManager` class (new)
13. `GPSData` dataclass (existing, unchanged)
14. `find_gps_port()` function (existing)
15. `GPSReader` class (existing)
16. `AnalyticsTab` class (new)
17. `CompassWidget` class (existing)
18. `MapWindow` class (existing)
19. `GPSApp` class (modified)
20. Entry point block
