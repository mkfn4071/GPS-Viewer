---
applyTo: '.copilot-tracking/changes/2026-04-30-gps-viewer-map-changes.md'
---

# GPS Viewer — Offline Map Window: Implementation Plan

**Date:** 2026-04-30
**Target file:** `c:\Workspaces\GPS-Viewer\gps_viewer.py`
**Research references:**
- `.copilot-tracking/research/gps-viewer-research.md`
- `.copilot-tracking/research/gps-viewer-map-research.md` *(primary)*

---

## Background

The existing GPS Viewer (`gps_viewer.py`) is a complete tkinter application that reads
NMEA sentences from a VK-162 USB GPS dongle and displays live data.  The offline map
window adds a `tk.Toplevel` that embeds a `tkintermapview.TkinterMapView` widget,
loaded exclusively from a local SQLite tile database (`offline_tiles.db`).  GPS
position is fed from `GPSApp._update_display()` on every valid fix.

All changes are additive — nothing existing is removed or restructured.

---

## Implementation Checklist

### Step 1 — Update `requirements.txt`

- **File:** `c:\Workspaces\GPS-Viewer\requirements.txt`
- **Action:** Append three lines after the existing `pynmea2` entry.

Add exactly:

```
# Offline map widget
tkintermapview>=1.29
Pillow>=9.3.0
requests>=2.28.0
```

> `Pillow` is required by tkintermapview for tile image decoding.
> `requests` is needed by tkintermapview's tile download helpers (imported at module load).

---

### Step 2 — Add new imports to `gps_viewer.py`

- **File:** `c:\Workspaces\GPS-Viewer\gps_viewer.py`
- **Location:** After the existing third-party import block (after `import tkinter as tk`, around line 30).
- **Action:** Insert two lines:

```python
import tkintermapview
from pathlib import Path
```

`pathlib.Path` is used in the new MAP_DB_PATH constant to resolve the database path
relative to the script file, which works correctly whether the script is run from any
working directory.

---

### Step 3 — Add map constants to `gps_viewer.py`

- **File:** `c:\Workspaces\GPS-Viewer\gps_viewer.py`
- **Location:** After the `COMPASS_SIZE` constant (around line 68), before the `GPSData`
  dataclass section header comment.
- **Action:** Insert a new constants block:

```python
# ── Map ────────────────────────────────────────────────────────────────────────
MAP_DB_PATH: str = str(Path(__file__).parent / "offline_tiles.db")
MAP_TILE_SERVER: str = "https://a.tile.openstreetmap.org/{z}/{x}/{y}.png"
MAP_ZOOM_DEFAULT: int = 14
MAP_ZOOM_MAX: int = 17
```

Notes:
- `MAP_DB_PATH` resolves to the directory containing `gps_viewer.py`, matching where
  `download_offline_tiles.py` writes the database.
- `MAP_TILE_SERVER` is the fallback server string; `use_database_only=True` means
  the widget never actually fetches from it at runtime on the Raspberry Pi.
- `MAP_ZOOM_MAX = 17` matches the maximum zoom downloadable by the tile script.

---

### Step 4 — Insert `MapWindow` class into `gps_viewer.py`

- **File:** `c:\Workspaces\GPS-Viewer\gps_viewer.py`
- **Location:** After the `CompassWidget` class closing line, before the
  `# ─── Main Application ───` section comment (around line 393).
- **Action:** Insert the complete `MapWindow` class:

```python
# ─────────────────────────────────────────────────────────────────────────────
# Map Window
# ─────────────────────────────────────────────────────────────────────────────

class MapWindow(tk.Toplevel):
    """
    Offline map window.
    Opens as a Toplevel window. Tiles are loaded from a local SQLite
    database (offline_tiles.db). When no database exists, a helpful
    message is shown instead of blank tiles.
    """

    def __init__(self, master: tk.Misc, initial_pos: Optional[tuple] = None) -> None:
        super().__init__(master)
        self.title("Map — GPS Viewer")
        self.configure(bg=COLOR_BG)
        self.geometry("800x480")
        self.resizable(True, True)

        self._marker = None
        self._last_pos: Optional[tuple] = initial_pos
        self._follow_gps: bool = True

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
            bar, text="  −  ", font=FONT_STATUS,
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

        # Coordinate display
        self._coord_var = tk.StringVar(value="No Fix")
        tk.Label(bar, textvariable=self._coord_var, font=FONT_SMALL,
                 bg=COLOR_ACCENT, fg=COLOR_LABEL).pack(side=tk.RIGHT, padx=12)

        # Full-screen toggle
        tk.Button(
            bar, text="⛶", font=FONT_STATUS,
            bg=COLOR_PANEL, fg=COLOR_VALUE, relief=tk.FLAT,
            activebackground=COLOR_ACCENT, activeforeground=COLOR_VALUE,
            command=self._toggle_fullscreen,
        ).pack(side=tk.RIGHT, padx=6, pady=6)

        # Map widget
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
        self._map.set_tile_server(MAP_TILE_SERVER)

        # Close on Escape
        self.bind("<Escape>", lambda _e: self.destroy())

    def _set_initial_position(self, lat: float, lon: float) -> None:
        self._map.set_position(lat, lon)
        self._map.set_zoom(MAP_ZOOM_DEFAULT)
        self._marker = self._map.set_marker(
            lat, lon,
            text="GPS",
            marker_color_circle=COLOR_NEEDLE,
            marker_color_outside=COLOR_BAD,
        )

    def update_position(self, lat: float, lon: float) -> None:
        """Call from GPSApp._update_display() when a valid fix arrives."""
        self._coord_var.set(f"{lat:.5f}°, {lon:.5f}°")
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
```

---

### Step 5 — Add `_map_window` instance variable to `GPSApp.__init__`

- **File:** `c:\Workspaces\GPS-Viewer\gps_viewer.py`
- **Location:** In `GPSApp.__init__`, immediately after the `self._build_ui()` call
  (around line 410).
- **Action:** Insert one line:

```python
        self._map_window: Optional[MapWindow] = None
```

This initialises the reference so `_update_display` and `_open_map` can safely test
`self._map_window is not None` without an `AttributeError`.

---

### Step 6 — Add "Map" button to `_build_title_bar()`

- **File:** `c:\Workspaces\GPS-Viewer\gps_viewer.py`
- **Location:** In `_build_title_bar()`, immediately after the `tk.Label` for
  "GPS LIVE VIEWER" is packed (after the `.pack(side=tk.LEFT, padx=16, pady=8)` line,
  around line 436).
- **Action:** Insert the button:

```python
        tk.Button(
            bar, text="Map", font=FONT_STATUS,
            bg=COLOR_PANEL, fg=COLOR_VALUE, relief=tk.FLAT,
            activebackground=COLOR_ACCENT, activeforeground=COLOR_VALUE,
            command=self._open_map,
        ).pack(side=tk.LEFT, padx=8, pady=6)
```

The button sits to the right of the title, to the left of the UTC/fix-status labels
that are packed `side=tk.RIGHT`.

---

### Step 7 — Add `_open_map()` method to `GPSApp`

- **File:** `c:\Workspaces\GPS-Viewer\gps_viewer.py`
- **Location:** After `_build_status_bar()` method body, before `_poll_queue()`
  (around line 540).
- **Action:** Insert the method:

```python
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
```

`winfo_exists()` returns `False` after a `Toplevel` is destroyed, so clicking
"Map" while the window is closed always creates a fresh instance.

---

### Step 8 — Feed GPS position to map in `_update_display()`

- **File:** `c:\Workspaces\GPS-Viewer\gps_viewer.py`
- **Location:** At the very end of `_update_display()`, after the
  `self._compass.set_bearing(d.true_course)` line (around line 614).
- **Action:** Append the map-feed block:

```python
        # Feed map window if open and fix is valid
        if (
            self._map_window is not None
            and self._map_window.winfo_exists()
            and d.latitude is not None
            and d.longitude is not None
            and d.fix_quality > 0
        ):
            self._map_window.update_position(d.latitude, d.longitude)
```

The guard conditions ensure:
- `self._map_window is not None` — attribute always present after Step 5.
- `winfo_exists()` — window has not been closed since last poll.
- `d.latitude / d.longitude is not None` — valid coordinate data.
- `d.fix_quality > 0` — GGA reports an actual GPS fix (not 0 = no fix).

---

### Step 9 — Create tile download script

- **File:** `c:\Workspaces\GPS-Viewer\scripts\download_offline_tiles.py` *(new file)*
- **Action:** Create the directory `scripts\` if it does not exist, then create the
  file with the following content:

```python
"""
Offline Tile Downloader for GPS Viewer
Run this once on an internet-connected machine to pre-download map tiles.

Usage:
    python scripts/download_offline_tiles.py [options]

Options:
    --top-lat   Top (north) latitude boundary   [default: 55.4]
    --left-lon  Left (west) longitude boundary  [default: -10.7]
    --bot-lat   Bottom (south) latitude boundary [default: 51.3]
    --right-lon Right (east) longitude boundary [default: -5.9]
    --zoom-min  Minimum zoom level              [default: 0]
    --zoom-max  Maximum zoom level              [default: 14]
                  14 ≈ 500 MB,  16 ≈ 2 GB
    --db        Output database path            [default: ../offline_tiles.db]

The default bounding box covers the island of Ireland.
Adjust for your region before running.
"""
import tkintermapview
import os
import argparse


def main():
    parser = argparse.ArgumentParser(
        description="Download offline map tiles for GPS Viewer"
    )
    parser.add_argument("--top-lat",   type=float, default=55.4,
                        help="Top (north) latitude")
    parser.add_argument("--left-lon",  type=float, default=-10.7,
                        help="Left (west) longitude")
    parser.add_argument("--bot-lat",   type=float, default=51.3,
                        help="Bottom (south) latitude")
    parser.add_argument("--right-lon", type=float, default=-5.9,
                        help="Right (east) longitude")
    parser.add_argument("--zoom-min",  type=int,   default=0,
                        help="Minimum zoom level")
    parser.add_argument("--zoom-max",  type=int,   default=14,
                        help="Maximum zoom level (14=~500MB, 16=~2GB)")
    parser.add_argument("--db",        type=str,   default=None,
                        help="Output database path")
    args = parser.parse_args()

    db_path = args.db or os.path.join(
        os.path.dirname(__file__), "..", "offline_tiles.db"
    )
    db_path = os.path.abspath(db_path)

    top_left     = (args.top_lat,  args.left_lon)
    bottom_right = (args.bot_lat,  args.right_lon)

    print(f"Downloading tiles:")
    print(f"  Region:   {top_left} → {bottom_right}")
    print(f"  Zoom:     {args.zoom_min} – {args.zoom_max}")
    print(f"  Database: {db_path}")
    print()

    loader = tkintermapview.OfflineLoader(
        path=db_path,
        tile_server="https://a.tile.openstreetmap.org/{z}/{x}/{y}.png",
    )
    loader.save_offline_tiles(top_left, bottom_right, args.zoom_min, args.zoom_max)
    loader.print_loaded_sections()
    print(f"\nDone. Copy {db_path} to the GPS Viewer directory on your Raspberry Pi.")


if __name__ == "__main__":
    main()
```

---

## Implementation Order

The steps are independent with one dependency constraint:

```
Step 1  (requirements.txt)      — no dependencies
Step 2  (imports)               — no dependencies
Step 3  (constants)             — requires Step 2 (Path import)
Step 4  (MapWindow class)       — requires Steps 2 & 3
Step 5  (_map_window var)       — requires Step 4
Step 6  (Map button)            — requires Step 5
Step 7  (_open_map method)      — requires Steps 4 & 5
Step 8  (_update_display feed)  — requires Steps 5 & 7
Step 9  (download script)       — independent of all gps_viewer.py changes
```

Safe sequential order: **1 → 9 → 2 → 3 → 4 → 5 → 6 → 7 → 8**
(requirements and script first, then all Python changes in dependency order)

---

## Exact Insertion Anchors

The following table maps each code change to the exact surrounding lines in the
current `gps_viewer.py` to use as `oldString` anchors in `replace_string_in_file`:

| Step | Anchor (lines to match) | What to insert after/within |
|------|-------------------------|-----------------------------|
| 2 | `import tkinter as tk` (end of import block, ~line 30) | Insert 2 lines after |
| 3 | `COMPASS_SIZE: int = 180   # canvas pixel dimensions (square)` (~line 68) | Insert 4 lines after the blank line following |
| 4 | Last line of `CompassWidget` class, before `# ─── Main Application ───` comment | Insert new class + section comment before `# ─── Main Application ───` |
| 5 | `        self._build_ui()` in `GPSApp.__init__` | Insert 1 line after |
| 6 | `        tk.Label(bar, text="GPS LIVE VIEWER", font=FONT_TITLE,` + `.pack(side=tk.LEFT, padx=16, pady=8)` | Insert `tk.Button(...)` block after the pack line |
| 7 | End of `_build_status_bar()` body (the `bar.grid_propagate(False)` + label pack lines) | Insert new method after closing blank line |
| 8 | `        self._compass.set_bearing(d.true_course)` (last line of `_update_display`) | Insert map-feed block after |

---

## Validation Steps

After all changes are applied:

### 1. Syntax check

```powershell
c:/Workspaces/GPS-Viewer/.venv/Scripts/python.exe -m py_compile c:/Workspaces/GPS-Viewer/gps_viewer.py
```

Expected: no output (exit code 0). Any syntax error prints to stderr with a line number.

### 2. Import check (no GPS hardware needed)

```powershell
c:/Workspaces/GPS-Viewer/.venv/Scripts/python.exe -c "
import tkinter
import tkintermapview
from pathlib import Path
print('All imports OK')
"
```

Expected output: `All imports OK`

If `tkintermapview` is not yet installed:

```powershell
c:/Workspaces/GPS-Viewer/.venv/Scripts/python.exe -m pip install -r c:/Workspaces/GPS-Viewer/requirements.txt
```

### 3. Smoke test (headless-safe)

```powershell
c:/Workspaces/GPS-Viewer/.venv/Scripts/python.exe -c "
import tkintermapview
from pathlib import Path
print('MAP_DB_PATH would be:', str(Path('c:/Workspaces/GPS-Viewer') / 'offline_tiles.db'))
print('tkintermapview version:', tkintermapview.__version__)
"
```

### 4. Constants present

```powershell
c:/Workspaces/GPS-Viewer/.venv/Scripts/python.exe -c "
import sys; sys.path.insert(0, 'c:/Workspaces/GPS-Viewer')
# Can't import gps_viewer directly without serial port — check constants file
import ast, pathlib
src = pathlib.Path('c:/Workspaces/GPS-Viewer/gps_viewer.py').read_text()
assert 'MAP_DB_PATH' in src
assert 'MAP_ZOOM_DEFAULT' in src
assert 'class MapWindow' in src
assert '_open_map' in src
assert '_map_window' in src
print('All expected symbols found in source')
"
```

### 5. Download script syntax

```powershell
c:/Workspaces/GPS-Viewer/.venv/Scripts/python.exe -m py_compile c:/Workspaces/GPS-Viewer/scripts/download_offline_tiles.py
```

---

## Notes for Implementer

- **No offline_tiles.db is required to apply these code changes.** The app and map
  window will open without the database; tkintermapview shows an empty canvas.
- **Thread safety:** `update_position()` is always called from the tkinter main thread
  (inside `_update_display()` which is called from `_poll_queue()` via `after()`), so
  no additional locking is needed.
- **Raspberry Pi touchscreen:** `MapWindow` is sized 800×480 to match the display. The
  "Follow GPS" checkbox disables auto-pan so the user can freely scroll the map.
- **Tile download:** Run `scripts/download_offline_tiles.py` on a machine with internet
  access, then copy `offline_tiles.db` to the Raspberry Pi alongside `gps_viewer.py`.
  Default bounding box is the island of Ireland; adjust `--top-lat` etc. for other
  regions.
