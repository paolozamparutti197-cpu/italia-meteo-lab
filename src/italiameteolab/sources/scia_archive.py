from __future__ import annotations

import csv
import hashlib
import io
import tarfile
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .base import DataSource, FetchResult


# Copia storica pubblicata con il permesso di ISPRA e licenza CC BY 4.0.
DEFAULT_URL = (
    "https://zenodo.org/records/10014915/files/observation_scia.tar?download=1"
)
DEFAULT_MD5 = "a677492bb0d6eed4a95e495176c35b99"
VARIABLE_BY_DIRECTORY = {
    "T2M_MEAN": ("temperature_mean_monthly", "Temperatura media"),
    "T2M_MAXMEAN": ("temperature_max_monthly_mean", "Temperatura massima (media)"),
    "T2M_MINMEAN": ("temperature_min_monthly_mean", "Temperatura minima (media)"),
}
COLUMNS = [
    "station_id", "station_name", "network", "region", "latitude", "longitude",
    "elevation_m", "timestamp", "variable", "value", "unit", "source_quality",
    "sample_count", "two_standard_deviations",
]


class SciaArchiveSource(DataSource):
    """Indicatori mensili storici SCIA/ISPRA pubblicati su Zenodo.

    Non trasforma le medie mensili in falsi estremi giornalieri: usa variabili
    distinte, così climatologie e trend restano interpretabili e gli indici
    giornalieri non vengono contaminati.
    """

    def __init__(self, source_id: str, config: dict[str, object], root: Path) -> None:
        super().__init__(source_id, config)
        self.root = root
        self.session = requests.Session()
        retry = Retry(
            total=4,
            backoff_factor=2,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET",),
            respect_retry_after_header=True,
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retry))

    def fetch(self, since: datetime | None = None) -> FetchResult:
        raw_dir = self.root / "data" / "raw" / "scia_archive"
        raw_dir.mkdir(parents=True, exist_ok=True)
        archive = raw_dir / "observation_scia_zenodo_10014915.tar"

        # Il record Zenodo è una versione immutabile. Se nel database esiste già
        # questa fonte, non ha senso rileggere 443 mila indicatori a ogni avvio.
        if since is not None and archive.exists() and self._valid_checksum(archive):
            return FetchResult(
                self.source_id,
                pd.DataFrame(columns=COLUMNS),
                [str(archive)],
                since,
                "Archivio SCIA immutabile già importato",
            )

        if not archive.exists() or not self._valid_checksum(archive):
            self._download(archive)
        frame = parse_scia_archive(
            archive,
            start_year=int(self.config.get("start_year", 1920)),
            end_year=int(self.config.get("end_year", 2022)),
        )
        newest = frame["timestamp"].max().to_pydatetime() if not frame.empty else since
        return FetchResult(
            self.source_id,
            frame,
            [str(archive)],
            newest,
            (
                f"SCIA storico: {len(frame)} indicatori mensili, "
                f"{frame['station_id'].nunique() if not frame.empty else 0} stazioni"
            ),
        )

    def _valid_checksum(self, path: Path) -> bool:
        expected = str(self.config.get("md5", DEFAULT_MD5)).lower()
        digest = hashlib.md5()  # noqa: S324 - verifica integrità pubblicata, non sicurezza
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest() == expected

    def _download(self, destination: Path) -> None:
        response = self.session.get(
            str(self.config.get("url", DEFAULT_URL)),
            stream=True,
            timeout=float(self.config.get("timeout_seconds", 180)),
        )
        response.raise_for_status()
        maximum = int(float(self.config.get("max_download_mb", 80)) * 1024 * 1024)
        temporary = destination.with_suffix(".part")
        written = 0
        try:
            with temporary.open("wb") as handle:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    written += len(chunk)
                    if written > maximum:
                        raise ValueError("Archivio SCIA oltre il limite configurato")
                    handle.write(chunk)
            if not self._valid_checksum(temporary):
                raise ValueError("Checksum MD5 dell'archivio SCIA non corrispondente")
            temporary.replace(destination)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise


def parse_scia_archive(path: Path, start_year: int, end_year: int) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    seen: set[tuple[str, str, int, int, str]] = set()
    with tarfile.open(path, mode="r:*") as archive:
        for member in archive.getmembers():
            if not member.isfile() or not member.name.lower().endswith(".csv"):
                continue
            directory = member.name.split("/", 1)[0]
            definition = VARIABLE_BY_DIRECTORY.get(directory)
            if definition is None:
                continue
            variable, value_column = definition
            extracted = archive.extractfile(member)
            if extracted is None:
                continue
            reader = csv.DictReader(io.TextIOWrapper(extracted, encoding="utf-8-sig"))
            for record in reader:
                try:
                    year = int(record["anno"])
                    month = int(record["mese"])
                    value = float(record[value_column].replace(",", "."))
                except (KeyError, TypeError, ValueError):
                    continue
                if not start_year <= year <= end_year or not 1 <= month <= 12:
                    continue
                network = str(record.get("rete") or "SCIA").strip()
                name = str(record.get("anagrafica") or "Stazione SCIA").strip()
                key = (network, name, year, month, variable)
                if key in seen:
                    continue
                seen.add(key)
                station_hash = hashlib.sha1(f"{network}|{name}".encode("utf-8")).hexdigest()[:16]
                timestamp = pd.Timestamp(
                    year=year, month=month, day=15, hour=12, tz="Europe/Rome"
                ).tz_convert("UTC")
                rows.append({
                    "station_id": f"scia:{station_hash}",
                    "station_name": name,
                    "network": f"SCIA/ISPRA - {network}",
                    "region": infer_region(network),
                    "latitude": None,
                    "longitude": None,
                    "elevation_m": None,
                    "timestamp": timestamp,
                    "variable": variable,
                    "value": value,
                    "unit": "°C",
                    "source_quality": "scia_indicatore_mensile_controllato",
                    "sample_count": _optional_number(record.get("ndati")),
                    "two_standard_deviations": _optional_number(record.get("2 dev standard")),
                })
    return pd.DataFrame(rows, columns=COLUMNS)


def infer_region(network: str) -> str:
    lowered = network.lower()
    mapping = {
        "valle d'aosta": "Valle d'Aosta",
        "piemonte": "Piemonte",
        "lombardia": "Lombardia",
        "veneto": "Veneto",
        "trentino": "Trentino-Alto Adige/Südtirol",
        "bolzano": "Trentino-Alto Adige/Südtirol",
        "fvg": "Friuli-Venezia Giulia",
        "liguria": "Liguria",
        "emilia": "Emilia-Romagna",
        "marche": "Marche",
    }
    return next((region for token, region in mapping.items() if token in lowered), "Italia")


def _optional_number(value: object) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return float(str(value).replace(",", "."))
    except ValueError:
        return None
