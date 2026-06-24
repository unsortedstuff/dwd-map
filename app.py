#!/usr/bin/env python3
"""Flask backend for the DWD climate app.

Serves a homepage that locates the user, finds the nearest DWD weather
station, and returns climate statistics for it. All daily measurements
live in climate.sqlite (built by build_db.py).

Endpoints
    GET  /                          -> homepage
    GET  /api/stations              -> all stations (id, name, lat, lon)
    GET  /api/nearest?lat=&lon=     -> nearest station + distance + far flag
    GET  /api/station/<id>/stats    -> yearly climate statistics
"""
import math
import sqlite3
from pathlib import Path

from flask import Flask, g, jsonify, render_template, request

DB_PATH = Path(__file__).resolve().parent / "climate.sqlite"
FAR_KM = 100.0          # warn the user if the nearest station is farther
HOT_DAY_C = 30.0        # Hitzetag: daily max >= 30 °C
TROPICAL_NIGHT_C = 20.0  # Tropennacht: daily min >= 20 °C
ANOMALY_REF = (1961, 1990)  # WMO reference period for temperature anomalies

app = Flask(__name__)


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/stations")
def api_stations():
    rows = get_db().execute(
        "SELECT station_id, name, state, lat, lon FROM stations ORDER BY name"
    ).fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/nearest")
def api_nearest():
    try:
        lat = float(request.args["lat"])
        lon = float(request.args["lon"])
    except (KeyError, ValueError):
        return jsonify({"error": "lat and lon query parameters are required"}), 400

    rows = get_db().execute(
        "SELECT station_id, name, state, height, lat, lon, "
        "first_year, last_year, n_days FROM stations"
    ).fetchall()

    nearest = None
    best = float("inf")
    for r in rows:
        d = haversine_km(lat, lon, r["lat"], r["lon"])
        if d < best:
            best, nearest = d, r

    station = dict(nearest)
    station["distance_km"] = round(best, 1)
    station["too_far"] = best > FAR_KM
    station["far_threshold_km"] = FAR_KM
    return jsonify(station)


@app.route("/api/station/<station_id>/stats")
def api_station_stats(station_id: str):
    db = get_db()
    station = db.execute(
        "SELECT station_id, name, state, height, lat, lon, "
        "first_year, last_year, n_days FROM stations WHERE station_id = ?",
        (station_id,),
    ).fetchone()
    if station is None:
        return jsonify({"error": "unknown station"}), 404

    # Values are stored as integer tenths; min coverage of 300 days/year
    # keeps partial first/last years from skewing the trend.
    rows = db.execute(
        """
        SELECT year,
               SUM(CASE WHEN txk >= ? THEN 1 ELSE 0 END) AS hot_days,
               SUM(CASE WHEN tnk >= ? THEN 1 ELSE 0 END) AS tropical_nights,
               MAX(txk) AS max_txk,
               AVG(tmk) AS mean_tmk,
               SUM(rsk) AS total_rsk,
               COUNT(*) AS n_days
        FROM measurements
        WHERE station_id = ?
        GROUP BY year
        HAVING n_days >= 300
        ORDER BY year
        """,
        (int(HOT_DAY_C * 10), int(TROPICAL_NIGHT_C * 10), station_id),
    ).fetchall()

    years, hot, tropical, max_temp, mean_temp, precip = [], [], [], [], [], []
    for r in rows:
        years.append(r["year"])
        hot.append(r["hot_days"])
        tropical.append(r["tropical_nights"])
        max_temp.append(round(r["max_txk"] / 10, 1) if r["max_txk"] is not None else None)
        mean_temp.append(round(r["mean_tmk"] / 10, 1) if r["mean_tmk"] is not None else None)
        precip.append(round(r["total_rsk"] / 10, 1) if r["total_rsk"] is not None else None)

    return jsonify({
        "station": dict(station),
        "years": years,
        "hot_days": hot,
        "tropical_nights": tropical,
        "max_temp": max_temp,
        "mean_temp": mean_temp,
        "precipitation": precip,
        "periods": period_comparison(years, hot, tropical),
        "anomaly": temp_anomalies(years, mean_temp),
    })


def temp_anomalies(years, mean_temp):
    """Yearly mean-temperature deviation from the 1961–1990 baseline.

    Returns the baseline (or None if the reference period isn't covered)
    and per-year deltas aligned with `years`.
    """
    start, end = ANOMALY_REF
    ref = [t for y, t in zip(years, mean_temp) if t is not None and start <= y <= end]
    if not ref:
        return {"baseline": None, "ref_label": f"{start}–{end}", "values": []}
    baseline = sum(ref) / len(ref)
    values = [round(t - baseline, 2) if t is not None else None for t in mean_temp]
    return {
        "baseline": round(baseline, 2),
        "ref_label": f"{start}–{end}",
        "n_ref_years": len(ref),
        "values": values,
    }


def period_comparison(years, hot, tropical):
    """Average hot days / tropical nights for the three reference periods."""
    defs = [(1961, 1990, "1961–1990"), (1991, 2020, "1991–2020"), (2016, 2025, "Letzte 10 Jahre")]
    out = []
    for start, end, label in defs:
        idx = [i for i, y in enumerate(years) if start <= y <= end]
        if not idx:
            out.append({"label": label, "hot_days": None, "tropical_nights": None, "n_years": 0})
            continue
        out.append({
            "label": label,
            "hot_days": round(sum(hot[i] for i in idx) / len(idx), 1),
            "tropical_nights": round(sum(tropical[i] for i in idx) / len(idx), 1),
            "n_years": len(idx),
        })
    return out


if __name__ == "__main__":
    app.run(debug=True, port=5002)
