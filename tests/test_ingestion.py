from pathlib import Path

from italiameteolab.ingestion import update_sources
from italiameteolab.sources.local_csv import LocalCsvSource
from italiameteolab.sources.bolzano_realtime import normalize_rows


CSV = """station_id;station_name;region;timestamp;variable;value;unit
uno;Stazione Uno;Lazio;01/07/2020;temperatura_massima;31,5;°C
uno;Stazione Uno;Lazio;02/07/2020;pioggia;4,2;mm
"""


def test_local_csv_parses_italian_format(settings, tmp_path: Path):
    path = tmp_path / "input.csv"
    path.write_text(CSV, encoding="utf-8")
    source = LocalCsvSource("test", {"path": str(path), "delimiter": ";", "decimal": ",", "timezone": "Europe/Rome"}, settings.root)
    result = source.fetch()
    assert list(result.frame["variable"]) == ["temperature_max", "precipitation"]
    assert list(result.frame["value"]) == [31.5, 4.2]
    assert Path(result.raw_files[0]).exists()


def test_incremental_update_is_idempotent(settings, database, logger, tmp_path: Path):
    path = tmp_path / "input.csv"
    path.write_text(CSV, encoding="utf-8")
    settings.values["sources"] = [{"id": "local", "plugin": "local_csv", "enabled": True, "path": str(path), "delimiter": ";", "decimal": ","}]
    first = update_sources(settings, database, logger)
    second = update_sources(settings, database, logger)
    assert first["rows_inserted"] == 2
    assert second["rows_inserted"] == 0
    assert database.scalar("SELECT count(*) FROM observations_raw") == 2


def test_bolzano_parser_normalizes_units_and_decimal_comma():
    frame = normalize_rows([{"code": "B1", "name": "Bolzano", "lastUpdated": "2026-07-10T08:00:00", "latitude": "46,50", "longitude": "11,35", "altitude": 260, "t": "25.5", "n": "1.2", "ff": "36", "wMax": "72", "dd": "NE", "rh": "50", "p": "1012"}])
    values = frame.set_index("variable")["value"].to_dict()
    assert values["wind_mean"] == 10.0
    assert values["wind_gust"] == 20.0
    assert values["wind_direction"] == 45
    assert frame.iloc[0]["latitude"] == 46.5
