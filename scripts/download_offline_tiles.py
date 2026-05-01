"""
Offline Tile Downloader for GPS Viewer
Run this once on an internet-connected machine to pre-download map tiles.

Usage:
    python scripts/download_offline_tiles.py [options]

Options:
    --top-lat   Top (north) latitude boundary    [default: 55.4  — Ireland NW]
    --left-lon  Left (west) longitude boundary   [default: -10.7 — Ireland NW]
    --bot-lat   Bottom (south) latitude boundary [default: 51.3  — Ireland SE]
    --right-lon Right (east) longitude boundary  [default: -5.9  — Ireland SE]
    --zoom-min  Minimum zoom level               [default: 0]
    --zoom-max  Maximum zoom level               [default: 14]
                  z14 ≈ 500 MB,  z16 ≈ 2 GB,  z17 ≈ 8 GB
    --db        Output database path             [default: ../offline_tiles.db]

The default bounding box covers the island of Ireland.
Adjust --top-lat / --left-lon / --bot-lat / --right-lon for your region.

After downloading, copy offline_tiles.db to the GPS Viewer directory on the
Raspberry Pi (same folder as gps_viewer.py).
"""
import argparse
import os

import tkintermapview


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download offline map tiles for GPS Viewer"
    )
    parser.add_argument("--top-lat",   type=float, default=55.4,
                        help="Top (north) latitude boundary")
    parser.add_argument("--left-lon",  type=float, default=-10.7,
                        help="Left (west) longitude boundary")
    parser.add_argument("--bot-lat",   type=float, default=51.3,
                        help="Bottom (south) latitude boundary")
    parser.add_argument("--right-lon", type=float, default=-5.9,
                        help="Right (east) longitude boundary")
    parser.add_argument("--zoom-min",  type=int,   default=0,
                        help="Minimum zoom level to download")
    parser.add_argument("--zoom-max",  type=int,   default=14,
                        help="Maximum zoom level (14≈500MB, 16≈2GB, 17≈8GB)")
    parser.add_argument("--db",        type=str,   default=None,
                        help="Output SQLite database path")
    args = parser.parse_args()

    db_path = args.db or os.path.join(
        os.path.dirname(__file__), "..", "offline_tiles.db"
    )
    db_path = os.path.abspath(db_path)

    top_left     = (args.top_lat,  args.left_lon)
    bottom_right = (args.bot_lat,  args.right_lon)

    print("Downloading offline map tiles")
    print(f"  Region:     {top_left} (NW) → {bottom_right} (SE)")
    print(f"  Zoom range: {args.zoom_min} – {args.zoom_max}")
    print(f"  Database:   {db_path}")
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
