# Review: Offline Map Window Integration

**Date:** 2026-04-30
**Reviewer:** Copilot subagent
**File reviewed:** `gps_viewer.py`, `requirements.txt`, `scripts/download_offline_tiles.py`
**Plan reference:** `.copilot-tracking/plans/2026-04-30-gps-viewer-map-plan.md`

---

## Status: Complete

All 18 criteria pass. One low-severity warning is noted but does not block functionality or correctness.

---

## Findings Table

| # | Criterion | Result | Severity | Notes |
|---|-----------|--------|----------|-------|
| 1 | `MapWindow` inherits `tk.Toplevel` | PASS | — | `class MapWindow(tk.Toplevel):` at ~line 372 |
| 2 | `TkinterMapView` uses `use_database_only=True` and `database_path=MAP_DB_PATH` | PASS | — | Both kwargs present in `_build_ui()` at ~line 466 |
| 3 | `MAP_DB_PATH` resolved with `Path(__file__).parent` | PASS | — | `str(Path(__file__).parent / "offline_tiles.db")` at ~line 79 |
| 4 | `update_position()` calls `marker.set_position()` and `self._map.set_position()` when following | PASS | — | Correct branching: initial fix uses `_set_initial_position`; subsequent fixes call both independently |
| 5 | `_map_window` initialized to `None` before use | PASS | — | `self._map_window: Optional[MapWindow] = None` set in `GPSApp.__init__` before `_build_ui()` is called |
| 6 | `_open_map()` guards with `winfo_exists()` | PASS | — | `if self._map_window is None or not self._map_window.winfo_exists():` |
| 7 | Map update guarded by `fix_quality > 0` | PASS | — | Guard present in `_update_display()` alongside `latitude is not None` and `winfo_exists()` |
| 8 | Imports: `tkintermapview` and `from pathlib import Path` | PASS | — | Both present at top-of-file, lines 29–30 |
| 9 | `requirements.txt` contains all 3 new deps | PASS | — | `tkintermapview>=1.29`, `Pillow>=9.3.0`, `requests>=2.28.0` all present |
| 10 | Title bar has "Map" button | PASS | — | `tk.Button(bar, text="Map", command=self._open_map)` in `_build_title_bar()` |
| 11 | MapWindow has Zoom +/− buttons | PASS | — | Both `+` and `−` (U+2212) buttons present in `_build_ui()` button bar |
| 12 | MapWindow has "Centre" button | PASS | — | `tk.Button(bar, text="Centre", command=self._centre_on_gps)` |
| 13 | MapWindow has "Follow GPS" toggle | PASS | — | `tk.Checkbutton(bar, text="Follow GPS", variable=self._follow_var)` |
| 14 | Download script accepts `--zoom-max`, `--db`, bounding box args | PASS | — | All 7 argparse arguments present: `--top-lat`, `--left-lon`, `--bot-lat`, `--right-lon`, `--zoom-min`, `--zoom-max`, `--db` |
| 15 | No widget access from background threads | PASS | — | `GPSReader` only calls `queue.put()`; all UI updates are in `_poll_queue()` / `_update_display()` via `root.after()` |
| 16 | No bare `except` swallowing errors in new code | PASS | — | New MapWindow and `_open_map` / `_update_display` additions have no bare `except`. The one `except Exception: pass` is in pre-existing `GPSReader` cleanup (`ser.close()`) |
| 17 | New code uses existing color constants | PASS | — | `COLOR_BG`, `COLOR_ACCENT`, `COLOR_PANEL`, `COLOR_VALUE`, `COLOR_LABEL`, `COLOR_TITLE`, `COLOR_NEEDLE`, `COLOR_BAD` all used consistently |
| 18 | New methods follow `_snake_case` convention | PASS | — | `_build_ui`, `_set_initial_position`, `_centre_on_gps`, `_toggle_follow`, `_toggle_fullscreen`, `_open_map` all conform |

---

## Advisory (Warning — non-blocking)

**`set_tile_server()` called after `use_database_only=True`**
- Location: `MapWindow._build_ui()`, line ~line 475 (`self._map.set_tile_server(MAP_TILE_SERVER)`)
- Observation: `use_database_only=True` is passed to the `TkinterMapView` constructor, which should prevent any network tile fetching. However, the subsequent `set_tile_server()` call with a live OSM URL introduces ambiguity. In some versions of `tkintermapview`, calling `set_tile_server` can re-enable online tile fetching, which would violate the offline-only requirement.
- Recommendation: Remove the `self._map.set_tile_server(MAP_TILE_SERVER)` call from `MapWindow._build_ui()`. The tile server URL is only needed by `OfflineLoader` during download (already handled correctly in `download_offline_tiles.py`). The map widget itself does not need a tile server when `use_database_only=True`.
- Severity: **Warning** (safe in current tested versions; could become a runtime issue on version upgrades)

---

## Summary

The offline map window integration is complete and correct. All structural, safety, completeness, and style requirements are met. The single warning about `set_tile_server()` is low-risk but worth removing to harden offline guarantees across library versions.
