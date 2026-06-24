# DWD Klima-App

Eine Flask-Web-App, die den Standort der Nutzer:innen abfragt, die
nächstgelegene DWD-Wetterstation findet und deren Klimadaten (Hitzetage,
Tropennächte, Temperatur- und Niederschlagsverlauf) im Browser darstellt.
Ist die nächste Station weiter als 100 km entfernt, wird ein Hinweis angezeigt.

Die kompletten Tagesmessdaten liegen in einer SQLite-Datenbank, die für den
Betrieb auf [PythonAnywhere](https://www.pythonanywhere.com/) ausgelegt ist.

## Architektur

```
DWD-Parquet-Cache  --build_db.py-->  climate.sqlite  --app.py (Flask)-->  Browser (Chart.js)
(dwd-downloader)                     stations +                            Standortabfrage,
                                     measurements                          Diagramme, 100-km-Hinweis
```

- **`build_db.py`** – ETL: liest die gecachten DWD-Parquet-Dateien (`*_hist`/`*_recent`
  je Station), entfernt Dubletten, ersetzt Fehlwerte (`-999`) und schreibt zwei Tabellen:
  - `stations` – eine Zeile je Station mit Koordinaten (`lat`/`lon`), Höhe, Datenzeitraum.
  - `measurements` – alle Tageswerte: `txk` (Max), `tnk` (Min), `tmk` (Mittel), `rsk` (Niederschlag).
    Datum als `YYYYMMDD`-Integer, Temperaturen/Niederschlag als Zehntel-Integer – dadurch
    bleibt die DB mit ~5,4 Mio. Zeilen bei ~360 MB (unter dem 512-MB-Limit des PythonAnywhere-Free-Tier).
- **`app.py`** – Flask-Backend mit JSON-API + Homepage.
- **`templates/` + `static/`** – Frontend (HTML, CSS, Chart.js).

## API

| Endpoint | Beschreibung |
|---|---|
| `GET /` | Homepage |
| `GET /api/stations` | Alle Stationen (`station_id`, `name`, `state`, `lat`, `lon`) |
| `GET /api/nearest?lat=&lon=` | Nächste Station inkl. `distance_km` und `too_far` (>100 km) |
| `GET /api/station/<id>/stats` | Jahresstatistik: Hitzetage, Tropennächte, Max-/Mitteltemperatur, Niederschlag + 3-Perioden-Vergleich |

## Lokal ausführen

```bash
cd dwd-app
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# 1) Datenbank bauen (nutzt standardmäßig ../dwd-infografiken/dwd_cache)
python build_db.py
#    oder: python build_db.py --cache /pfad/zum/dwd_cache --db climate.sqlite

# 2) Server starten
python app.py            # http://127.0.0.1:5001
```

Die Standortabfrage (Geolocation) funktioniert in modernen Browsern nur über
`https://` oder `http://localhost`. Alternativ lässt sich jede Station über das
Dropdown auswählen.

## Deployment auf PythonAnywhere

1. Code und die gebaute `climate.sqlite` ins Home-Verzeichnis laden, z. B. nach
   `/home/<user>/dwd-app/`. (Die DB lokal bauen und hochladen – auf dem Free-Tier
   ist es einfacher, als den kompletten DWD-Cache dort zu erzeugen.)
2. Im **Web**-Tab eine neue Web-App anlegen → **Manual configuration** → passende Python-Version.
3. Eine **virtualenv** anlegen und `pip install -r requirements.txt` ausführen.
4. Die **WSGI configuration file** anpassen, sodass sie `application` aus `wsgi.py` importiert:

   ```python
   import sys
   path = "/home/<user>/dwd-app"
   if path not in sys.path:
       sys.path.insert(0, path)
   from wsgi import application
   ```

5. Web-App neu laden. Fertig.

> **Speicher:** Der Free-Tier erlaubt 512 MB Disk. `climate.sqlite` ist ~360 MB,
> passt also – aber wenig Reserve. Mit `--cache` und weniger Stationen lässt sich
> die DB bei Bedarf verkleinern.

## Datenquelle

Deutscher Wetterdienst (DWD), Open Data (Tageswerte KL). Nutzung gemäß GeoNutzV
(frei mit Quellenangabe).
