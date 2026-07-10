from __future__ import annotations

from italiameteolab.sources.arpae_realtime import parse_arpae_lines
from italiameteolab.sources.osmer_fvg import (
    OsmerStation,
    discover_osmer_stations,
    parse_osmer_table,
)


def test_arpae_parser_distinguishes_instant_min_max_and_15_minute_rain():
    record = {
        "network": "agrmet", "ident": None, "lon": 1227459, "lat": 4408903,
        "date": "2026-07-10T07:30:00Z",
        "data": [
            {"vars": {"B01019": {"v": "Carpineta"}, "B01194": {"v": "agrmet"},
                      "B05001": {"v": 44.08903}, "B06001": {"v": 12.27459},
                      "B07030": {"v": 113.0}}},
            {"timerange": [1, 0, 900], "vars": {"B13011": {"v": 0.2}}},
            {"timerange": [1, 0, 3600], "vars": {"B13011": {"v": 9.9}}},
            {"timerange": [0, 0, 900], "vars": {"B12101": {"v": 302.18}}},
            {"timerange": [2, 0, 900], "vars": {"B12101": {"v": 302.46}}},
            {"timerange": [3, 0, 900], "vars": {"B12101": {"v": 301.86}}},
            {"timerange": [254, 0, 0], "vars": {"B12101": {"v": 302.40},
                                                   "B13003": {"v": 48}}},
        ],
    }
    frame = parse_arpae_lines(iter([record]))
    values = frame.set_index("variable")["value"].to_dict()
    assert values["precipitation"] == 0.2
    assert round(values["temperature_mean"], 2) == 29.25
    assert round(values["temperature_max"], 2) == 29.31
    assert round(values["temperature_min"], 2) == 28.71
    assert values["humidity"] == 48
    assert set(frame["station_id"]) == {"arpae:agrmet:44.08903_12.27459"}


def test_osmer_station_discovery_excludes_retired_entries():
    html = """
    <select id="stazione">
      <option value="UDN@Udine@syn@46.0@13.2@90">Udine</option>
      <option value="OLD@Vecchia (fino al 2020)@syn@46.1@13.1@10">Vecchia</option>
    </select>
    """
    stations = discover_osmer_stations(html)
    assert [station.code for station in stations] == ["UDN"]


def test_osmer_daily_table_is_normalized_and_wind_converted():
    station = OsmerStation("UDN", "Udine", "UDN@Udine@syn@46@13.2@90", 46, 13.2, 90)
    html = """
    <table><tr><th>mese</th><th>giorno*</th><th>Pioggia mm</th>
    <th>Temp. min °C</th><th>Temp. med °C</th><th>Temp. max °C</th>
    <th>Umidità med %</th><th>Vento med km/h</th><th>Vento max km/h</th>
    <th>Dir. V. max °N</th><th>Press. med hPa</th></tr>
    <tr><td>7</td><td>9</td><td>1,2</td><td>17,0</td><td>23,5</td><td>29,0</td>
    <td>65</td><td>18</td><td>36</td><td>180</td><td>1013,2</td></tr></table>
    """
    frame = parse_osmer_table(html, station, 2026)
    values = frame.set_index("variable")["value"].to_dict()
    assert values["precipitation"] == 1.2
    assert values["temperature_mean"] == 23.5
    assert values["wind_mean"] == 5.0
    assert values["wind_gust"] == 10.0
    assert values["pressure"] == 1013.2
