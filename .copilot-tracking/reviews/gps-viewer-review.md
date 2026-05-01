<!-- markdownlint-disable-file -->
# Implementation Review: GPS Viewer — Native Python Raspberry Pi Application

**Review Date**: 2026-04-30
**Related Plan**: 2026-04-30-gps-viewer-plan.instructions.md
**Related Changes**: gps-viewer-changes.md
**Related Research**: gps-viewer-research.md

---

## Review Summary

Reviewed `GPS-Viewer/gps_viewer.py` and `GPS-Viewer/requirements.txt` against the
implementation plan, research, details, and the supplied review checklist. The
implementation is structurally sound — all pynmea2 field names are correct, the
threading model is safe, the queue pattern works correctly, and all required GPS fields
are displayed. One Major gap exists: coordinate display uses raw decimal degrees
(`19.484083`) instead of the DDM format (`19° 29.0450' S`) required by the review
checklist. All other checklist items pass.

---

## Implementation Checklist

### From Research Document

* [x] Auto-detect VK-162 by USB VID `0x1546` / PID `0x01A7`
  * Source: research (Lines 65–75)
  * Status: Verified
  * Evidence: `gps_viewer.py` — `find_gps_port()` matches `port_info.vid == VK162_VID and port_info.pid == VK162_PID`

* [x] Fall back to `/dev/ttyACM0` at 9600 baud when auto-detect fails
  * Source: research (Lines 60–75)
  * Status: Verified
  * Evidence: `DEFAULT_PORT = os.environ.get("GPS_PORT", "/dev/ttyACM0")`; keyword fallback also added

* [x] Parse GGA, RMC, GSA, GSV, VTG in a background daemon thread
  * Source: research (Lines 44–48)
  * Status: Verified
  * Evidence: `GPSReader.run()` handles all five sentence types via `isinstance` dispatch

* [x] Thread-safe queue communication — never touch widgets from GPSReader
  * Source: research (Lines 320–350)
  * Status: Verified
  * Evidence: `GPSReader` only calls `self._q.put(...)` and `self._q.put_nowait(...)`; no widget access

* [x] UI polls queue with `after(100, ...)` every 100 ms
  * Source: research (Lines 338–360)
  * Status: Verified
  * Evidence: `self._root.after(POLL_INTERVAL_MS, self._poll_queue)` — `POLL_INTERVAL_MS = 100`

* [x] Display all meaningful GPS fields (lat, lon, alt, speed, course, time, date, fix, sats, DOP, mag var)
  * Source: research (Lines 48–52)
  * Status: Verified
  * Evidence: All 15 fields present as `tk.StringVar` entries bound to labels

* [ ] DMS/DDM coordinate formatting (`DD° MM.MMMM' N/S`)
  * Source: Review checklist item 9
  * Status: **Missing**
  * Evidence: `_update_display` uses `fmt_float(d.latitude, 6)` → decimal degrees only.
    Neither the plan details nor the research layout specified DDM, but the review
    checklist requires it.

* [x] Live compass rose on `tk.Canvas` using RMC true course bearing
  * Source: research (Lines 378–420)
  * Status: Verified
  * Evidence: `CompassWidget._draw()` — ring, ticks, cardinal labels, heading needle, bearing text

* [x] Application runs fullscreen on 800×480 and exits cleanly
  * Source: research (Lines 440–460)
  * Status: Verified
  * Evidence: `root.attributes("-fullscreen", True)` on Pi detection; F11 toggle; `_on_close()` sets stop event

### From Implementation Plan

* [x] Phase 1: `requirements.txt` created
  * Source: Plan Phase 1, Step 1.1
  * Status: Verified
  * Evidence: `GPS-Viewer/requirements.txt` — `pyserial>=3.5`, `pynmea2>=1.18.0`

* [x] Phase 2: `GPSData` dataclass
  * Source: Plan Phase 2, Step 2.1
  * Status: Verified
  * Evidence: `@dataclasses.dataclass class GPSData` — 17 fields with typed defaults

* [x] Phase 3: `find_gps_port()` + `GPSReader` thread
  * Source: Plan Phase 3, Steps 3.1–3.2
  * Status: Verified
  * Evidence: Both implemented; daemon=True; stop_event checked each loop iteration

* [x] Phase 4: `CompassWidget(tk.Canvas)`
  * Source: Plan Phase 4, Step 4.1
  * Status: Verified
  * Evidence: Inherits `tk.Canvas`; `set_bearing(None)` draws "---"; full redraw on each call

* [x] Phase 5: `GPSApp.__init__`, `_build_ui`, `_poll_queue`, `_update_display`, `_on_close`
  * Source: Plan Phase 5, Steps 5.1–5.3
  * Status: Verified
  * Evidence: All methods present and functional

* [x] Phase 6: Entry point with fullscreen support
  * Source: Plan Phase 6, Step 6.1
  * Status: Verified
  * Evidence: `if __name__ == "__main__"` block with Pi detection and `--fullscreen` flag

* [x] Phase 7: Validation (py_compile, pip install, import check)
  * Source: Plan Phase 7, Steps 7.1–7.2
  * Status: Verified
  * Evidence: Changes log records all three validation commands passed

---

## Validation Results

### Critical Correctness — pynmea2 Field Names

| Sentence | Field | Expected | Implementation | Status |
|---|---|---|---|---|
| GGA | HDOP | `msg.horizontal_dil` | `float(msg.horizontal_dil)` (line ~199) | ✅ Pass |
| GGA | Fix quality | `int(msg.gps_qual or 0)` | `int(msg.gps_qual) if msg.gps_qual is not None else 0` | ✅ Pass (equivalent) |
| GGA | Satellites | `msg.num_sats` (str) | `msg.num_sats or "0"` | ✅ Pass |
| GGA | Altitude | `float(msg.altitude)` | `float(msg.altitude)` | ✅ Pass |
| RMC | Speed | `msg.spd_over_grnd` (knots) | `float(msg.spd_over_grnd)` | ✅ Pass |
| RMC | Course | `msg.true_course` | `float(msg.true_course)` | ✅ Pass |
| RMC | Status | `msg.status == 'A'` | `if msg.status == "A":` | ✅ Pass |
| GSA | Fix type | `str(msg.mode_fix_type)` | `msg.mode_fix_type or "1"` | ✅ Pass |
| GSA | HDOP | `msg.hdop` (str) | `float(msg.hdop) if msg.hdop else None` | ✅ Pass |
| GSA | VDOP | `msg.vdop` | `float(msg.vdop) if msg.vdop else None` | ✅ Pass |
| GSA | PDOP | `msg.pdop` | `float(msg.pdop) if msg.pdop else None` | ✅ Pass |
| GSV | Sats in view | `int(msg.num_sv_in_view)` | `int(msg.num_sv_in_view or 0)` | ✅ Pass |
| VTG | Speed km/h | `msg.spd_over_grnd_kmph` | `float(msg.spd_over_grnd_kmph)` | ✅ Pass |
| VTG | Course | `msg.true_track` | `float(msg.true_track)` | ✅ Pass |

### Thread Safety

* [x] All widget updates called from main thread only — `_update_display` is invoked
  exclusively from `_poll_queue`, which is scheduled by `root.after()`.
* [x] `GPSReader` never calls any `tk` method.
* [x] `queue.Queue` is the only shared object between threads.

### Queue Pattern

* Checklist specifies `("data", gps_data)` tuples for data items.
* Implementation puts `dataclasses.replace(self._data)` — a bare `GPSData` instance.
* `_poll_queue` handles both correctly: `elif isinstance(item, GPSData): latest = item`.
* Plan details (Step 5.2) also show `elif isinstance(item, GPSData):`.
* **Assessment**: Minor deviation from review checklist, but fully consistent with the
  plan details and correct in all scenarios.

### Serial Error Handling

* Checklist requires: "Reconnect on SerialException".
* Plan details (Step 3.2): "The thread terminates cleanly when `stop_event` is set or
  a `SerialException` occurs."
* Implementation terminates on SerialException, posts `("error", str)`, UI shows error.
* **Assessment**: No reconnect logic present. The plan explicitly designed for
  terminate-not-reconnect. This is a design-level gap, not an implementation bug.
  Reconnect requires a new design decision (restart thread vs retry loop).

### Port Auto-Detection

* [x] VID/PID match: `port_info.vid == 0x1546 and port_info.pid == 0x01A7` ✅
* [x] Keyword fallback: searches description for "gps", "u-blox", "gnss" ✅
* [x] Final fallback: `DEFAULT_PORT` = `os.environ.get("GPS_PORT", "/dev/ttyACM0")` ✅

### UI Completeness

| Field | StringVar Key | Displayed | Color-coded |
|---|---|---|---|
| Latitude | `latitude` | ✅ Left panel | — |
| Longitude | `longitude` | ✅ Left panel | — |
| Altitude (m) | `altitude` | ✅ Left panel | — |
| Speed (km/h) | `speed_kmh` | ✅ Left panel | — |
| Speed (knots) | `speed_knots` | ✅ Left panel | — |
| Course (true) | `true_course` | ✅ Left panel | — |
| UTC Time | `utc_time` | ✅ Title bar | — |
| UTC Date | `utc_date` | ✅ Left panel | — |
| Fix status | `fix_status` | ✅ Title bar | ✅ RED/YELLOW/GREEN |
| Fix type | `fix_type` | ✅ Compass panel | ✅ RED/YELLOW/GREEN |
| Sats used | `num_sats_used` | ✅ Left panel | — |
| Sats in view | `sats_in_view` | ✅ Left panel | — |
| HDOP | `hdop` | ✅ Compass panel | — |
| VDOP | `vdop` | ✅ Compass panel | — |
| PDOP | `pdop` | ✅ Compass panel | — |
| Mag variation | `mag_variation` | ✅ Left panel | — |

All 16 required display fields are present.

### Coordinate Format

* Review checklist requires DDM format: `DD° MM.MMMM' N/S` (e.g., `19° 29.0450' S`).
* Implementation displays decimal degrees: `fmt_float(d.latitude, 6)` → `19.484083`.
* **Finding [Major]**: DDM/DMS formatting not implemented. See Missing Work section.

### Shutdown and Lifecycle

* [x] `_on_close()` sets `self._stop_event` before scheduling `destroy()` ✅
* [x] ESC: exits fullscreen if fullscreen, otherwise closes ✅
* [x] `q` / `Ctrl+Q` / window close all route to `_on_close()` ✅
* [x] F11 toggles fullscreen ✅

### Validation Commands

* `python -m py_compile gps_viewer.py` — **Passed** (recorded in changes log)
* `pip install -r requirements.txt` — **Passed** (recorded in changes log)
* `python -c "import pynmea2, serial; from serial.tools import list_ports; print('imports OK')"` — **Passed** (terminal context confirms exit 0)

---

## Additional or Deviating Changes

* `gps_viewer.py` — Window size changed to 900×680 instead of 800×480 from plan overview
  * Reason: Changes log notes user explicitly specified 900×680; resizable=True added

* `gps_viewer.py` — DOP fields moved from status bar (per details) to compass panel
  * Reason: Layout refactoring; all DOP values still displayed — no data missing

* `gps_viewer.py` — UTC time added to title bar (not in details spec)
  * Reason: Enhancement; duplicate display (also in left panel via `utc_time` StringVar is absent — UTC time is in title bar only). Left panel shows UTC Date; UTC Time only in title bar.

* `gps_viewer.py` — `COLOR_GOOD` changed from `#2ecc71` (details) to `#00ff88`; `COLOR_BAD` from `#e74c3c` to `#ff4444`
  * Reason: Changes log notes colors match user-specified color scheme exactly

* `gps_viewer.py` — VTG also updates `speed_knots` via `msg.spd_over_grnd_kts`
  * Reason: Changes log notes this as intentional improvement for accuracy

* `gps_viewer.py` — `GPSReader` sends a `("status", msg)` tuple on connect (not in details)
  * Reason: Improves UI feedback; `_poll_queue` handles it with `status_msg` variable

---

## Missing Work

* **DDM coordinate formatting** — `_update_display` uses `fmt_float(d.latitude, 6)`.
  Review checklist item 9 requires `DD° MM.MMMM' N/S` format.
  * Expected from: Review checklist, item 9
  * Impact: **Major** — coordinates shown as unsigned decimal degrees; hemisphere
    direction (N/S/E/W) and degree-minute breakdown not visible to the user

* **Reconnect on SerialException** — `GPSReader` terminates on disconnect. No UI retry
  or automatic reconnect mechanism exists. User must restart the application.
  * Expected from: Review checklist, item 4
  * Impact: **Major** (usability) — GPS dongles can disconnect and reconnect; requiring
    manual restart is a significant usability gap, especially for embedded/Pi use
  * Note: The plan details explicitly designed terminate-not-reconnect; this requires
    a design decision to add a reconnect loop or restart mechanism

---

## Follow-Up Work

### Deferred from Current Scope

* **Satellite SNR bar chart** — Research (Lines 508–540) includes a full implementation
  for SNR bar chart using GSV data; not included in plan
  * Source: research (Lines 508–540)
  * Recommendation: Add a secondary Canvas widget below the compass showing per-satellite
    SNR bars using `GSV sv_prn_num_N`, `snr_N` fields

* **`/dev/serial/by-id/` symlink detection** — Research notes stable symlinks as an
  alternative to VID/PID detection, available after udev rule setup
  * Source: research (Lines 490–495)
  * Recommendation: Low priority; VID/PID detection is more portable

* **autostart launcher script** — Research actionable next steps (item 5) suggests a
  systemd unit or `rc.local` launcher with `DISPLAY=:0`
  * Source: research (Lines ~700)
  * Recommendation: Create `GPS-Viewer/scripts/launch.sh` and a systemd service file

### Identified During Review

* **Implement DDM coordinate formatting** (addresses Major finding above)
  * Context: Replace `fmt_float(d.latitude, 6)` / `fmt_float(d.longitude, 6)` with a
    DDM formatter that produces `DD° MM.MMMM' N` / `DD° MM.MMMM' W` strings.
    `pynmea2` stores `msg.latitude` as signed decimal degrees; convert with:
    ```python
    def fmt_ddm(decimal_deg: Optional[float], pos_dir: str, neg_dir: str) -> str:
        if decimal_deg is None:
            return "---"
        sign = 1 if decimal_deg >= 0 else -1
        hemisphere = pos_dir if decimal_deg >= 0 else neg_dir
        deg = int(abs(decimal_deg))
        minutes = (abs(decimal_deg) - deg) * 60
        return f"{deg:d}\u00b0 {minutes:07.4f}\u2019 {hemisphere}"
    ```
    Call with `fmt_ddm(d.latitude, "N", "S")` and `fmt_ddm(d.longitude, "E", "W")`.

* **Implement reconnect loop in `GPSReader`**
  * Context: Wrap the serial open + read loop in a retry loop that waits 3 s on
    `SerialException` before reconnecting, respecting `stop_event` during the wait.

* **`fix_quality` field not displayed** — `GPSData.fix_quality` is stored (from GGA
  `gps_qual`: 0=No Fix, 1=GPS Fix, 2=DGPS Fix) but never surfaced in the UI. The UI
  shows `fix_type` (from GSA) but not the GGA quality code.
  * Context: Low priority; `fix_type` from GSA gives a richer 3-level classification.
    Consider adding a `FIX QUALITY` sub-label or tooltip.

---

## Review Completion

**Overall Status**: ITERATE

**Reviewer Notes**:

The implementation is technically correct — all pynmea2 field names, threading patterns,
and error handling are right. Two items from the review checklist are not satisfied:

1. **DDM coordinate formatting** (Major): Coordinates display as unsigned decimal degrees.
   The fix is a small helper function (see Follow-Up Work above). This does not require
   replanning — it is a self-contained change to `_update_display`.

2. **Reconnect on SerialException** (Major, usability): The GPSReader terminates on
   disconnect. For a Pi dashboard running indefinitely, reconnect is important. This
   requires a design decision: either a retry loop inside `GPSReader.run()` or a
   watchdog in `GPSApp._poll_queue` that restarts the reader thread.

All pynmea2 field names are verified correct, thread safety is solid, and the UI
displays all required fields. The two fixes above are incremental and do not require
replanning.
