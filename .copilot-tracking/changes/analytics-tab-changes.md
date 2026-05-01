---
title: "Analytics Tab — Change Log"
ms.date: 2026-05-01
---

## Summary

Implemented the Analytics Tab feature for the GPS Viewer application.
All new code uses stdlib only (`sqlite3`, `math`, `collections`, `datetime`).

---

## Files Modified

### `gps_viewer.py`

| Change | Details |
|--------|---------|
| **Imports** | Added `import collections` and `import sqlite3` (alphabetically inserted) |
| **Constants** | Added `GPS_DB_PATH`, `DB_WRITE_INTERVAL_S`, `MIN_MOVE_M`, `AUTO_TRIP_GAP_S`, `CHART_POINTS` after `MAP_ZOOM_MAX` |
| **`haversine_m()` function** | New top-level function inserted after `GPSData` dataclass, before Port Detection section |
| **`AnalyticsManager` class** | New class inserted before `GPSReader` — handles SQLite persistence, trip lifecycle, odometer |
| **`AnalyticsTab` class** | New `tk.Frame` subclass inserted before `GPSApp` — tab UI with odometer, trip stats, speed/altitude charts, trip history popup |
| **`GPSApp.__init__`** | Instantiates `AnalyticsManager`, calls `start_trip()`, sets `_active_tab = "live"` |
| **`GPSApp._build_ui`** | Adds row 1 (tab bar), shifts content to row 2, status bar to row 3; calls new builder methods |
| **`GPSApp._build_tab_bar`** | New method — builds Live / Analytics tab buttons in row 1 |
| **`GPSApp._build_live_frame`** | New method — wraps left panel + compass panel in `self._live_frame` at row 2 |
| **`GPSApp._build_analytics_frame`** | New method — places `AnalyticsTab` at row 2 |
| **`GPSApp._show_tab`** | New method — raises the correct frame and updates button styling |
| **`GPSApp._build_left_panel`** | Added `parent` parameter; grids into `parent` at row 0 instead of `self._root` at row 1 |
| **`GPSApp._build_compass_panel`** | Added `parent` parameter; grids into `parent` at row 0 instead of `self._root` at row 1 |
| **`GPSApp._build_status_bar`** | Changed grid row from 2 → 3 |
| **`GPSApp._update_display`** | Calls `self._analytics.record_point(d)`, `push_data(d)`, and `update_stats()` on every poll tick |
| **`GPSApp._on_close`** | Calls `self._analytics.close()` before stopping the reader thread |

---

## Files Created

### `scripts/init_gps_db.py`

Standalone utility script that creates `gps_tracks.db` in the GPS-Viewer root
directory. Creates three tables (`trips`, `track_points`, `odometer`) plus two
indexes. Seeds the odometer row with `INSERT OR IGNORE`. Safe to run multiple
times. Has a `__main__` guard.

---

## Syntax Check Results

| File | Result |
|------|--------|
| `gps_viewer.py` | ✓ OK (`py_compile` — no errors) |
| `scripts/init_gps_db.py` | ✓ OK (`py_compile` — no errors) |
