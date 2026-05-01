---
applyTo: '.copilot-tracking/changes/2026-04-30-gps-viewer-changes.md'
---
<!-- markdownlint-disable-file -->
# Implementation Plan: GPS Viewer — Native Python Raspberry Pi Application

## Overview

Create a single-file native Python GPS Viewer application (`gps_viewer.py`) that reads
NMEA 0183 data from a VK-162 USB GPS Dongle and displays all GPS telemetry in real-time
on a dark-themed tkinter UI sized for the Raspberry Pi official 7" touchscreen (800×480).

## Objectives

* Auto-detect the VK-162 by USB VID `0x1546` / PID `0x01A7` using `serial.tools.list_ports`
* Fall back to `/dev/ttyACM0` at 9600 baud 8N1 when auto-detect finds nothing
* Parse GGA, RMC, GSA, GSV, VTG, GLL sentences in a background daemon thread
* Push parsed NMEA messages to the main thread via `queue.Queue` (zero direct widget access from thread)
* Update the UI via `root.after(100, poll_queue)` every 100 ms
* Display all required fields: latitude, longitude, speed (km/h + knots), altitude, course, UTC time, UTC date, fix status, satellites used, satellites in view, HDOP, VDOP, PDOP, magnetic variation
* Draw a live compass rose on a `tk.Canvas` widget using the RMC true course
* Apply dark color scheme (BG=#1a1a2e, PANEL=#16213e, ACCENT=#0f3460, VALUE=#00d4ff) suitable for the 800×480 touchscreen
* Exit cleanly on ESC / `q` keypress and on window close

## Context Summary

### Project Files

* `c:\Workspaces\GPS-Viewer\.copilot-tracking\research\gps-viewer-research.md` — Full hardware, NMEA, library, and UI research
* `c:\Workspaces\LogViewer\mlg_log_viewer.py` — Workspace reference for threading + queue + tkinter pattern
* `c:\Workspaces\LogViewer\requirements.txt` — Workspace convention for minimal `requirements.txt` format

### References

* `.copilot-tracking/research/gps-viewer-research.md` — All field names, type signatures, and code patterns
* `https://github.com/Knio/pynmea2` — pynmea2 talker field definitions (verified in research)
* `https://pyserial.readthedocs.io/en/latest/tools.html` — `serial.tools.list_ports` API

## Implementation Checklist

### [ ] Implementation Phase 1: Project Setup

<!-- parallelizable: false -->

* [ ] Step 1.1: Create `c:\Workspaces\GPS-Viewer\requirements.txt`
  * Details: .copilot-tracking/details/2026-04-30-gps-viewer-details.md (Lines 28–52)
* [ ] Step 1.2: Create skeleton `c:\Workspaces\GPS-Viewer\gps_viewer.py` with module docstring, all imports, and top-level constants
  * Details: .copilot-tracking/details/2026-04-30-gps-viewer-details.md (Lines 53–95)

### [ ] Implementation Phase 2: GPSData Dataclass

<!-- parallelizable: false -->

* [ ] Step 2.1: Implement `GPSData` dataclass in `gps_viewer.py`
  * Details: .copilot-tracking/details/2026-04-30-gps-viewer-details.md (Lines 98–155)

### [ ] Implementation Phase 3: GPSReader Thread

<!-- parallelizable: false -->

* [ ] Step 3.1: Implement `find_gps_port()` function
  * Details: .copilot-tracking/details/2026-04-30-gps-viewer-details.md (Lines 158–185)
* [ ] Step 3.2: Implement `GPSReader(threading.Thread)` class
  * Details: .copilot-tracking/details/2026-04-30-gps-viewer-details.md (Lines 186–280)

### [ ] Implementation Phase 4: CompassWidget

<!-- parallelizable: false -->

* [ ] Step 4.1: Implement `CompassWidget(tk.Canvas)` class
  * Details: .copilot-tracking/details/2026-04-30-gps-viewer-details.md (Lines 283–360)

### [ ] Implementation Phase 5: GPSApp Main UI

<!-- parallelizable: false -->

* [ ] Step 5.1: Implement `GPSApp.__init__` and `_build_ui`
  * Details: .copilot-tracking/details/2026-04-30-gps-viewer-details.md (Lines 363–480)
* [ ] Step 5.2: Implement `GPSApp._poll_queue` and `_update_display`
  * Details: .copilot-tracking/details/2026-04-30-gps-viewer-details.md (Lines 481–570)
* [ ] Step 5.3: Implement `GPSApp._on_close` and keyboard bindings
  * Details: .copilot-tracking/details/2026-04-30-gps-viewer-details.md (Lines 571–595)

### [ ] Implementation Phase 6: Entry Point and Fullscreen

<!-- parallelizable: false -->

* [ ] Step 6.1: Implement `if __name__ == "__main__"` block with fullscreen support
  * Details: .copilot-tracking/details/2026-04-30-gps-viewer-details.md (Lines 598–625)

### [ ] Implementation Phase 7: Validation

<!-- parallelizable: false -->

* [ ] Step 7.1: Run full project validation
  * Verify `gps_viewer.py` has no syntax errors: `python -m py_compile gps_viewer.py`
  * Verify `requirements.txt` installs cleanly: `pip install -r requirements.txt`
  * Check imports resolve: `python -c "import pynmea2, serial"`
* [ ] Step 7.2: Fix minor validation issues
  * Correct any import or syntax errors found in Step 7.1
* [ ] Step 7.3: Report blocking issues
  * Document issues requiring additional research; avoid large-scale fixes inline

## Dependencies

* Python 3.9+ (stdlib: `tkinter`, `threading`, `queue`, `math`, `io`, `dataclasses`, `datetime`, `os`)
* `pyserial>=3.5` — serial port access and `serial.tools.list_ports`
* `pynmea2>=1.18.0` — NMEA 0183 sentence parsing

## Success Criteria

* `python -m py_compile gps_viewer.py` exits with code 0
* `pip install -r requirements.txt` completes without error
* `gps_viewer.py` is a single self-contained file requiring no other project files
* All 14 required GPS fields have display widgets with correct update logic
* `GPSReader` never calls any tkinter widget method directly
* `CompassWidget` redraws on every `after()` tick when a heading is available
* Application exits cleanly when the window is closed or ESC / `q` is pressed
