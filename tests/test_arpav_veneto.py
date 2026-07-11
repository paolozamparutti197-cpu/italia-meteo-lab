from __future__ import annotations

from italiameteolab.sources.arpav_veneto import (
    ArpavStation,
    merge_station_catalogs,
    parse_arpav_records,
)


def test_station_catalogs_are_merged_with_sensor_inventory() -> None:
    common = {
        "codice_stazione": 115, "codseqst": 300000069,
        "nome_stazione": "Adria - Bellombra", "provincia": "ROVIGO",
        "latitudine": 45.0156, "longitudine": 12.0076, "altitude": -1,
    }
    stations = merge_station_catalogs({
        18: [{**common, "tipo": "TARIA2M"}],
        23: [{**common, "tipo": "PREC"}],
    })
    assert len(stations) == 1
    assert stations[0].sensors == {"TARIA2M", "PREC"}


def test_structured_daily_values_are_normalized() -> None:
    station = ArpavStation(
        "115", "300000069", "Adria - Bellombra", "ROVIGO",
        45.0156, 12.0076, -1, {"TARIA2M", "PREC", "UMID2M"},
    )
    records = [
        {"dataora": "2026-07-10T00:00:00", "tipo": "TARIA2M",
         "valore": '{"MINIMO":20.0,"MEDIO":26.8,"MASSIMO":32.3}'},
        {"dataora": "2026-07-10T00:00:00", "tipo": "UMID2M",
         "valore": '{"MINIMO":37,"MASSIMO":97}'},
        {"dataora": "2026-07-10T00:00:00", "tipo": "PREC", "valore": "4.2"},
    ]
    frame = parse_arpav_records(records, station)
    assert set(frame["variable"]) == {
        "temperature_min", "temperature_mean", "temperature_max",
        "humidity_min", "humidity_max", "precipitation",
    }
    assert frame.loc[frame["variable"] == "temperature_mean", "value"].iloc[0] == 26.8
    assert frame["source_quality"].eq("giornaliero_automatico_non_validato").all()
