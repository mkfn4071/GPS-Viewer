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
    print(f"Database initialized: {DB_PATH}")
    print("Tables created: trips, track_points, odometer")
    print("Odometer row seeded (id=1)")


if __name__ == "__main__":
    main()
