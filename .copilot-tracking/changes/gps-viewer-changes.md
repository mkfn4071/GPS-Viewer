<!-- markdownlint-disable-file -->
# Release Changes: GPS Viewer — Native Python Raspberry Pi Application

**Related Plan**: 2026-04-30-gps-viewer-plan.instructions.md
**Implementation Date**: 2026-04-30

## Summary

Single-file native Python GPS viewer application for the VK-162 USB GPS Dongle on
Raspberry Pi. Reads live NMEA 0183 data from the serial port in a background daemon
thread and displays all GPS telemetry in a dark-themed tkinter UI (900×680 windowed,
fullscreen on Pi).

## Changes

### Added

* `GPS-Viewer/requirements.txt` — Runtime dependencies: pyserial>=3.5, pynmea2>=1.18.0
* `GPS-Viewer/gps_viewer.py` — Complete single-file application including:
  - Color/font/size constants (dark theme)
  - `GPSData` dataclass with all 17 GPS telemetry fields
  - `find_gps_port()` — auto-detects VK-162 by USB VID/PID 0x1546/0x01A7, falls back to description keywords then `/dev/ttyACM0`
  - `GPSReader(threading.Thread)` — daemon thread; reads NMEA sentences via `TextIOWrapper`, parses GGA/RMC/GSA/GSV/VTG, pushes `GPSData` snapshots via `queue.Queue`
  - `CompassWidget(tk.Canvas)` — live compass rose with tick marks, cardinal labels (N in red), heading needle, bearing text
  - `GPSApp` — main UI class: title bar (fix status + UTC time), left panel (Position + Navigation fields), right panel (compass + DOP values), status bar (port info); queue polling via `root.after(100)`
  - Entry point with Raspberry Pi detection for auto-fullscreen; `--fullscreen` CLI flag for desktop testing
  - F11 toggle fullscreen, Escape exit fullscreen/close, Ctrl+Q/q quit bindings

### Modified

* None

### Removed

* None

## Additional or Deviating Changes

* Window size set to 900×680 (instead of 800×480 from plan overview) to match the user request specification of 900×680; resizable=True for flexibility
  * Reason: User request explicitly specified 900×680
* `COLOR_TITLE` set to `#e0e0e0` (TEXT_COLOR from user spec) rather than pure white
  * Reason: Matches the user-specified color scheme exactly
* Fix type label in compass panel also color-coded (green/yellow/red) to reinforce fix status visibility
  * Reason: Improves at-a-glance readability; no plan deviation in intent
* VTG sentence also captures knots from `spd_over_grnd_kts` in addition to km/h
  * Reason: Keeps `speed_knots` accurate when VTG is present (avoids RMC stale value)

## Release Summary

**Total files affected**: 2
**Files created**: 2 (requirements.txt, gps_viewer.py)
**Files modified**: 0
**Files removed**: 0

### Validation

* `python -m py_compile gps_viewer.py` — passed (exit 0)
* `pip install -r requirements.txt` — passed (pyserial, pynmea2 installed)
* `python -c "import pynmea2, serial; from serial.tools import list_ports"` — passed

### Deployment Notes

* On Raspberry Pi OS: `sudo apt install python3-tk` then `pip install -r requirements.txt`
* Add user to dialout group: `sudo usermod -aG dialout $USER` (then log out/in)
* Run: `python gps_viewer.py` (auto-fullscreen on Pi) or `python gps_viewer.py --fullscreen`
* Set `GPS_PORT=/dev/ttyUSB0` env var to override the auto-detected port
