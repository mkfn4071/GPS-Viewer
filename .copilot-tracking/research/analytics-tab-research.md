---
title: "GPS Viewer — Analytics Tab Research"
description: "Architecture, schema, and implementation research for the GPS Viewer Analytics tab feature"
---

## Overview

Research for adding a persistent GPS tracking database and analytics tab to
`gps_viewer.py`. The app is a single-file Tkinter application (~1050 lines)
targeting a Raspberry Pi 7" touchscreen (800×480). All decisions prioritise
minimal restructuring of the existing codebase and zero new third-party dependencies.

---

## 1. Architecture Decision — Tab Approach

### Option A: `ttk.Notebook`

Standard tkinter tab widget. Pros: native tab bar, auto-manages frame visibility.
Cons: requires `ttk` (not used anywhere in the existing file), and dark-theme
styling demands a `ttk.Style()` configuration block for every notebook sub-element
(`TNotebook`, `TNotebook.Tab`). The default system theme produces light-coloured
tabs that clash with the existing dark palette. Workaround code adds ~20 lines of
boilerplate with no functional benefit.

### Option B: Custom button-based tab bar (recommended)

Add a slim `tk.Frame` tab bar between the existing title bar and content area.
Each tab is a `tk.Button` styled to match the existing dark palette
(`COLOR_ACCENT`, `COLOR_VALUE`, `COLOR_LABEL`). Switching tabs calls
`grid_remove()` on the inactive frame and `grid()` on the active one.

**Decision: Custom button tab bar.**

Reasons:

- Zero new imports (`ttk` not needed).
- Full visual control — matches `COLOR_BG`, `COLOR_ACCENT`, `COLOR_VALUE` without
  a style workaround.
- Touch-friendly: buttons sized to 44 px height minimum — safe for the Pi touchscreen.
- No restructuring of `_build_left_panel()` or `_build_compass_panel()` — those
  methods already receive an implicit `self._root` parent; they only need a new
  `parent` argument to accept a `_live_frame` wrapper instead.
- Grid-shift: existing rows shift down by one (title stays row 0, tab bar becomes
  row 1, content frames share row 2, status bar moves to row 3).

### Grid layout after change

```
Row 0 — title bar (existing, columnspan=2)
Row 1 — tab bar   (NEW, columnspan=2, height=36)
Row 2 — live_frame OR analytics_frame (weight=1, fills remaining height)
Row 3 — status bar (existing, columnspan=2)
```

`_live_frame` hosts the existing two-column layout (left panel col 0, compass col 1).
`_analytics_frame` spans both columns and holds the new analytics content.

---

## 2. SQLite Schema

A second database file `gps_tracks.db` (next to `offline_tiles.db`) stores all
GPS history. Keeping it separate from the tiles database avoids any risk of schema
collision and simplifies backup — users can delete tiles independently of track data.

### Tables

```sql
CREATE TABLE IF NOT EXISTS trips (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT,
    started_at    TEXT    NOT NULL,  -- ISO 8601 UTC  e.g. "2026-05-01T14:23:00"
    ended_at      TEXT,              -- NULL while trip is active
    distance_m    REAL    NOT NULL DEFAULT 0,
    max_speed_kmh REAL,
    max_alt_m     REAL,
    min_alt_m     REAL,
    point_count   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS track_points (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id     INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    recorded_at TEXT    NOT NULL,   -- ISO 8601 UTC
    latitude    REAL    NOT NULL,
    longitude   REAL    NOT NULL,
    altitude_m  REAL,
    speed_kmh   REAL,
    course_deg  REAL,
    hdop        REAL,
    fix_type    TEXT                -- "2" / "3"
);

CREATE INDEX IF NOT EXISTS idx_tp_trip    ON track_points (trip_id);
CREATE INDEX IF NOT EXISTS idx_tp_time   ON track_points (recorded_at);
```

### Design rationale

- `trips.distance_m` is maintained incrementally (add each segment's Haversine
  distance on insert) to avoid a full-table scan for odometer reads.
- `trips.max_speed_kmh`, `max_alt_m`, `min_alt_m` are updated on each write for
  instant analytics queries with no aggregation at read time.
- `ON DELETE CASCADE` on `track_points.trip_id` means dropping a trip removes all
  its points automatically.
- ISO 8601 strings (TEXT) are used for timestamps because SQLite has no native
  datetime type; they sort lexicographically, which enables `ORDER BY recorded_at`.
- `fix_type` stored per-point so charts can grey out 2D-fix samples if desired.

### Indexes

Two indexes are sufficient for all expected queries:

- `idx_tp_trip` — used by all per-trip selects and the cascade delete.
- `idx_tp_time` — used by date-range analytics queries.

---

## 3. Haversine Distance Formula

The Haversine formula computes great-circle distance between two WGS-84
coordinate pairs. It is accurate to ~0.5 % for distances up to 20 km (more than
adequate for GPS odometry given typical GPS noise of 2–5 m).

```python
EARTH_RADIUS_M: float = 6_371_000.0   # mean spherical radius in metres

def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return great-circle distance in metres between two WGS-84 points."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = (math.sin(d_phi / 2) ** 2
         + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2) ** 2)
    return 2.0 * EARTH_RADIUS_M * math.asin(math.sqrt(a))
```

**Noise filter:** Only accumulate distance when the computed segment is
`>= MIN_SEGMENT_M` (recommended: 3 m). This suppresses stationary GPS drift
accumulating phantom distance while parked.

**Edge case:** If either coordinate is `None` or `fix_type == "1"` (no fix), skip
the segment. Only accumulate on `fix_type in ("2", "3")` and
`fix_quality > 0`.

---

## 4. Analytics Panel Design — Pure Tkinter Canvas Charts

No matplotlib. All charts use `tk.Canvas` with `create_line()`, `create_text()`,
and `create_rectangle()`. Charts are redrawn by calling `canvas.delete("all")`
then re-painting — fast enough for 5-second update intervals.

### 4.1 In-memory rolling buffer

Maintain two `collections.deque` objects (max length 200 points each) in
`GPSApp`:

```python
self._speed_history: deque  # (timestamp_monotonic, speed_kmh)
self._alt_history:   deque  # (timestamp_monotonic, altitude_m)
```

Populated on every valid fix inside `_update_display()`. These drive live chart
redraws; the SQLite database drives historical trip queries.

### 4.2 Canvas line chart helper

A reusable method `_draw_line_chart(canvas, data, color, unit, y_min_override)`
accepts a list of `(x_value, y_value)` pairs and renders:

1. **Background** — filled with `COLOR_PANEL` via `create_rectangle`.
2. **Grid lines** — 4 horizontal lines at 25 %, 50 %, 75 %, 100 % of `y_range`,
   drawn in a muted colour (`#2a2a4e`).
3. **Y-axis labels** — 3–4 numeric labels on the left edge, font `FONT_SMALL`,
   color `COLOR_LABEL`.
4. **Data polyline** — `create_line(*flat_coords, fill=color, width=2, smooth=True)`.
5. **Last-value label** — current value shown top-right in `COLOR_VALUE`.

Canvas dimensions per chart: **full tab width × 160 px** on desktop (900 px wide),
**760 × 130 px** on Pi (accounting for padding). The chart height is a constant
`CHART_H = 150`.

### 4.3 Speed-over-time chart

- Y-axis: 0 to `max(speeds) * 1.1` km/h (or 60 km/h floor).
- X-axis: rolling 5-minute window (300 s).
- Polyline colour: `COLOR_VALUE` (`#00d4ff`).
- Threshold line at `GPS_SPEED_WALK = 6` km/h drawn in `COLOR_WARN` (dashed via
  alternating segments drawn manually).

### 4.4 Altitude profile chart

- Y-axis: `min_alt - 5 m` to `max_alt + 5 m` (auto-scaled, minimum 20 m range
  to avoid jitter on flat terrain).
- X-axis: rolling 5-minute window.
- Polyline colour: `COLOR_GOOD` (`#00ff88`).

### 4.5 Odometer / stats panel

A `tk.Frame` below the charts displays five read-only stat labels:

| Label          | Value                  | Variable          |
|----------------|------------------------|-------------------|
| Trip Distance  | `0.00 km`              | `_sv["trip_dist"]` |
| Trip Time      | `00:00:00`             | `_sv["trip_time"]` |
| Trip Max Speed | `0.0 km/h`             | `_sv["trip_maxspd"]` |
| Total Odometer | `0.00 km` (all trips)  | `_sv["odo_total"]` |
| Points Logged  | `0`                    | `_sv["trip_pts"]`  |

A **"New Trip"** button (touch-sized, 120 × 36 px, `COLOR_WARN` text) sits
alongside the stats. Pressing it closes the current trip and opens a new one.
A **"Trip History"** button opens a simple scrolled-text popup listing past trips
(id, date, distance, duration) queried from `trips` table.

---

## 5. Data Write Strategy

### Write interval

GPS yields ~1 NMEA cycle per second. Writing every point would produce ~86 400
rows/day — acceptable for SQLite but wasteful. Instead, write one point every
`DB_WRITE_INTERVAL_S = 5` seconds **when both conditions hold**:

1. `time.monotonic() - _last_db_write >= DB_WRITE_INTERVAL_S`
2. Valid fix: `fix_quality > 0` and `fix_type in ("2", "3")`

This yields ~17 280 points/day maximum, ~6.3 M points/year — small for SQLite.

### Thread safety

All SQLite writes happen on the **main (UI) thread** inside `_update_display()`.
SQLite's WAL mode is not needed; there is only one writer. Use
`isolation_level=None` (autocommit) for single-statement inserts to avoid
transaction overhead, or batch with explicit `BEGIN`/`COMMIT` if writing more
than one row at a time.

```python
DB_WRITE_INTERVAL_S: float = 5.0
MIN_SEGMENT_M:       float = 3.0   # minimum metres to record as movement
```

### Distance accumulation

On each write:

1. Compute `d = haversine_m(prev_lat, prev_lon, new_lat, new_lon)`.
2. If `d >= MIN_SEGMENT_M`, add to `self._trip_distance_m` and update
   `trips.distance_m` (single `UPDATE trips SET distance_m=? WHERE id=?`).
3. Insert one row into `track_points`.
4. Update `trips.max_speed_kmh`, `trips.max_alt_m`, `trips.min_alt_m`,
   `trips.point_count` in the same UPDATE statement.

Combining the INSERT and UPDATE into one transaction keeps the database consistent
without a two-phase commit.

---

## 6. Trip Management Design

### Definition of a "trip"

A trip is a continuous GPS-tracked journey. The recommended policy is
**auto-start with manual split**:

- **Auto-start**: When GPS achieves its first valid fix and no active trip exists,
  or the time gap since the last recorded `track_point` exceeds
  `TRIP_GAP_MINUTES = 15`, a new trip row is automatically inserted with
  `started_at = now`, `ended_at = NULL`.
- **Manual split**: The "New Trip" button in the Analytics tab explicitly closes
  the current trip (`ended_at = now`) and starts a fresh one. This handles
  multi-stop journeys where the user parks for under 15 minutes.
- **App close**: `_on_close()` updates `ended_at = now` on the active trip.
- **Reconnect after gap**: If the GPS disconnects and reconnects, `_poll_queue()`
  detects the first new valid fix after a reconnect; if
  `now - last_track_point_time > TRIP_GAP_MINUTES`, a new trip is opened.

### Trip state in `GPSApp`

```python
self._active_trip_id:    Optional[int]   = None
self._trip_distance_m:   float           = 0.0
self._trip_start_time:   Optional[float] = None   # time.monotonic()
self._last_db_write:     float           = 0.0    # time.monotonic()
self._last_write_lat:    Optional[float] = None
self._last_write_lon:    Optional[float] = None
self._trip_max_speed:    float           = 0.0
self._trip_max_alt:      Optional[float] = None
self._trip_min_alt:      Optional[float] = None
```

### `GpsDatabase` helper class (inlined in `gps_viewer.py`)

A small class wrapping `sqlite3.Connection` with methods:

- `open(path)` — creates schema if not present, returns the connection.
- `start_trip(started_at) -> int` — inserts a new trip, returns its `id`.
- `end_trip(trip_id, ended_at)` — sets `ended_at`.
- `insert_point(trip_id, recorded_at, lat, lon, alt, speed, course, hdop, fix_type)`
- `update_trip_stats(trip_id, distance_m, max_speed, max_alt, min_alt, point_count)`
- `get_trips(limit=50) -> list[dict]` — for the Trip History popup.
- `get_trip_points(trip_id) -> list[dict]` — for future route replay.
- `total_odometer_m() -> float` — `SELECT SUM(distance_m) FROM trips`.
- `last_track_point_time() -> Optional[str]` — most recent `recorded_at`.

---

## 7. Files to Create or Modify

### Modify (single file — existing single-file convention)

| File | Changes |
|------|---------|
| `gps_viewer.py` | Add `GpsDatabase` class; add `haversine_m()` function; add `AnalyticsFrame` class (Canvas charts + odometer labels); modify `GPSApp._build_ui()` to add tab bar and live/analytics frames; modify `GPSApp._update_display()` to feed DB write logic and rolling chart buffers; modify `GPSApp._on_close()` to close active trip; add new constants `DB_WRITE_INTERVAL_S`, `MIN_SEGMENT_M`, `TRIP_GAP_MINUTES`, `CHART_H`, `GPS_TRACKS_DB_PATH` |

### Create (new files)

None required. All new code goes into `gps_viewer.py` to maintain the
single-file convention established in the existing codebase.

### Constants to add

```python
# ── Analytics / Tracking ───────────────────────────────────────────────────────
GPS_TRACKS_DB_PATH:    str   = str(Path(__file__).parent / "gps_tracks.db")
DB_WRITE_INTERVAL_S:   float = 5.0
MIN_SEGMENT_M:         float = 3.0
TRIP_GAP_MINUTES:      float = 15.0
CHART_H:               int   = 150   # canvas chart height in pixels
CHART_MAX_POINTS:      int   = 200   # rolling buffer depth
```

---

## 8. Constraints from the Existing Codebase

### Single-file convention

The workspace pattern (confirmed from `LogViewer/mlg_log_viewer.py` and the
existing `gps_viewer.py`) is a single `.py` file per application. Do not split
into modules unless the file significantly exceeds 2000 lines.

### Touch target sizes

Pi 7" touchscreen demands minimum ~44 px hit areas. The new "New Trip" and
"Trip History" buttons must use `width` and `height` arguments or `padx`/`pady`
to achieve this.

### Pi screen resolution

Analytics tab content must render correctly at 800×480. Chart widths must be
computed dynamically (`canvas.winfo_width()`) or sized conservatively, not
hard-coded to the 900 px desktop width. Alternatively, bind `<Configure>` on
the canvas to trigger a redraw on resize.

### No new third-party dependencies

`sqlite3` is stdlib. `collections.deque` and `math` are stdlib. No additions to
`requirements.txt` are needed for the analytics feature.

### UI thread only for SQLite and Tkinter

All SQLite operations and all `tk` widget calls must stay on the main (UI) thread.
The `GPSReader` background thread must not touch the database.

### Existing `offline_tiles.db` SQLite usage

`tkintermapview` opens `offline_tiles.db` on a background thread internally.
The new `gps_tracks.db` is a separate file; there is no risk of contention.
Both databases can coexist as separate `sqlite3.connect()` connections.

### Compass panel width

`_build_compass_panel()` uses `width=320` on its frame with `grid_propagate(False)`.
This must be preserved inside the `_live_frame` tab to avoid layout reflow.

### Status bar at row 3 (after tab bar insertion)

After inserting the tab bar at row 1, the existing status bar moves from row 2
to row 3. `_build_status_bar()` must reference `row=3` after the refactor.

---

## 9. Summary of Key Decisions

| Question | Decision |
|----------|----------|
| Tab system | Custom `tk.Button` tab bar (no ttk) |
| Database | New `gps_tracks.db` SQLite file (separate from tile DB) |
| Write frequency | Every 5 s when valid fix, minimum 3 m movement |
| Distance formula | Haversine with 3 m noise filter |
| Charts | `tk.Canvas` line charts, rolling 200-point buffer |
| Trip definition | Auto-start on first fix / 15-min gap; manual "New Trip" split |
| Architecture | All new code inlined in `gps_viewer.py` (single-file convention) |
| New dependencies | None — `sqlite3`, `math`, `collections` are all stdlib |
