from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import pandas as pd
import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .base import DataSource, FetchResult


PAGE_URL = "https://www.osmer.fvg.it/archivio.php?ln=&p=dati"
AJAX_URL = "https://www.osmer.fvg.it/ajax/getStationData.php"
COLUMNS = [
    "station_id", "station_name", "network", "region", "latitude", "longitude",
    "elevation_m", "timestamp", "variable", "value", "unit", "source_quality",
]


@dataclass(frozen=True)
class OsmerStation:
    code: str
    name: str
    value: str
    latitude: float
    longitude: float
    elevation_m: float


class OsmerFvgSource(DataSource):
    """Archivio giornaliero ufficiale OSMER/ARPA FVG."""

    def __init__(self, source_id: str, config: dict[str, object], root: Path) -> None:
        super().__init__(source_id, config)
        self.root = root
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "ItaliaMeteoLab/0.1 dati-meteo-ricerca"})
        retry = Retry(total=3, backoff_factor=0.7, status_forcelist=(429, 500, 502, 503, 504))
        self.session.mount("https://", HTTPAdapter(max_retries=retry))

    def fetch(self, since: datetime | None = None) -> FetchResult:
        timeout = float(self.config.get("timeout_seconds", 60))
        page = self.session.get(PAGE_URL, timeout=timeout)
        page.raise_for_status()
        self.session.cookies.set("meteofvg_cookie", "1", domain="www.osmer.fvg.it", path="/")
        stations = discover_osmer_stations(
            page.text, bool(self.config.get("include_retired", False))
        )
        now_local = pd.Timestamp.now(tz="Europe/Rome")
        replay_days = int(self.config.get("replay_days", 7))
        start = now_local - pd.Timedelta(days=replay_days)
        if since is not None:
            latest = pd.Timestamp(since)
            if latest.tzinfo is None:
                latest = latest.tz_localize("UTC")
            start = min(start, latest.tz_convert("Europe/Rome") - pd.Timedelta(days=1))
        months = sorted({(start.year, start.month), (now_local.year, now_local.month)})
        frames: list[pd.DataFrame] = []
        raw_responses: list[dict[str, object]] = []
        errors: list[str] = []
        pause = float(self.config.get("request_delay_seconds", 0.1))
        for station in stations:
            for year, month in months:
                try:
                    html = self._fetch_month(station, year, month, timeout)
                    frame = parse_osmer_table(html, station, year)
                    if not frame.empty:
                        frames.append(frame)
                    raw_responses.append({
                        "station": station.value, "year": year, "month": month, "html": html,
                    })
                except Exception as exc:
                    errors.append(f"{station.code} {year}-{month:02d}: {exc}")
                if pause:
                    time.sleep(pause)
        if not frames and errors:
            raise RuntimeError(f"Nessuna stazione OSMER acquisita; primo errore: {errors[0]}")
        frame = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=COLUMNS)
        cutoff = start.tz_convert("UTC")
        if not frame.empty:
            frame = frame[frame["timestamp"] >= cutoff].drop_duplicates(
                ["station_id", "timestamp", "variable"], keep="last"
            )
        raw_dir = self.root / "data" / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        raw_path = raw_dir / f"{self.source_id}_{stamp}.json"
        raw_path.write_text(json.dumps({
            "source_page": PAGE_URL,
            "station_count": len(stations),
            "errors": errors,
            "responses": raw_responses,
        }, ensure_ascii=False), encoding="utf-8")
        newest = frame["timestamp"].max().to_pydatetime() if not frame.empty else since
        return FetchResult(
            self.source_id, frame, [str(raw_path)], newest,
            f"OSMER: {len(stations)} stazioni, {len(frame)} misure, {len(errors)} errori",
        )

    def _fetch_month(self, station: OsmerStation, year: int, month: int, timeout: float) -> str:
        payload = {"a": str(year), "m": str(month), "g": "1", "s": station.value,
                   "t": "H_3", "ln": "", "o": "visualizza"}
        response = self.session.post(
            AJAX_URL,
            headers={"Referer": PAGE_URL, "X-Requested-With": "XMLHttpRequest",
                     "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"},
            data=urlencode(payload), timeout=timeout,
        )
        response.raise_for_status()
        html = response.json()
        if not isinstance(html, str):
            raise ValueError("risposta JSON non testuale")
        return html


def discover_osmer_stations(html: str, include_retired: bool = False) -> list[OsmerStation]:
    stations: list[OsmerStation] = []
    soup = BeautifulSoup(html, "html.parser")
    for option in soup.select("#stazione option"):
        value = option.get("value", "").strip()
        parts = value.split("@")
        if len(parts) != 6 or parts[2] != "syn":
            continue
        code, name, _, lat, lon, elevation = parts
        lowered = name.lower()
        if not include_retired and ("fino al" in lowered or "interruzione" in lowered):
            continue
        stations.append(OsmerStation(code, name, value, float(lat), float(lon), float(elevation)))
    return stations


def parse_osmer_table(html: str, station: OsmerStation, year: int) -> pd.DataFrame:
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table")
    if table is None:
        return pd.DataFrame(columns=COLUMNS)
    table_rows = table.find_all("tr")
    if not table_rows:
        return pd.DataFrame(columns=COLUMNS)
    headers = [_clean(cell) for cell in table_rows[0].find_all(["th", "td"])]
    normalized_headers = [_normalize_header(header) for header in headers]
    mappings = _header_mappings(normalized_headers)
    rows: list[dict[str, object]] = []
    for tr in table_rows[1:]:
        cells = [_clean(cell) for cell in tr.find_all(["th", "td"])]
        if len(cells) != len(headers):
            continue
        try:
            month, day = int(cells[0]), int(cells[1].rstrip("*"))
            timestamp = pd.Timestamp(year=year, month=month, day=day, hour=12, tz="Europe/Rome").tz_convert("UTC")
        except (ValueError, IndexError):
            continue
        common = {
            "station_id": f"osmer:{station.code}", "station_name": station.name,
            "network": "ARPA FVG - OSMER", "region": "Friuli-Venezia Giulia",
            "latitude": station.latitude, "longitude": station.longitude,
            "elevation_m": station.elevation_m, "timestamp": timestamp,
            "source_quality": "giornaliero_pubblicato",
        }
        for index, variable, unit, factor in mappings:
            value = _parse_number(cells[index])
            if value is not None:
                rows.append({**common, "variable": variable, "value": value * factor, "unit": unit})
    return pd.DataFrame(rows, columns=COLUMNS)


def _header_mappings(headers: list[str]) -> list[tuple[int, str, str, float]]:
    result: list[tuple[int, str, str, float]] = []
    rules = [
        ("pioggia", "precipitation", "mm", 1.0),
        ("temp min", "temperature_min", "°C", 1.0),
        ("temp med", "temperature_mean", "°C", 1.0),
        ("temp max", "temperature_max", "°C", 1.0),
        ("umidita med", "humidity", "%", 1.0),
        ("vento med", "wind_mean", "m/s", 1 / 3.6),
        ("vento max", "wind_gust", "m/s", 1 / 3.6),
        ("dir v max", "wind_direction", "degree", 1.0),
        ("press med", "pressure", "hPa", 1.0),
    ]
    for index, header in enumerate(headers):
        for needle, variable, unit, factor in rules:
            if needle in header:
                result.append((index, variable, unit, factor))
                break
    return result


def _clean(cell: object) -> str:
    return cell.get_text(" ", strip=True)


def _normalize_header(value: str) -> str:
    return (value.lower().replace(".", "").replace("à", "a").replace("°", " ")
            .replace("%", " ").replace("/", " ").replace("  ", " ").strip())


def _parse_number(value: str) -> float | None:
    cleaned = value.strip().replace(" ", "").replace(",", ".")
    if cleaned in {"", "-", "--", "n.d.", "nd"}:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None
