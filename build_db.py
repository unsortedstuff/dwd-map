#!/usr/bin/env python3
"""Build the SQLite database for the DWD climate app.

Reads the cached DWD parquet files (hist + recent per station) plus the
station metadata CSV, and writes a single SQLite database containing:

  - stations:     one row per station with coordinates (only stations that
                  actually have measurement data)
  - measurements: full daily TXK/TNK/TMK/RSK series for every station

Run from the dwd-app directory:

    python build_db.py                      # uses ../dwd-infografiken/dwd_cache
    python build_db.py --cache /path/cache  # custom cache dir
    python build_db.py --db climate.sqlite  # custom output
"""
import argparse
import csv
import re
import sqlite3
from pathlib import Path

import pandas as pd

DEFAULT_CACHE = Path(__file__).resolve().parent.parent / "dwd-infografiken" / "dwd_cache"
DEFAULT_DB = Path(__file__).resolve().parent / "climate.sqlite"

# DWD daily columns we keep. MESS_DATUM is the measurement date.
#   TXK = daily max temp (°C), TNK = daily min temp (°C),
#   TMK = daily mean temp (°C), RSK = daily precipitation (mm)
VALUE_COLS = ["TXK", "TNK", "TMK", "RSK"]
MISSING = -999.0


def clean_state(value: str) -> str:
    """Strip the trailing access-status word ('Frei') and whitespace."""
    return re.sub(r"\s+Frei$", "", value).strip()


def load_station_meta(cache_dir: Path) -> dict:
    station_file = cache_dir / "station_names.csv"
    with station_file.open(newline="", encoding="utf-8") as fh:
        return {
            row["station_id"].zfill(5): {
                "name": row["name"].strip(),
                "state": clean_state(row["bundesland"]),
                "height": int(float(row["hoehe"])),
                "lat": float(row["breite"]),
                "lon": float(row["laenge"]),
            }
            for row in csv.DictReader(fh)
        }


def load_station_measurements(cache_dir: Path, station_id: str) -> pd.DataFrame | None:
    """Merge hist + recent parquet, dedupe by date, clean missing values."""
    frames = []
    for suffix in ("hist", "recent"):
        f = cache_dir / f"{station_id}_{suffix}.parquet"
        if f.exists():
            frames.append(pd.read_parquet(f, columns=["MESS_DATUM"] + VALUE_COLS))
    if not frames:
        return None

    df = pd.concat(frames, ignore_index=True)
    df["MESS_DATUM"] = pd.to_datetime(df["MESS_DATUM"], errors="coerce")
    df = df.dropna(subset=["MESS_DATUM"])
    # recent overlaps hist near the present; keep the recent (last) row.
    df = df.drop_duplicates(subset=["MESS_DATUM"], keep="last")

    for col in VALUE_COLS:
        df[col] = pd.to_numeric(df[col], errors="coerce")
        df.loc[df[col] <= MISSING, col] = pd.NA

    df = df.sort_values("MESS_DATUM").reset_index(drop=True)
    # Store date as a compact YYYYMMDD integer and year separately.
    df["date"] = df["MESS_DATUM"].dt.strftime("%Y%m%d").astype(int)
    df["year"] = df["MESS_DATUM"].dt.year
    # Temperatures stored as integer tenths of a degree, precip as
    # integer tenths of a mm. SQLite packs small ints into 1-2 bytes,
    # which keeps the full daily DB well under the 512 MB free tier.
    for col in ("TXK", "TNK", "TMK", "RSK"):
        df[col] = (df[col] * 10).round()
    return df


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        DROP TABLE IF EXISTS stations;
        DROP TABLE IF EXISTS measurements;

        CREATE TABLE stations (
            station_id TEXT PRIMARY KEY,
            name       TEXT NOT NULL,
            state      TEXT,
            height     INTEGER,
            lat        REAL NOT NULL,
            lon        REAL NOT NULL,
            first_year INTEGER,
            last_year  INTEGER,
            n_days     INTEGER
        );

        -- date is YYYYMMDD; txk/tnk/tmk are tenths of °C; rsk is tenths of mm.
        CREATE TABLE measurements (
            station_id TEXT NOT NULL,
            date       INTEGER NOT NULL,
            year       INTEGER NOT NULL,
            txk        INTEGER,
            tnk        INTEGER,
            tmk        INTEGER,
            rsk        INTEGER,
            PRIMARY KEY (station_id, date)
        );
        """
    )


def build(cache_dir: Path, db_path: Path) -> None:
    meta = load_station_meta(cache_dir)
    station_ids = sorted(
        p.stem.replace("_hist", "")
        for p in cache_dir.glob("*_hist.parquet")
    )
    print(f"Found {len(station_ids)} stations with measurement data.")

    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(db_path)
    create_schema(conn)

    n_stations = 0
    n_rows = 0
    for sid in station_ids:
        if sid not in meta:
            print(f"  skip {sid}: no metadata")
            continue
        df = load_station_measurements(cache_dir, sid)
        if df is None or df.empty:
            continue

        m = meta[sid]
        conn.execute(
            "INSERT INTO stations VALUES (?,?,?,?,?,?,?,?,?)",
            (
                sid, m["name"], m["state"], m["height"], m["lat"], m["lon"],
                int(df["year"].min()), int(df["year"].max()), len(df),
            ),
        )

        rows = [
            (
                sid, int(r.date), int(r.year),
                None if pd.isna(r.TXK) else int(r.TXK),
                None if pd.isna(r.TNK) else int(r.TNK),
                None if pd.isna(r.TMK) else int(r.TMK),
                None if pd.isna(r.RSK) else int(r.RSK),
            )
            for r in df.itertuples(index=False)
        ]
        conn.executemany(
            "INSERT INTO measurements VALUES (?,?,?,?,?,?,?)", rows
        )
        n_stations += 1
        n_rows += len(rows)
        print(f"  {sid} {m['name']}: {len(rows)} days")

    conn.executescript(
        "CREATE INDEX idx_meas_station_year ON measurements(station_id, year);"
    )
    conn.commit()
    conn.execute("VACUUM")
    conn.close()
    print(f"\nDone. {n_stations} stations, {n_rows} daily rows -> {db_path}")
    print(f"DB size: {db_path.stat().st_size / 1e6:.1f} MB")


def main() -> None:
    ap = argparse.ArgumentParser(description="Build the DWD SQLite database.")
    ap.add_argument("--cache", type=Path, default=DEFAULT_CACHE,
                    help="DWD parquet cache directory")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB,
                    help="output SQLite file")
    args = ap.parse_args()
    build(args.cache, args.db)


if __name__ == "__main__":
    main()
