"""
GPS Viewer — Tile Download Manager

Standalone UI for managing offline map tile downloads.
Select states by region, set zoom range, check coverage, and monitor
live download progress. Run on an internet-connected machine, then copy
offline_tiles.db to the Raspberry Pi alongside gps_viewer.py.

Usage:
    python tile_download_manager.py
"""

import math
import os
import queue
import sqlite3
import threading
import time
from pathlib import Path
from typing import Dict, Generator, List, Optional, Set, Tuple

import requests
import tkintermapview
import tkinter as tk
from tkinter import ttk

# ── Paths ──────────────────────────────────────────────────────────────────────
DB_PATH = str(Path(__file__).parent / "offline_tiles.db")
TILE_SERVER = "https://a.tile.openstreetmap.org/{z}/{x}/{y}.png"
USER_AGENT = "GPS-Viewer/1.0 (offline tile cache; non-commercial personal use)"

# ── Window ─────────────────────────────────────────────────────────────────────
WIN_WIDTH  = 1500
WIN_HEIGHT = 760

# ── Colors (matches gps_viewer.py dark theme) ──────────────────────────────────
COLOR_BG     = "#1a1a2e"
COLOR_PANEL  = "#16213e"
COLOR_ACCENT = "#0f3460"
COLOR_VALUE  = "#00d4ff"
COLOR_LABEL  = "#8892b0"
COLOR_GOOD   = "#00ff88"
COLOR_WARN   = "#ffcc00"
COLOR_BAD    = "#ff4444"
COLOR_TITLE  = "#e0e0e0"

# ── Fonts ──────────────────────────────────────────────────────────────────────
FONT_TITLE  = ("Helvetica", 15, "bold")
FONT_HEADER = ("Helvetica", 11, "bold")
FONT_LABEL  = ("Helvetica", 10)
FONT_VALUE  = ("Helvetica", 11, "bold")
FONT_SMALL  = ("Helvetica", 9)
FONT_MONO   = ("Courier", 9)

# ── State bounding boxes: (top_lat, left_lon, bot_lat, right_lon) ──────────────
STATES: Dict[str, Tuple[float, float, float, float]] = {
    # New England
    "Connecticut":    (42.1, -73.7,  40.9, -71.8),
    "Maine":          (47.5, -71.1,  43.1, -66.9),
    "Massachusetts":  (42.9, -73.5,  41.2, -69.9),
    "New Hampshire":  (45.3, -72.6,  42.7, -70.6),
    "Rhode Island":   (42.0, -71.9,  41.1, -71.1),
    "Vermont":        (45.0, -73.4,  42.7, -71.5),
    # Mid-Atlantic
    "Delaware":       (39.8, -75.8,  38.4, -75.0),
    "Maryland":       (39.7, -79.5,  37.9, -75.0),
    "New Jersey":     (41.4, -75.6,  38.9, -73.9),
    "New York":       (45.0, -79.8,  40.5, -71.9),
    "Pennsylvania":   (42.3, -80.5,  39.7, -74.7),
    "Washington DC":  (38.99,-77.12, 38.79,-76.91),
    # South Atlantic
    "Florida":        (31.0, -87.6,  24.4, -80.0),
    "Georgia":        (35.0, -85.6,  30.3, -80.8),
    "North Carolina": (36.6, -84.3,  33.8, -75.5),
    "South Carolina": (35.2, -83.4,  32.0, -78.5),
    "Virginia":       (39.5, -83.7,  36.5, -75.2),
    "West Virginia":  (40.6, -82.6,  37.2, -77.7),
    # Midwest
    "Illinois":       (42.5, -91.5,  36.9, -87.0),
    "Indiana":        (41.8, -88.1,  37.7, -84.7),
    "Iowa":           (43.5, -96.6,  40.4, -90.1),
    "Kansas":         (40.0, -102.1, 36.9, -94.6),
    "Michigan":       (48.3, -90.4,  41.7, -82.4),
    "Minnesota":      (49.4, -97.2,  43.5, -89.5),
    "Missouri":       (40.6, -95.8,  35.9, -89.1),
    "Nebraska":       (43.0, -104.1, 40.0, -95.3),
    "North Dakota":   (49.0, -104.1, 45.9, -96.6),
    "Ohio":           (42.3, -84.8,  38.4, -80.5),
    "South Dakota":   (45.9, -104.1, 42.5, -96.4),
    "Wisconsin":      (47.1, -92.9,  42.5, -86.8),
    # South
    "Alabama":        (35.0, -88.5,  30.1, -84.9),
    "Arkansas":       (36.5, -94.6,  33.0, -89.6),
    "Kentucky":       (39.1, -89.6,  36.5, -81.9),
    "Louisiana":      (33.0, -94.0,  28.9, -88.8),
    "Mississippi":    (35.0, -91.7,  30.1, -88.1),
    "Oklahoma":       (37.0, -103.0, 33.6, -94.4),
    "Tennessee":      (36.7, -90.3,  34.9, -81.6),
    "Texas":          (36.5, -106.6, 25.8, -93.5),
    # Mountain West
    "Arizona":        (37.0, -114.8, 31.3, -109.0),
    "Colorado":       (41.0, -109.1, 36.9, -102.0),
    "Idaho":          (49.0, -117.2, 41.9, -111.0),
    "Montana":        (49.0, -116.0, 44.4, -104.0),
    "Nevada":         (42.0, -120.0, 35.0, -114.0),
    "New Mexico":     (37.0, -109.1, 31.3, -103.0),
    "Oregon":         (46.2, -124.6, 41.9, -116.5),
    "Utah":           (42.0, -114.1, 36.9, -109.0),
    "Washington":     (49.0, -124.7, 45.5, -116.9),
    "Wyoming":        (45.0, -111.1, 40.9, -104.0),
    # West Coast
    "California":     (42.0, -124.4, 32.5, -114.1),
}

REGIONS: Dict[str, List[str]] = {
    "New England":    ["Connecticut", "Maine", "Massachusetts", "New Hampshire", "Rhode Island", "Vermont"],
    "Mid-Atlantic":   ["Delaware", "Maryland", "New Jersey", "New York", "Pennsylvania", "Washington DC"],
    "South Atlantic": ["Florida", "Georgia", "North Carolina", "South Carolina", "Virginia", "West Virginia"],
    "Midwest":        ["Illinois", "Indiana", "Iowa", "Kansas", "Michigan", "Minnesota", "Missouri",
                       "Nebraska", "North Dakota", "Ohio", "South Dakota", "Wisconsin"],
    "South":          ["Alabama", "Arkansas", "Kentucky", "Louisiana", "Mississippi",
                       "Oklahoma", "Tennessee", "Texas"],
    "Mountain West":  ["Arizona", "Colorado", "Idaho", "Montana", "Nevada", "New Mexico",
                       "Oregon", "Utah", "Washington", "Wyoming"],
    "West Coast":     ["California"],
}

EAST_OF_COLORADO = {
    s for region, states in REGIONS.items()
    if region not in ("Mountain West", "West Coast")
    for s in states
}


# ── Tile math ──────────────────────────────────────────────────────────────────

def lat_lon_to_tile(lat: float, lon: float, zoom: int) -> Tuple[int, int]:
    n = 1 << zoom
    lat_r = math.radians(lat)
    x = int((lon + 180.0) / 360.0 * n)
    y = int((1.0 - math.log(math.tan(lat_r) + 1.0 / math.cos(lat_r)) / math.pi) / 2.0 * n)
    return max(0, min(n - 1, x)), max(0, min(n - 1, y))


def count_tiles_bbox(top_lat: float, left_lon: float, bot_lat: float, right_lon: float, zoom: int) -> int:
    x0, y0 = lat_lon_to_tile(top_lat, left_lon, zoom)
    x1, y1 = lat_lon_to_tile(bot_lat, right_lon, zoom)
    return (abs(x1 - x0) + 1) * (abs(y1 - y0) + 1)


# ── Database helpers ───────────────────────────────────────────────────────────

def get_db_stats(db_path: str) -> dict:
    if not os.path.exists(db_path):
        return {"size_mb": 0.0, "tile_count": 0, "sections": []}
    size_mb = os.path.getsize(db_path) / (1024 * 1024)
    try:
        con = sqlite3.connect(db_path, timeout=5)
        tile_count = con.execute("SELECT COUNT(*) FROM tiles").fetchone()[0]
        try:
            sections = con.execute("SELECT * FROM sections").fetchall()
        except sqlite3.OperationalError:
            sections = []
        con.close()
        return {"size_mb": size_mb, "tile_count": tile_count, "sections": sections}
    except Exception:
        return {"size_mb": size_mb, "tile_count": 0, "sections": []}


def init_db(db_path: str) -> None:
    """Ensure the DB has tkintermapview-compatible tables and a server row."""
    con = sqlite3.connect(db_path)
    con.execute(
        "CREATE TABLE IF NOT EXISTS server "
        "(url VARCHAR(300) PRIMARY KEY NOT NULL, max_zoom INTEGER NOT NULL)"
    )
    con.execute(
        "CREATE TABLE IF NOT EXISTS tiles "
        "(zoom INTEGER NOT NULL, x INTEGER NOT NULL, y INTEGER NOT NULL, "
        "server VARCHAR(300) NOT NULL, tile_image BLOB NOT NULL, "
        "CONSTRAINT fk_server FOREIGN KEY (server) REFERENCES server (url), "
        "CONSTRAINT pk_tiles PRIMARY KEY (zoom, x, y, server))"
    )
    con.execute(
        "CREATE TABLE IF NOT EXISTS sections "
        "(position_a VARCHAR(100) NOT NULL, position_b VARCHAR(100) NOT NULL, "
        "zoom_a INTEGER NOT NULL, zoom_b INTEGER NOT NULL, server VARCHAR(300) NOT NULL, "
        "CONSTRAINT fk_server FOREIGN KEY (server) REFERENCES server (url), "
        "CONSTRAINT pk_tiles PRIMARY KEY (position_a, position_b, zoom_a, zoom_b, server))"
    )
    # Ensure the server URL is registered (max_zoom=17 matches gps_viewer.py)
    con.execute(
        "INSERT OR IGNORE INTO server (url, max_zoom) VALUES (?, ?)",
        (TILE_SERVER, 17),
    )
    con.commit()
    con.close()


def get_existing_tiles(
    db_path: str, server: str, zoom: int,
    x_min: int, x_max: int, y_min: int, y_max: int,
) -> Set[Tuple[int, int]]:
    try:
        con = sqlite3.connect(db_path, timeout=10)
        rows = con.execute(
            "SELECT x, y FROM tiles WHERE server=? AND zoom=? "
            "AND x BETWEEN ? AND ? AND y BETWEEN ? AND ?",
            (server, zoom, x_min, x_max, y_min, y_max),
        ).fetchall()
        con.close()
        return {(r[0], r[1]) for r in rows}
    except Exception:
        return set()


# ── Tile Downloader Thread ─────────────────────────────────────────────────────

class TileDownloader(threading.Thread):
    """
    Background daemon thread. Downloads missing OSM tiles into the SQLite DB.
    All UI communication goes through a queue.Queue using dict messages.
    """

    def __init__(
        self,
        db_path: str,
        tile_server: str,
        state_names: List[str],
        zoom_min: int,
        zoom_max: int,
        q: queue.Queue,
        stop_event: threading.Event,
        delay_s: float = 0.5,
    ) -> None:
        super().__init__(daemon=True, name="TileDownloader")
        self._db         = db_path
        self._server     = tile_server
        self._states     = state_names
        self._zoom_min   = zoom_min
        self._zoom_max   = zoom_max
        self._q          = q
        self._stop       = stop_event
        self._delay      = delay_s
        self._session    = requests.Session()
        self._session.headers.update({"User-Agent": USER_AGENT, "Accept": "image/png,image/*"})

    def _put(self, **kwargs) -> None:
        self._q.put_nowait(kwargs)

    def run(self) -> None:
        try:
            self._run()
        except Exception as exc:
            self._put(type="error", text=str(exc))

    def _run(self) -> None:
        init_db(self._db)

        # Build the work plan and calculate total tile count
        plan: List[Tuple[str, int, int, int, int, int]] = []
        total = 0
        for state in self._states:
            bbox = STATES[state]
            for zoom in range(self._zoom_min, self._zoom_max + 1):
                x0, y0 = lat_lon_to_tile(bbox[0], bbox[1], zoom)
                x1, y1 = lat_lon_to_tile(bbox[2], bbox[3], zoom)
                x_min, x_max = min(x0, x1), max(x0, x1)
                y_min, y_max = min(y0, y1), max(y0, y1)
                count = (x_max - x_min + 1) * (y_max - y_min + 1)
                total += count
                plan.append((state, zoom, x_min, x_max, y_min, y_max))

        self._put(
            type="log",
            text=f"Plan: {len(self._states)} state(s), zoom {self._zoom_min}–{self._zoom_max}, "
                 f"~{total:,} total tiles",
            level="title",
        )

        overall_done   = 0
        overall_errors = 0
        start_time     = time.time()

        con = sqlite3.connect(self._db, timeout=30)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")

        try:
            for state, zoom, x_min, x_max, y_min, y_max in plan:
                if self._stop.is_set():
                    self._put(type="stopped")
                    return

                existing = get_existing_tiles(self._db, self._server, zoom, x_min, x_max, y_min, y_max)
                all_tiles = [(x, y) for x in range(x_min, x_max + 1) for y in range(y_min, y_max + 1)]
                missing   = [(x, y) for x, y in all_tiles if (x, y) not in existing]
                skipped   = len(all_tiles) - len(missing)

                self._put(type="state_start", state=state, zoom=zoom,
                          total=len(all_tiles), missing=len(missing), skipped=skipped)

                if not missing:
                    self._put(type="log",
                              text=f"  {state} z{zoom}: already complete ({len(all_tiles):,} tiles cached)",
                              level="success")
                    overall_done += len(all_tiles)
                    continue

                self._put(type="log",
                          text=f"  {state} z{zoom}: downloading {len(missing):,} tiles "
                               f"({skipped:,} already cached)",
                          level="info")

                state_done   = 0
                state_errors = 0
                batch: list  = []

                for x, y in missing:
                    if self._stop.is_set():
                        if batch:
                            self._flush(con, batch)
                        self._put(type="stopped")
                        return

                    url       = self._server.replace("{z}", str(zoom)).replace("{x}", str(x)).replace("{y}", str(y))
                    tile_data = self._fetch(url)

                    if tile_data is not None:
                        batch.append((self._server, zoom, x, y, tile_data))
                        state_done   += 1
                        overall_done += 1
                    else:
                        state_errors   += 1
                        overall_errors += 1

                    if len(batch) >= 100:
                        self._flush(con, batch)
                        batch = []

                    time.sleep(self._delay)

                    if (state_done + state_errors) % 25 == 0:
                        elapsed = time.time() - start_time
                        speed   = (overall_done / elapsed * 60) if elapsed > 0 else 0
                        eta     = int((total - overall_done) / (overall_done / elapsed)) \
                                  if overall_done > 0 else None
                        self._put(
                            type="progress",
                            overall_done=overall_done, overall_total=total,
                            state=state, zoom=zoom,
                            state_done=state_done, state_total=len(missing),
                            speed=speed, errors=overall_errors, eta=eta,
                        )

                if batch:
                    self._flush(con, batch)

                level = "success" if state_errors == 0 else "warn"
                self._put(type="log",
                          text=f"  {state} z{zoom}: done — {state_done:,} downloaded, {state_errors} errors",
                          level=level)

        finally:
            con.close()

        elapsed = time.time() - start_time
        self._put(type="done", overall_done=overall_done, overall_total=total,
                  errors=overall_errors, elapsed=elapsed)

    def _fetch(self, url: str, retries: int = 3) -> Optional[bytes]:
        for attempt in range(retries):
            try:
                resp = self._session.get(url, timeout=15)
                if resp.status_code == 200:
                    return resp.content
                if resp.status_code == 404:
                    return None      # tile doesn't exist (ocean / out of bounds)
                if resp.status_code == 429:
                    wait = (attempt + 1) * 10
                    self._put(type="log", text=f"  Rate limited (429) — waiting {wait}s", level="warn")
                    time.sleep(wait)
                else:
                    time.sleep(1)
            except requests.RequestException as exc:
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    self._put(type="log", text=f"  Fetch error: {exc}", level="error")
        return None

    def _flush(self, con: sqlite3.Connection, batch: list) -> None:
        try:
            con.executemany(
                "INSERT OR IGNORE INTO tiles (zoom, x, y, server, tile_image) VALUES (?,?,?,?,?)",
                [(z, x, y, srv, img) for (srv, z, x, y, img) in batch],
            )
            con.commit()
        except sqlite3.Error as exc:
            self._put(type="log", text=f"  DB write error: {exc}", level="error")


# ── Main Application ───────────────────────────────────────────────────────────

class TileDownloadApp:

    def __init__(self, root: tk.Tk) -> None:
        self._root = root
        self._root.title("GPS Viewer — Tile Download Manager")
        self._root.configure(bg=COLOR_BG)
        self._root.geometry(f"{WIN_WIDTH}x{WIN_HEIGHT}")
        self._root.resizable(True, True)
        self._root.minsize(900, 620)

        self._queue      : queue.Queue           = queue.Queue()
        self._stop_event : threading.Event       = threading.Event()
        self._downloader : Optional[TileDownloader] = None

        # Per-state vars
        self._state_vars    : Dict[str, tk.BooleanVar] = {n: tk.BooleanVar(value=False) for n in STATES}
        self._coverage_vars : Dict[str, tk.StringVar]  = {n: tk.StringVar(value="○")    for n in STATES}
        self._coverage_lbls : Dict[str, tk.Label]      = {}

        # Settings
        self._zoom_min_var = tk.IntVar(value=11)
        self._zoom_max_var = tk.IntVar(value=14)
        self._delay_var    = tk.DoubleVar(value=0.5)

        # DB status
        self._db_size_var  = tk.StringVar(value="—")
        self._db_tiles_var = tk.StringVar(value="—")

        # Progress
        self._progress_var       = tk.DoubleVar(value=0.0)
        self._state_progress_var = tk.DoubleVar(value=0.0)
        self._progress_text_var  = tk.StringVar(value="Idle")
        self._current_state_var  = tk.StringVar(value="—")
        self._speed_var          = tk.StringVar(value="—")
        self._eta_var            = tk.StringVar(value="—")
        self._errors_var         = tk.StringVar(value="0")
        self._tiles_done_var     = tk.StringVar(value="—")
        self._est_tiles_var      = tk.StringVar(value="Select states to estimate")
        self._selected_count_var = tk.StringVar(value="0 states selected")

        # Map panel
        self._map_widget: Optional[tkintermapview.TkinterMapView] = None
        self._state_polygons: Dict[str, object] = {}
        self._show_boundaries_var = tk.BooleanVar(value=True)
        self._map_zoom_var = tk.StringVar(value="z --")

        self._apply_ttk_style()
        self._build_ui()
        self._refresh_db_status()

        # Trace after UI is built so early trace fires don't crash
        for var in self._state_vars.values():
            var.trace_add("write", lambda *_: self._on_selection_change())
        for var in (self._zoom_min_var, self._zoom_max_var):
            var.trace_add("write", lambda *_: self._on_selection_change())

        self._root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._root.after(200, self._poll_queue)

    # ── TTK styling ────────────────────────────────────────────────────────────

    def _apply_ttk_style(self) -> None:
        style = ttk.Style()
        style.theme_use("default")
        style.configure("GPS.Horizontal.TProgressbar",
                        background=COLOR_VALUE,
                        troughcolor=COLOR_ACCENT,
                        bordercolor=COLOR_PANEL,
                        lightcolor=COLOR_VALUE,
                        darkcolor=COLOR_VALUE,
                        thickness=14)
        style.configure("TScrollbar",
                        background=COLOR_ACCENT,
                        troughcolor=COLOR_PANEL,
                        arrowcolor=COLOR_LABEL)

    # ── UI construction ────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        # Title bar
        title_bar = tk.Frame(self._root, bg=COLOR_ACCENT, height=44)
        title_bar.pack(side=tk.TOP, fill=tk.X)
        title_bar.pack_propagate(False)
        tk.Label(title_bar, text="GPS VIEWER — TILE DOWNLOAD MANAGER",
                 font=FONT_TITLE, bg=COLOR_ACCENT, fg=COLOR_TITLE).pack(side=tk.LEFT, padx=16, pady=10)

        # Main content area
        content = tk.Frame(self._root, bg=COLOR_BG)
        content.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)

        self._build_state_panel(content)
        self._build_map_panel(content)

        right = tk.Frame(content, bg=COLOR_BG)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(6, 0))

        # Pack order: bottom-anchored first so log gets remaining space
        self._build_control_bar(right)
        self._build_db_settings_panel(right)
        self._build_progress_panel(right)
        self._build_log_panel(right)

    def _build_state_panel(self, parent: tk.Widget) -> None:
        outer = tk.Frame(parent, bg=COLOR_PANEL, width=290)
        outer.pack(side=tk.LEFT, fill=tk.Y)
        outer.pack_propagate(False)

        # Header
        hdr = tk.Frame(outer, bg=COLOR_ACCENT, height=32)
        hdr.pack(fill=tk.X)
        hdr.pack_propagate(False)
        tk.Label(hdr, text="STATE SELECTOR", font=FONT_HEADER,
                 bg=COLOR_ACCENT, fg=COLOR_TITLE).pack(side=tk.LEFT, padx=10, pady=6)

        # Quick-select buttons
        btn_row = tk.Frame(outer, bg=COLOR_PANEL)
        btn_row.pack(fill=tk.X, padx=6, pady=(6, 2))
        for text, cmd in [("All", self._select_all), ("None", self._select_none),
                          ("East of CO", self._select_east)]:
            tk.Button(btn_row, text=text, font=FONT_SMALL, bg=COLOR_ACCENT, fg=COLOR_VALUE,
                      relief=tk.FLAT, activebackground=COLOR_BG, activeforeground=COLOR_VALUE,
                      command=cmd).pack(side=tk.LEFT, padx=2)

        # Coverage legend
        leg = tk.Frame(outer, bg=COLOR_PANEL)
        leg.pack(fill=tk.X, padx=6, pady=(2, 4))
        for dot, color, label in [("●", COLOR_GOOD, "Full"), ("◐", COLOR_WARN, "Partial"), ("○", COLOR_LABEL, "None")]:
            tk.Label(leg, text=dot, font=FONT_SMALL, bg=COLOR_PANEL, fg=color).pack(side=tk.LEFT)
            tk.Label(leg, text=f" {label}  ", font=FONT_SMALL, bg=COLOR_PANEL, fg=COLOR_LABEL).pack(side=tk.LEFT)

        # Scrollable checkboxes
        canvas = tk.Canvas(outer, bg=COLOR_PANEL, highlightthickness=0)
        sb = ttk.Scrollbar(outer, orient=tk.VERTICAL, command=canvas.yview)
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        inner = tk.Frame(canvas, bg=COLOR_PANEL)
        win_id = canvas.create_window((0, 0), window=inner, anchor="nw")

        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfig(win_id, width=e.width))
        canvas.bind("<MouseWheel>", lambda e: canvas.yview_scroll(-1 * int(e.delta / 120), "units"))

        for region, states in REGIONS.items():
            # Region header row (doubles as select-all for region)
            rframe = tk.Frame(inner, bg=COLOR_ACCENT)
            rframe.pack(fill=tk.X, padx=2, pady=(6, 1))
            tk.Label(rframe, text=region.upper(), font=("Helvetica", 9, "bold"),
                     bg=COLOR_ACCENT, fg=COLOR_LABEL).pack(side=tk.LEFT, padx=8, pady=2)
            tk.Button(rframe, text="✓", font=FONT_SMALL, bg=COLOR_ACCENT, fg=COLOR_VALUE,
                      relief=tk.FLAT, activebackground=COLOR_BG, padx=2,
                      command=lambda r=region: self._select_region(r)).pack(side=tk.RIGHT, padx=4)

            for state in sorted(states):
                row = tk.Frame(inner, bg=COLOR_PANEL)
                row.pack(fill=tk.X, padx=4, pady=1)
                row.bind("<Double-Button-1>", lambda e, s=state: self._navigate_to_state(s))

                dot = tk.Label(row, textvariable=self._coverage_vars[state],
                               font=FONT_SMALL, bg=COLOR_PANEL, fg=COLOR_LABEL, width=2)
                dot.pack(side=tk.LEFT)
                self._coverage_lbls[state] = dot

                tk.Checkbutton(row, text=state, font=FONT_SMALL,
                               variable=self._state_vars[state],
                               bg=COLOR_PANEL, fg=COLOR_TITLE,
                               selectcolor=COLOR_ACCENT,
                               activebackground=COLOR_PANEL, activeforeground=COLOR_VALUE,
                               relief=tk.FLAT, anchor="w").pack(side=tk.LEFT, fill=tk.X, expand=True)

        # Coverage check button
        tk.Button(outer, text="Check Coverage", font=FONT_SMALL,
                  bg=COLOR_ACCENT, fg=COLOR_VALUE, relief=tk.FLAT,
                  activebackground=COLOR_BG, activeforeground=COLOR_VALUE,
                  command=self._check_coverage_async).pack(fill=tk.X, padx=6, pady=6)

    def _build_db_settings_panel(self, parent: tk.Widget) -> None:
        row = tk.Frame(parent, bg=COLOR_BG)
        row.pack(side=tk.TOP, fill=tk.X, pady=(0, 4))

        # DB status
        db_fr = tk.Frame(row, bg=COLOR_PANEL)
        db_fr.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 4))
        tk.Label(db_fr, text="DATABASE", font=FONT_HEADER,
                 bg=COLOR_ACCENT, fg=COLOR_TITLE).pack(fill=tk.X, padx=0)
        for label, var in [("File:", tk.StringVar(value=os.path.basename(DB_PATH))),
                            ("Size:", self._db_size_var),
                            ("Tiles:", self._db_tiles_var)]:
            r = tk.Frame(db_fr, bg=COLOR_PANEL)
            r.pack(fill=tk.X, padx=8, pady=1)
            tk.Label(r, text=label, font=FONT_SMALL, bg=COLOR_PANEL,
                     fg=COLOR_LABEL, width=6, anchor="w").pack(side=tk.LEFT)
            tk.Label(r, textvariable=var, font=FONT_VALUE, bg=COLOR_PANEL,
                     fg=COLOR_VALUE, anchor="w").pack(side=tk.LEFT)
        tk.Button(db_fr, text="Refresh DB", font=FONT_SMALL, bg=COLOR_ACCENT,
                  fg=COLOR_VALUE, relief=tk.FLAT, command=self._refresh_db_status).pack(
            anchor="w", padx=8, pady=6)

        # Download settings
        set_fr = tk.Frame(row, bg=COLOR_PANEL)
        set_fr.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tk.Label(set_fr, text="DOWNLOAD SETTINGS", font=FONT_HEADER,
                 bg=COLOR_ACCENT, fg=COLOR_TITLE).pack(fill=tk.X)

        grid = tk.Frame(set_fr, bg=COLOR_PANEL)
        grid.pack(padx=8, pady=4, anchor="w")
        for i, (lbl, var, lo, hi, inc, fmt) in enumerate([
            ("Zoom min:",  self._zoom_min_var,  0, 17, 1,   "%.0f"),
            ("Zoom max:",  self._zoom_max_var,  0, 17, 1,   "%.0f"),
            ("Delay (s):", self._delay_var,    0.1, 5.0, 0.1, "%.1f"),
        ]):
            tk.Label(grid, text=lbl, font=FONT_SMALL, bg=COLOR_PANEL,
                     fg=COLOR_LABEL, anchor="w", width=11).grid(row=i, column=0, sticky="w", pady=2)
            tk.Spinbox(grid, from_=lo, to=hi, increment=inc, textvariable=var,
                       format=fmt, width=6, font=FONT_SMALL,
                       bg=COLOR_PANEL, fg=COLOR_VALUE, buttonbackground=COLOR_ACCENT,
                       insertbackground=COLOR_VALUE, relief=tk.FLAT).grid(row=i, column=1, padx=6, pady=2)

        tk.Label(set_fr, textvariable=self._est_tiles_var, font=FONT_SMALL,
                 bg=COLOR_PANEL, fg=COLOR_WARN, wraplength=260, justify=tk.LEFT).pack(
            padx=8, pady=(0, 6), anchor="w")

    def _build_progress_panel(self, parent: tk.Widget) -> None:
        frame = tk.Frame(parent, bg=COLOR_PANEL)
        frame.pack(side=tk.TOP, fill=tk.X, pady=(0, 4))

        tk.Label(frame, text="PROGRESS", font=FONT_HEADER,
                 bg=COLOR_ACCENT, fg=COLOR_TITLE).pack(fill=tk.X)

        for bar_var, bar_ref_name, lbl_text, txt_var in [
            (self._progress_var,       "_overall_bar", "Overall: ", self._tiles_done_var),
            (self._state_progress_var, "_state_bar",   "Current: ", self._current_state_var),
        ]:
            r = tk.Frame(frame, bg=COLOR_PANEL)
            r.pack(fill=tk.X, padx=8, pady=3)
            tk.Label(r, text=lbl_text, font=FONT_SMALL, bg=COLOR_PANEL,
                     fg=COLOR_LABEL, width=9, anchor="w").pack(side=tk.LEFT)
            bar = ttk.Progressbar(r, variable=bar_var, maximum=100, mode="determinate",
                                  style="GPS.Horizontal.TProgressbar")
            bar.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 8))
            setattr(self, bar_ref_name, bar)
            tk.Label(r, textvariable=txt_var, font=FONT_SMALL, bg=COLOR_PANEL,
                     fg=COLOR_VALUE, width=20, anchor="w").pack(side=tk.LEFT)

        stats = tk.Frame(frame, bg=COLOR_PANEL)
        stats.pack(fill=tk.X, padx=8, pady=(2, 6))
        for lbl, var, color in [
            ("Status:",  self._progress_text_var, COLOR_VALUE),
            ("Speed:",   self._speed_var,          COLOR_GOOD),
            ("ETA:",     self._eta_var,             COLOR_WARN),
            ("Errors:",  self._errors_var,          COLOR_BAD),
        ]:
            tk.Label(stats, text=lbl, font=FONT_SMALL, bg=COLOR_PANEL,
                     fg=COLOR_LABEL).pack(side=tk.LEFT, padx=(8, 2))
            tk.Label(stats, textvariable=var, font=FONT_VALUE, bg=COLOR_PANEL,
                     fg=color).pack(side=tk.LEFT, padx=(0, 10))

    def _build_log_panel(self, parent: tk.Widget) -> None:
        frame = tk.Frame(parent, bg=COLOR_PANEL)
        frame.pack(fill=tk.BOTH, expand=True, pady=(0, 4))

        tk.Label(frame, text="LOG", font=FONT_HEADER,
                 bg=COLOR_ACCENT, fg=COLOR_TITLE).pack(fill=tk.X)

        self._log_text = tk.Text(
            frame, bg=COLOR_BG, fg=COLOR_LABEL, font=FONT_MONO,
            insertbackground=COLOR_VALUE, relief=tk.FLAT,
            state=tk.DISABLED, wrap=tk.WORD,
        )
        log_sb = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self._log_text.yview)
        self._log_text.configure(yscrollcommand=log_sb.set)
        log_sb.pack(side=tk.RIGHT, fill=tk.Y)
        self._log_text.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        self._log_text.tag_configure("info",    foreground=COLOR_LABEL)
        self._log_text.tag_configure("title",   foreground=COLOR_TITLE)
        self._log_text.tag_configure("success", foreground=COLOR_GOOD)
        self._log_text.tag_configure("warn",    foreground=COLOR_WARN)
        self._log_text.tag_configure("error",   foreground=COLOR_BAD)

    def _build_control_bar(self, parent: tk.Widget) -> None:
        bar = tk.Frame(parent, bg=COLOR_ACCENT, height=46)
        bar.pack(side=tk.BOTTOM, fill=tk.X)
        bar.pack_propagate(False)

        self._start_btn = tk.Button(
            bar, text="▶  Start Download", font=FONT_VALUE,
            bg=COLOR_GOOD, fg=COLOR_BG, relief=tk.FLAT,
            activebackground="#00aa66", activeforeground=COLOR_BG,
            command=self._start_download, width=18,
        )
        self._start_btn.pack(side=tk.LEFT, padx=10, pady=7)

        self._stop_btn = tk.Button(
            bar, text="■  Stop", font=FONT_VALUE,
            bg=COLOR_BAD, fg=COLOR_TITLE, relief=tk.FLAT,
            activebackground="#cc2222", activeforeground=COLOR_TITLE,
            command=self._stop_download, width=10, state=tk.DISABLED,
        )
        self._stop_btn.pack(side=tk.LEFT, padx=4, pady=7)

        tk.Button(bar, text="Clear Log", font=FONT_SMALL, bg=COLOR_ACCENT, fg=COLOR_LABEL,
                  relief=tk.FLAT, command=self._clear_log).pack(side=tk.LEFT, padx=16, pady=7)

        tk.Label(bar, textvariable=self._selected_count_var, font=FONT_SMALL,
                 bg=COLOR_ACCENT, fg=COLOR_LABEL).pack(side=tk.RIGHT, padx=16)

    # ── Selection helpers ──────────────────────────────────────────────────────

    def _select_all(self) -> None:
        for v in self._state_vars.values():
            v.set(True)

    def _select_none(self) -> None:
        for v in self._state_vars.values():
            v.set(False)

    def _select_east(self) -> None:
        for name, v in self._state_vars.items():
            v.set(name in EAST_OF_COLORADO)

    def _select_region(self, region: str) -> None:
        states = REGIONS.get(region, [])
        all_on = all(self._state_vars[s].get() for s in states)
        for s in states:
            self._state_vars[s].set(not all_on)

    # ── Reactive updates ───────────────────────────────────────────────────────

    def _on_selection_change(self) -> None:
        count = sum(1 for v in self._state_vars.values() if v.get())
        self._selected_count_var.set(f"{count} state{'s' if count != 1 else ''} selected")
        self._update_estimate()

    def _update_estimate(self) -> None:
        selected = [n for n, v in self._state_vars.items() if v.get()]
        if not selected:
            self._est_tiles_var.set("Select states to estimate")
            return
        try:
            z_min = int(self._zoom_min_var.get())
            z_max = int(self._zoom_max_var.get())
        except (ValueError, tk.TclError):
            return
        if z_min > z_max:
            self._est_tiles_var.set("⚠  zoom min > zoom max")
            return
        total = sum(count_tiles_bbox(*STATES[n], z) for n in selected for z in range(z_min, z_max + 1))
        size_mb = total * 6 / 1000  # rough 6 KB/tile average
        self._est_tiles_var.set(
            f"Estimate: ~{total:,} tiles  (~{size_mb / 1000:.1f} GB)" if size_mb >= 1000
            else f"Estimate: ~{total:,} tiles  (~{size_mb:.0f} MB)"
        )

    # ── DB status ──────────────────────────────────────────────────────────────

    def _refresh_db_status(self) -> None:
        stats = get_db_stats(DB_PATH)
        self._db_size_var.set(f"{stats['size_mb']:.0f} MB")
        self._db_tiles_var.set(f"{stats['tile_count']:,}")

    # ── Coverage check ─────────────────────────────────────────────────────────

    def _check_coverage_async(self) -> None:
        for var in self._coverage_vars.values():
            var.set("…")
        for lbl in self._coverage_lbls.values():
            lbl.configure(fg=COLOR_LABEL)
        self._log("Checking coverage against database…", "info")
        threading.Thread(target=self._check_coverage, daemon=True).start()

    def _check_coverage(self) -> None:
        try:
            zoom = int(self._zoom_max_var.get())
        except (ValueError, tk.TclError):
            zoom = 14

        for state, bbox in STATES.items():
            x0, y0 = lat_lon_to_tile(bbox[0], bbox[1], zoom)
            x1, y1 = lat_lon_to_tile(bbox[2], bbox[3], zoom)
            x_min, x_max = min(x0, x1), max(x0, x1)
            y_min, y_max = min(y0, y1), max(y0, y1)
            expected = (x_max - x_min + 1) * (y_max - y_min + 1)
            try:
                con   = sqlite3.connect(DB_PATH, timeout=5)
                count = con.execute(
                    "SELECT COUNT(*) FROM tiles WHERE server=? AND zoom=? "
                    "AND x BETWEEN ? AND ? AND y BETWEEN ? AND ?",
                    (TILE_SERVER, zoom, x_min, x_max, y_min, y_max),
                ).fetchone()[0]
                con.close()
            except Exception:
                count = 0

            if count >= expected:
                status = "full"
            elif count > 0:
                status = "partial"
            else:
                status = "none"

            self._queue.put_nowait({"type": "coverage_update", "state": state, "status": status})

        self._queue.put_nowait({"type": "log", "text": f"Coverage check done (checked z{zoom}).", "level": "success"})

    # ── Map panel ──────────────────────────────────────────────────────────────

    def _build_map_panel(self, parent: tk.Widget) -> None:
        frame = tk.Frame(parent, bg=COLOR_PANEL, width=560)
        frame.pack(side=tk.LEFT, fill=tk.Y, padx=(4, 4))
        frame.pack_propagate(False)

        # Header
        hdr = tk.Frame(frame, bg=COLOR_ACCENT, height=32)
        hdr.pack(fill=tk.X)
        hdr.pack_propagate(False)
        tk.Label(hdr, text="MAP PREVIEW", font=FONT_HEADER,
                 bg=COLOR_ACCENT, fg=COLOR_TITLE).pack(side=tk.LEFT, padx=10, pady=6)
        tk.Label(hdr, textvariable=self._map_zoom_var, font=FONT_SMALL,
                 bg=COLOR_ACCENT, fg=COLOR_VALUE).pack(side=tk.RIGHT, padx=10)

        # Toolbar
        tb = tk.Frame(frame, bg=COLOR_PANEL, height=34)
        tb.pack(fill=tk.X)
        tb.pack_propagate(False)
        tk.Button(tb, text="  +  ", font=FONT_VALUE, bg=COLOR_PANEL, fg=COLOR_VALUE,
                  relief=tk.FLAT, activebackground=COLOR_ACCENT,
                  command=lambda: self._map_zoom(1)).pack(side=tk.LEFT, padx=4, pady=4)
        tk.Button(tb, text="  \u2212  ", font=FONT_VALUE, bg=COLOR_PANEL, fg=COLOR_VALUE,
                  relief=tk.FLAT, activebackground=COLOR_ACCENT,
                  command=lambda: self._map_zoom(-1)).pack(side=tk.LEFT, padx=2, pady=4)
        tk.Button(tb, text="US Overview", font=FONT_SMALL, bg=COLOR_ACCENT, fg=COLOR_VALUE,
                  relief=tk.FLAT, activebackground=COLOR_BG,
                  command=self._map_navigate_us).pack(side=tk.LEFT, padx=6, pady=4)
        tk.Checkbutton(tb, text="Boundaries", font=FONT_SMALL,
                       variable=self._show_boundaries_var,
                       bg=COLOR_PANEL, fg=COLOR_TITLE, selectcolor=COLOR_ACCENT,
                       activebackground=COLOR_PANEL, relief=tk.FLAT,
                       command=self._toggle_boundaries).pack(side=tk.LEFT, padx=6, pady=4)
        tk.Button(tb, text="Go to Selected", font=FONT_SMALL, bg=COLOR_ACCENT, fg=COLOR_VALUE,
                  relief=tk.FLAT, activebackground=COLOR_BG,
                  command=self._navigate_to_selected).pack(side=tk.RIGHT, padx=6, pady=4)

        # Map widget — loads tiles from offline_tiles.db only (no network)
        self._map_widget = tkintermapview.TkinterMapView(
            frame,
            width=560,
            height=640,
            corner_radius=0,
            database_path=DB_PATH,
            use_database_only=True,
            max_zoom=17,
        )
        self._map_widget.pack(fill=tk.BOTH, expand=True)

        # Delay initial position so the widget is fully rendered first
        self._root.after(400, self._map_navigate_us)
        self._root.after(700, self._draw_state_boundaries)

    def _map_zoom(self, delta: int) -> None:
        if self._map_widget:
            new_zoom = max(0, min(17, self._map_widget.zoom + delta))
            self._map_widget.set_zoom(new_zoom)
            self._map_zoom_var.set(f"z {new_zoom}")

    def _map_navigate_us(self) -> None:
        """Centre on the contiguous US at country-level zoom."""
        if self._map_widget:
            self._map_widget.set_position(39.5, -98.35)
            self._map_widget.set_zoom(4)
            self._map_zoom_var.set("z 4")

    def _navigate_to_selected(self) -> None:
        selected = [n for n, v in self._state_vars.items() if v.get()]
        if selected:
            self._navigate_to_state(selected[0])

    def _navigate_to_state(self, state_name: str) -> None:
        """Centre and zoom the map to show the given state."""
        if state_name not in STATES or not self._map_widget:
            return
        bbox = STATES[state_name]
        center_lat = (bbox[0] + bbox[2]) / 2
        center_lon = (bbox[1] + bbox[3]) / 2
        lat_span   = abs(bbox[0] - bbox[2])
        zoom = 5 if lat_span > 12 else 6 if lat_span > 6 else 7 if lat_span > 3 else 8
        self._map_widget.set_position(center_lat, center_lon)
        self._map_widget.set_zoom(zoom)
        self._map_zoom_var.set(f"z {zoom}")

    def _draw_state_boundaries(self) -> None:
        """Redraw all state bounding-box overlays from scratch."""
        if not self._map_widget:
            return
        for poly in self._state_polygons.values():
            try:
                poly.delete()
            except Exception:
                pass
        self._state_polygons.clear()
        if not self._show_boundaries_var.get():
            return
        for state, bbox in STATES.items():
            self._create_state_polygon(state, bbox)

    def _create_state_polygon(self, state: str, bbox: tuple) -> None:
        """Draw a single state bounding box coloured by its coverage status."""
        points = [
            (bbox[0], bbox[1]),   # NW
            (bbox[0], bbox[3]),   # NE
            (bbox[2], bbox[3]),   # SE
            (bbox[2], bbox[1]),   # SW
        ]
        dot = self._coverage_vars[state].get()
        if dot == "\u25cf":          # full  ●
            outline = COLOR_GOOD
            width   = 2
        elif dot == "\u25d0":        # partial  ◐
            outline = COLOR_WARN
            width   = 2
        else:                        # none  ○
            outline = "#445566"
            width   = 1
        try:
            poly = self._map_widget.set_polygon(
                points,
                fill_color="",
                outline_color=outline,
                border_width=width,
                name=state,
            )
            self._state_polygons[state] = poly
        except Exception:
            pass

    def _update_state_polygon(self, state: str) -> None:
        """Delete and redraw the polygon for one state after a coverage update."""
        if not self._map_widget or not self._show_boundaries_var.get():
            return
        if state in self._state_polygons:
            try:
                self._state_polygons[state].delete()
            except Exception:
                pass
            del self._state_polygons[state]
        if state in STATES:
            self._create_state_polygon(state, STATES[state])

    def _toggle_boundaries(self) -> None:
        self._draw_state_boundaries()

    # ── Download control ───────────────────────────────────────────────────────

    def _start_download(self) -> None:
        selected = [n for n, v in self._state_vars.items() if v.get()]
        if not selected:
            self._log("⚠  No states selected.", "warn")
            return
        try:
            z_min = int(self._zoom_min_var.get())
            z_max = int(self._zoom_max_var.get())
        except (ValueError, tk.TclError):
            self._log("⚠  Invalid zoom values.", "warn")
            return
        if z_min > z_max:
            self._log("⚠  Zoom min must be ≤ zoom max.", "warn")
            return

        delay = self._delay_var.get()
        self._stop_event.clear()
        self._downloader = TileDownloader(
            db_path=DB_PATH, tile_server=TILE_SERVER,
            state_names=selected, zoom_min=z_min, zoom_max=z_max,
            q=self._queue, stop_event=self._stop_event, delay_s=delay,
        )
        self._downloader.start()
        self._start_btn.configure(state=tk.DISABLED)
        self._stop_btn.configure(state=tk.NORMAL)
        self._progress_var.set(0)
        self._state_progress_var.set(0)
        self._progress_text_var.set("Downloading…")
        self._errors_var.set("0")
        self._log(f"▶  Starting: {len(selected)} state(s), zoom {z_min}–{z_max}, {delay:.1f}s delay/tile", "title")

    def _stop_download(self) -> None:
        self._stop_event.set()
        self._progress_text_var.set("Stopping…")
        self._stop_btn.configure(state=tk.DISABLED)

    def _clear_log(self) -> None:
        self._log_text.configure(state=tk.NORMAL)
        self._log_text.delete("1.0", tk.END)
        self._log_text.configure(state=tk.DISABLED)

    def _log(self, text: str, level: str = "info") -> None:
        self._log_text.configure(state=tk.NORMAL)
        self._log_text.insert(tk.END, text + "\n", level)
        self._log_text.see(tk.END)
        self._log_text.configure(state=tk.DISABLED)

    # ── Queue polling (main thread) ────────────────────────────────────────────

    def _poll_queue(self) -> None:
        try:
            while True:
                msg = self._queue.get_nowait()
                t   = msg.get("type", "")

                if t == "log":
                    self._log(msg["text"], msg.get("level", "info"))

                elif t == "coverage_update":
                    state  = msg["state"]
                    status = msg["status"]
                    if status == "full":
                        self._coverage_vars[state].set("●")
                        self._coverage_lbls[state].configure(fg=COLOR_GOOD)
                    elif status == "partial":
                        self._coverage_vars[state].set("◐")
                        self._coverage_lbls[state].configure(fg=COLOR_WARN)
                    else:
                        self._coverage_vars[state].set("○")
                        self._coverage_lbls[state].configure(fg=COLOR_LABEL)
                    self._update_state_polygon(state)

                elif t == "state_start":
                    self._current_state_var.set(f"{msg['state']}  z{msg['zoom']}")
                    self._state_progress_var.set(0)

                elif t == "progress":
                    done  = msg["overall_done"]
                    total = msg["overall_total"]
                    self._progress_var.set((done / total * 100) if total > 0 else 0)
                    self._tiles_done_var.set(f"{done:,} / {total:,}")

                    s_done  = msg["state_done"]
                    s_total = msg["state_total"]
                    self._state_progress_var.set((s_done / s_total * 100) if s_total > 0 else 0)
                    self._current_state_var.set(f"{msg['state']}  z{msg['zoom']}")

                    speed = msg.get("speed", 0)
                    self._speed_var.set(f"{speed:.0f} /min" if speed else "—")

                    eta = msg.get("eta")
                    if eta is not None:
                        h, rem = divmod(eta, 3600)
                        m, s   = divmod(rem, 60)
                        self._eta_var.set(f"{h}h {m:02d}m" if h else f"{m}m {s:02d}s")
                    else:
                        self._eta_var.set("—")

                    self._errors_var.set(str(msg.get("errors", 0)))

                elif t == "done":
                    done    = msg["overall_done"]
                    errors  = msg["errors"]
                    elapsed = msg.get("elapsed", 0)
                    h, rem  = divmod(int(elapsed), 3600)
                    m, s    = divmod(rem, 60)
                    tstr    = f"{h}h {m:02d}m {s:02d}s" if h else f"{m}m {s:02d}s"
                    self._log(f"✓  Complete: {done:,} tiles in {tstr}  ({errors} errors)", "success")
                    self._progress_var.set(100)
                    self._progress_text_var.set("Complete")
                    self._tiles_done_var.set(f"{done:,} tiles")
                    self._current_state_var.set("Done")
                    self._start_btn.configure(state=tk.NORMAL)
                    self._stop_btn.configure(state=tk.DISABLED)
                    self._refresh_db_status()

                elif t == "stopped":
                    self._log("⬛  Download stopped by user.", "warn")
                    self._progress_text_var.set("Stopped")
                    self._start_btn.configure(state=tk.NORMAL)
                    self._stop_btn.configure(state=tk.DISABLED)
                    self._refresh_db_status()

                elif t == "error":
                    self._log(f"✗  Fatal error: {msg['text']}", "error")
                    self._progress_text_var.set("Error")
                    self._start_btn.configure(state=tk.NORMAL)
                    self._stop_btn.configure(state=tk.DISABLED)

        except queue.Empty:
            pass

        # Keep zoom level display in sync with scroll-wheel zooming
        if self._map_widget:
            self._map_zoom_var.set(f"z {self._map_widget.zoom}")

        self._root.after(200, self._poll_queue)

    def _on_close(self) -> None:
        self._stop_event.set()
        self._root.after(300, self._root.destroy)


# ── Entry point ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    root = tk.Tk()
    root.configure(bg=COLOR_BG)
    app = TileDownloadApp(root)
    root.mainloop()
