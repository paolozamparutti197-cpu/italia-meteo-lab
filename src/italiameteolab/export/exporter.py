from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

import pandas as pd

from ..config import Settings
from ..database import Database


EXPORT_TABLES = ["stations", "observations_validated", "daily_summary", "monthly_summary", "annual_summary", "climatologies", "extremes", "climate_indices", "detected_events", "source_metadata", "update_log"]


def export_all(settings: Settings, database: Database, logger: logging.Logger) -> dict[str, object]:
    output = settings.path("exports")
    output.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    frames: dict[str, pd.DataFrame] = {}
    with database.connect(read_only=True) as connection:
        for table in EXPORT_TABLES:
            frame = connection.execute(f"SELECT * FROM {table}").fetchdf()
            frames[table] = frame
            counts[table] = len(frame)
            frame.to_csv(output / f"{table}.csv", index=False)
    events = _json_records(frames["detected_events"])
    (output / "events.json").write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "stations.geojson").write_text(json.dumps(_geojson(frames["stations"]), ensure_ascii=False, indent=2), encoding="utf-8")
    status = {"generated_at": datetime.now().astimezone().isoformat(), "counts": counts, "database_schema": 1}
    (output / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    report = _markdown_report(frames, status)
    (output / "report.md").write_text(report, encoding="utf-8")
    (output / "report.html").write_text(_html_report(report), encoding="utf-8")
    changelog = _changelog(frames["update_log"], counts)
    (output / "CHANGELOG_AUTO.md").write_text(changelog, encoding="utf-8")
    logger.info("Export completato: %s", output)
    return {"directory": str(output), "counts": counts}


def _json_records(frame: pd.DataFrame) -> list[dict[str, object]]:
    if frame.empty: return []
    return json.loads(frame.to_json(orient="records", date_format="iso"))


def _geojson(stations: pd.DataFrame) -> dict[str, object]:
    features = []
    for row in stations.to_dict(orient="records"):
        lat, lon = row.get("latitude"), row.get("longitude")
        if pd.isna(lat) or pd.isna(lon): continue
        properties = {key: _safe(value) for key, value in row.items() if key not in ("latitude", "longitude")}
        features.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [float(lon), float(lat)]}, "properties": properties})
    return {"type": "FeatureCollection", "features": features}


def _markdown_report(frames: dict[str, pd.DataFrame], status: dict[str, object]) -> str:
    events = frames["detected_events"].sort_values("start_date", ascending=False).head(20) if not frames["detected_events"].empty else pd.DataFrame()
    lines = ["# Italia Meteo Lab — rapporto automatico", "", f"Generato: `{status['generated_at']}`", "", "## Stato", "", f"- Stazioni: **{len(frames['stations'])}**", f"- Osservazioni validate: **{len(frames['observations_validated'])}**", f"- Eventi rilevati: **{len(frames['detected_events'])}**", "", "## Eventi recenti", ""]
    if events.empty:
        lines.append("Nessun evento rilevato con i criteri e il campione disponibili.")
    else:
        lines.extend(["| Data | Stazione | Tipo | Livello | Spiegazione |", "|---|---|---|---|---|"])
        for row in events.to_dict(orient="records"):
            explanation = str(row.get("explanation", "")).replace("|", "\\|")
            lines.append(f"| {row['start_date']} | {row['station_id']} | {row['event_type']} | {row['level']} | {explanation} |")
    lines.extend(["", "## Avvertenza", "", "I risultati sono automatici e dipendono da copertura, qualità e omogeneità delle serie. Verificare gli eventi presso la fonte ufficiale prima della pubblicazione.", ""])
    return "\n".join(lines)


def _html_report(markdown: str) -> str:
    import html
    escaped = html.escape(markdown)
    return f"<!doctype html><html lang='it'><head><meta charset='utf-8'><title>Italia Meteo Lab</title><style>body{{font:16px/1.55 Segoe UI,sans-serif;max-width:1000px;margin:40px auto;padding:0 20px;color:#172a3a}}pre{{white-space:pre-wrap;background:#f3f7fa;padding:24px;border-radius:12px}}</style></head><body><pre>{escaped}</pre></body></html>"


def _changelog(log: pd.DataFrame, counts: dict[str, int]) -> str:
    latest = log.sort_values("started_at").iloc[-1].to_dict() if not log.empty else {}
    return ("# Changelog automatico\n\n"
            f"Aggiornamento: {datetime.now().astimezone().isoformat()}\n\n"
            f"- Stato pipeline: {latest.get('status', 'non disponibile')}\n"
            f"- Stazioni aggiornate: {latest.get('stations_updated', 0)}\n"
            f"- Nuovi dati: {latest.get('rows_inserted', 0)}\n"
            f"- Eventi rilevati: {counts.get('detected_events', 0)}\n")


def _safe(value: object) -> object:
    if value is None or (isinstance(value, float) and pd.isna(value)): return None
    if isinstance(value, (pd.Timestamp, datetime)): return value.isoformat()
    if hasattr(value, "item"): return value.item()
    return value

