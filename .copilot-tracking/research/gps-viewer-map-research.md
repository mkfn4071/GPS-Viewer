# GPS Viewer — Offline Map Window Research

**Date:** 2026-04-30
**Platform:** Raspberry Pi OS (Debian Bullseye/Bookworm), Python 3.9+
**UI:** tkinter, 800×480 touchscreen (dark theme)

---

## 1. Library Comparison

| Criterion | **tkintermapview** | **Folium + tkinterweb** | **PyQGIS / staticmap** |
|---|---|---|---|
| **Tkinter-native** | Yes — is a `tk.Canvas`-based widget | No — renders HTML inside tkinter via TkHTML engine | No — separate process / no tkinter widget |
| **Offline support** | First-class: `database_path` + `use_database_only=True` | Partial: must bundle all Leaflet JS/CSS; JS execution via TkHTML is unreliable | PyQGIS: heavy install (~1 GB); staticmap: static PNG only |
| **Live position updates** | `marker.set_position(lat, lon)` — immediate, thread-safe via tkinter `after()` | Requires page reload or injected JS — fragile | N/A for staticmap; PyQGIS is too heavy for RPi |
| **Zoom / pan interaction** | Mouse scroll + drag built in; touch events passable | Leaflet zoom/pan works if JS executes — not guaranteed in TkHTML | N/A |
| **Scale bar** | Not built-in; easy to draw as overlay on the canvas | Built into Leaflet | N/A |
| **Tile sources** | Any XYZ tile server; custom SQLite DB | Any XYZ server via Leaflet; offline requires bundling assets | staticmap: any XYZ server |
| **Raspberry Pi weight** | ~5 MB (pure Python + Pillow) | tkinterweb ~15 MB + Pillow; unreliable JS on ARM | PyQGIS ~1 GB; not suitable |
| **Dark theme** | Full: set background colour, marker colour | Limited — needs custom CSS | N/A |
| **Maintenance** | tkintermapview 1.29 (2023); stable | tkinterweb 4.25.2 (Apr 2026); active | PyQGIS active but overkill |
| **API complexity** | Low — 3 lines to embed and set position | High — HTML generation + HTTP server + webview lifecycle | High |

### Verdict

**tkintermapview is the clear winner** for this use case. It is a native tkinter widget, integrates directly with `tk.Tk`/`tk.Toplevel`, has a built-in SQLite offline tile database, supports live marker position updates with a single method call, and runs efficiently on ARM hardware.

---

## 2. Recommended Architecture

### Component Diagram

```
┌────────────────────────────────────────────────────────┐
│  GPS Serial Port (/dev/ttyACM0 / VK162 USB dongle)     │
└──────────────────────┬─────────────────────────────────┘
                       │ raw NMEA bytes
┌──────────────────────▼─────────────────────────────────┐
│  GPSReader (Thread, daemon=True)      [EXISTING]        │
│  · Parses NMEA sentences via pynmea2                    │
│  · Pushes GPSData snapshots → queue.Queue               │
└──────────────────────┬─────────────────────────────────┘
                       │ GPSData every ~1 s
┌──────────────────────▼─────────────────────────────────┐
│  GPSApp._poll_queue()  (100 ms after() loop)  [EXISTING]│
│  · Drains queue                                         │
│  · Updates StringVars / compass widget                  │
│  · NEW ──► calls MapWindow.update_position(lat, lon)    │
└──────────────────────┬─────────────────────────────────┘
                       │ (only when map window is open)
┌──────────────────────▼─────────────────────────────────┐
│  MapWindow  (tk.Toplevel)               [NEW]           │
│  ┌────────────────────────────────────────────────────┐ │
│  │  TkinterMapView  (tk.Canvas subclass)              │ │
│  │  · database_path = "offline_tiles.db"              │ │
│  │  · use_database_only = True                        │ │
│  │  · max_zoom = 17                                   │ │
│  │  · GPS marker: self._marker (PositionMarker)       │ │
│  │  · marker.set_position(lat, lon) on each update    │ │
│  └────────────────────────────────────────────────────┘ │
│  · "Centre on GPS" button                               │
│  · Zoom +/- buttons (touch-friendly, 44px hit areas)    │
│  · Scale bar (drawn on a tk.Canvas overlay)             │
└────────────────────────────────────────────────────────┘

Offline tile database (SQLite) on SD card:
  ~/gps_viewer/offline_tiles.db
  · Downloaded once with internet using OfflineLoader
  · OSM or Google-style tiles, zoom 0–17
  · ~500 MB for a country-sized region at z0–14
```

---

## 3. Offline Tile Storage

### tkintermapview's SQLite Database (Recommended)

tkintermapview uses its own SQLite schema (not MBTiles). Tiles are downloaded
from any XYZ tile server and stored with the key `(server_url, z, x, y)`.

**Pre-download script** — run once with internet connectivity:

```python
# scripts/download_offline_tiles.py
import tkintermapview
import os

# ── Define the bounding box for your operating region ────────────────────────
# Example: Ireland
TOP_LEFT     = (55.4, -10.7)   # (lat, lon) NW corner
BOTTOM_RIGHT = (51.3, -5.9)    # (lat, lon) SE corner
ZOOM_MIN     = 0
ZOOM_MAX     = 14              # z14 ≈ 10 m/tile; z17 ≈ 1 m/tile (much larger DB)

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "offline_tiles.db")

loader = tkintermapview.OfflineLoader(
    path=DB_PATH,
    tile_server="https://a.tile.openstreetmap.org/{z}/{x}/{y}.png",
)

print(f"Downloading tiles to: {DB_PATH}")
loader.save_offline_tiles(TOP_LEFT, BOTTOM_RIGHT, ZOOM_MIN, ZOOM_MAX)
loader.print_loaded_sections()
print("Done.")
```

Run with: `python scripts/download_offline_tiles.py`

### Approximate tile counts / database sizes

| Zoom range | Approx tiles (Ireland-sized) | Approx DB size |
|---|---|---|
| 0–10 | ~5 000 | ~50 MB |
| 0–12 | ~20 000 | ~200 MB |
| 0–14 | ~80 000 | ~500 MB |
| 0–16 | ~300 000 | ~2 GB |
| 0–17 | ~1 200 000 | ~8 GB |

**Recommendation:** z0–14 for general navigation. Add z15–16 only for small
areas of interest (e.g. home area) using a second `save_offline_tiles()` call
with a tighter bounding box.

### Alternative: Pre-built MBTiles from BBBike

BBBike (<https://extract.bbbike.org/?format=mbtiles-shortbread.zip>) provides
pre-built MBTiles for custom regions. These are in a different SQLite schema
from tkintermapview's DB. A thin adapter would be needed to serve them as an
XYZ tile server locally, making them significantly more complex. **Not
recommended** — use tkintermapview's `OfflineLoader` directly.

---

## 4. Code Patterns

### 4.1 MapWindow class — Toplevel with embedded TkinterMapView

```python
# In gps_viewer.py (new class)
import tkintermapview
from pathlib import Path

DB_PATH = str(Path(__file__).parent / "offline_tiles.db")
MAP_TILE_SERVER = "https://a.tile.openstreetmap.org/{z}/{x}/{y}.png"
MAP_ZOOM_DEFAULT = 14
MAP_ZOOM_MAX = 17

# Colours matching the dark theme
COLOR_MARKER = "#e94560"   # same as COLOR_NEEDLE


class MapWindow(tk.Toplevel):
    """
    Offline map window using tkintermapview.
    Opens as a Toplevel; can be embedded in a frame instead by passing
    a tk.Frame as master and using pack/grid instead of geometry().
    """

    def __init__(self, master: tk.Misc, initial_pos: tuple[float, float] | None = None) -> None:
        super().__init__(master)
        self.title("Map — GPS Viewer")
        self.configure(bg=COLOR_BG)
        self.geometry("800x440")            # leaves room for button bar
        self.resizable(True, True)

        self._marker: tkintermapview.CanvasPositionMarker | None = None
        self._last_pos: tuple[float, float] | None = initial_pos
        self._follow_gps = True            # auto-centre on GPS position

        self._build_ui()

        if initial_pos:
            self._set_initial_position(*initial_pos)

    # ── Build ──────────────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        # Button bar at the top
        bar = tk.Frame(self, bg=COLOR_ACCENT, height=40)
        bar.pack(side=tk.TOP, fill=tk.X)
        bar.pack_propagate(False)

        tk.Button(
            bar, text="Centre", font=FONT_SMALL,
            bg=COLOR_ACCENT, fg=COLOR_TITLE, relief=tk.FLAT,
            command=self._centre_on_gps,
        ).pack(side=tk.LEFT, padx=8, pady=4)

        tk.Button(
            bar, text="Zoom +", font=FONT_SMALL,
            bg=COLOR_ACCENT, fg=COLOR_TITLE, relief=tk.FLAT,
            command=lambda: self._map.set_zoom(min(self._map.zoom + 1, MAP_ZOOM_MAX)),
        ).pack(side=tk.LEFT, padx=4, pady=4)

        tk.Button(
            bar, text="Zoom −", font=FONT_SMALL,
            bg=COLOR_ACCENT, fg=COLOR_TITLE, relief=tk.FLAT,
            command=lambda: self._map.set_zoom(max(self._map.zoom - 1, 0)),
        ).pack(side=tk.LEFT, padx=4, pady=4)

        self._follow_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            bar, text="Follow GPS", font=FONT_SMALL, variable=self._follow_var,
            bg=COLOR_ACCENT, fg=COLOR_TITLE, selectcolor=COLOR_PANEL,
            activebackground=COLOR_ACCENT, relief=tk.FLAT,
            command=lambda: setattr(self, "_follow_gps", self._follow_var.get()),
        ).pack(side=tk.LEFT, padx=8, pady=4)

        # Map widget — offline only
        self._map = tkintermapview.TkinterMapView(
            self,
            width=800,
            height=400,
            corner_radius=0,
            database_path=DB_PATH,
            use_database_only=True,
            max_zoom=MAP_ZOOM_MAX,
        )
        self._map.pack(fill=tk.BOTH, expand=True)
        self._map.set_tile_server(MAP_TILE_SERVER)

    # ── Position updates ───────────────────────────────────────────────────────

    def _set_initial_position(self, lat: float, lon: float) -> None:
        self._map.set_position(lat, lon)
        self._map.set_zoom(MAP_ZOOM_DEFAULT)
        self._marker = self._map.set_marker(
            lat, lon,
            text="GPS",
            marker_color_circle=COLOR_MARKER,
            marker_color_outside=COLOR_BAD,
        )

    def update_position(self, lat: float, lon: float) -> None:
        """
        Call from GPSApp._poll_queue() whenever a new valid fix arrives.
        Safe to call from the main tkinter thread (called via after()).
        """
        if self._marker is None:
            self._set_initial_position(lat, lon)
        else:
            self._marker.set_position(lat, lon)

        if self._follow_gps:
            # Smoothly keep the position centred without resetting zoom
            self._map.set_position(lat, lon)

        self._last_pos = (lat, lon)

    def _centre_on_gps(self) -> None:
        if self._last_pos:
            self._map.set_position(*self._last_pos)
```

### 4.2 Opening the map from GPSApp

Add a "Map" button to the title bar and a reference to the MapWindow:

```python
# Inside GPSApp.__init__, after _build_ui():
self._map_window: MapWindow | None = None

# In _build_title_bar(), add:
tk.Button(
    bar, text="Map", font=FONT_STATUS,
    bg=COLOR_ACCENT, fg=COLOR_VALUE, relief=tk.FLAT,
    command=self._open_map,
).pack(side=tk.LEFT, padx=8, pady=4)
```

```python
def _open_map(self) -> None:
    """Open (or raise) the offline map window."""
    if self._map_window is None or not self._map_window.winfo_exists():
        pos = None
        if self._data.latitude and self._data.longitude:
            pos = (self._data.latitude, self._data.longitude)
        self._map_window = MapWindow(self._root, initial_pos=pos)
    else:
        self._map_window.lift()
        self._map_window.focus_force()
```

### 4.3 Feeding GPS position into the map

Inside the existing `_update_display()` method, add at the end:

```python
def _update_display(self) -> None:
    # ... existing code ...

    # Feed map if open and fix is valid
    if (
        self._map_window is not None
        and self._map_window.winfo_exists()
        and d.latitude is not None
        and d.longitude is not None
        and d.fix_quality > 0                  # only with a valid fix
    ):
        self._map_window.update_position(d.latitude, d.longitude)
```

### 4.4 Pre-download script (full, ready to run)

See §3 above. Run on any machine with internet:

```bash
# On development machine (once, before Pi deployment)
pip install tkintermapview requests Pillow
python scripts/download_offline_tiles.py

# Copy the resulting offline_tiles.db to the Raspberry Pi
scp offline_tiles.db pi@raspberrypi.local:~/gps_viewer/
```

---

## 5. New Dependencies

Add to `requirements.txt`:

```
# Existing
pyserial>=3.5
pynmea2>=1.18.0

# New — offline map
tkintermapview>=1.29
Pillow>=9.3.0
requests>=2.28.0
```

Install on the Raspberry Pi:

```bash
pip install "tkintermapview>=1.29" "Pillow>=9.3.0" "requests>=2.28.0"
# OR (if using system Python / no venv):
pip3 install --user "tkintermapview>=1.29" "Pillow>=9.3.0" "requests>=2.28.0"
```

**Note on Pillow on Raspberry Pi OS:** The ARM wheels are available on PyPI for
Python 3.9+. If the wheel fails, install the system package first:

```bash
sudo apt install python3-pil python3-pil.imagetk
```

---

## 6. Integration Approach — Embedded Frame vs Toplevel

| Approach | Pros | Cons |
|---|---|---|
| `tk.Toplevel` (recommended) | No changes to existing 800×480 layout; user can move/resize; easy to open/close | Two windows on screen; RPi may not handle well on 800×480 |
| Embedded `tk.Frame` (tab) | Single window; clean layout | Requires restructuring existing UI into tabs (ttk.Notebook) or replacing the compass panel |
| Embedded `tk.Frame` (side by side) | Visible alongside telemetry | 800×480 is too narrow for both panels side by side |

**Recommendation:** Start with `tk.Toplevel` at 800×480 (full screen) opened
by a "Map" button. The Toplevel can be made full-screen with
`self.attributes("-fullscreen", True)` for touchscreen operation.

For future work: wrap the main UI in a `ttk.Notebook` with "Data" and "Map"
tabs — this gives a single-window, tab-switching experience suitable for the
touchscreen size.

---

## 7. Limitations and Caveats

1. **Tile coverage gaps:** `use_database_only=True` shows blank grey tiles for
   any area or zoom level not pre-downloaded. Plan the bounding box and zoom
   range carefully before deployment.

2. **Tile server terms:** OSM tile usage policy requires attribution. For
   production embedded use, consider downloading tiles from a self-hosted
   server or using a permitted bulk-download service. Google Maps tiles
   (`mt0.google.com`) violate Google's ToS if used offline — use OSM tiles
   for the offline database.

3. **SD card write endurance:** SQLite read is fine; the tile database is read
   only after the initial download. No concerns.

4. **Zoom level 14 limit:** At z14, individual map tiles are ~2.4 km ×
   2.4 km. Street-level detail is visible but not finest. Add z15–16 for
   a smaller area to get sub-100 m precision tiles.

5. **tkintermapview thread safety:** `set_position()` and
   `marker.set_position()` must be called from the main tkinter thread
   (which they are, since `_update_display` runs inside `after()`).

6. **Performance:** tkintermapview tiles are loaded on a background thread and
   rendered with Pillow. On RPi 4 this is smooth. On RPi 3B+ it may stutter
   at rapid zoom changes — limit max displayed zoom to 16.

7. **tkintermapview is effectively unmaintained** (last release 2023, 72 open
   issues). It is stable for the feature set used here. Monitor the fork at
   <https://github.com/TomSchimansky/TkinterMapView/pulls> for bugfixes.

---

## 8. Summary of Findings

| Decision | Choice | Reason |
|---|---|---|
| Map library | **tkintermapview 1.29** | Native tkinter widget; first-class offline SQLite DB; simple Python API; lightweight on ARM |
| Tile format | **tkintermapview SQLite DB** | Simplest path: `OfflineLoader` downloads and stores tiles; no separate tile server needed |
| Tile source | **OpenStreetMap** (OSM) | Free, no API key, permissive offline use with attribution |
| Window type | **tk.Toplevel** | Leaves existing 800×480 data layout untouched; opened on demand |
| GPS integration | `MapWindow.update_position()` called from `_update_display()` | Runs in main thread; no additional threading needed |
| Tile download | `OfflineLoader.save_offline_tiles()` script | Run once on a networked machine, copy DB to Pi |
