from datetime import date, timedelta

from italiameteolab.detection import detect_events


def test_extreme_temperature_event_is_explainable(settings, database, logger):
    with database.connect() as connection:
        connection.execute("INSERT INTO stations(station_id,name,region) VALUES ('s1','Test','Lazio')")
        for year, value in zip((2000, 2001, 2002, 2003, 2004, 2005, 2020), (30, 31, 29, 32, 30.5, 31.5, 42)):
            connection.execute("INSERT INTO daily_summary VALUES ('s1',?,'temperature_max',?,?,?, ?,1,1)", [date(year, 7, 10), value, value, value, value])
    result = detect_events(settings, database, logger)
    assert result["events"] >= 1
    with database.connect(read_only=True) as connection:
        row = connection.execute("SELECT level, historical_rank, explanation FROM detected_events WHERE start_date='2020-07-10'").fetchone()
    assert row[0] == "potenzialmente record"
    assert row[1] == 1
    assert "percentile" in row[2]


def _daily(connection, station: str, day: date, variable: str, value: float) -> None:
    connection.execute(
        "INSERT INTO daily_summary VALUES (?,?,?,?,?,?,?,1,1)",
        [station, day, variable, value, value, value, value],
    )


def test_heatwave_uses_configured_climate_baseline(settings, database, logger):
    settings.values["detection"]["lookback_days"] = 30
    with database.connect() as connection:
        connection.execute("INSERT INTO stations(station_id,name,region) VALUES ('heat','Test','Lazio')")
        for year in range(1991, 2021):
            _daily(connection, "heat", date(year, 7, 10), "temperature_max", 29 + year % 3)
        for offset in range(3):
            _daily(
                connection, "heat", date(2026, 7, 8) + timedelta(days=offset),
                "temperature_max", 40 + offset,
            )
    result = detect_events(settings, database, logger)
    assert result["events"] >= 4
    with database.connect(read_only=True) as connection:
        event = connection.execute("""
            SELECT start_date,end_date,baseline_label,explanation
            FROM detected_events WHERE event_type='ondata_di_calore'
        """).fetchone()
    assert event[:3] == (date(2026, 7, 8), date(2026, 7, 10), "1991-2020")
    assert "90° percentile" in event[3]


def test_multiday_rain_has_percentile_and_historical_rank(settings, database, logger):
    settings.values["detection"]["lookback_days"] = 30
    with database.connect() as connection:
        connection.execute("INSERT INTO stations(station_id,name,region) VALUES ('rain','Test','Liguria')")
        for offset in range(31):
            _daily(
                connection, "rain", date(2000, 10, 1) + timedelta(days=offset),
                "precipitation", float(offset % 4),
            )
        for offset, value in enumerate((50.0, 60.0, 40.0)):
            _daily(
                connection, "rain", date(2026, 10, 1) + timedelta(days=offset),
                "precipitation", value,
            )
    detect_events(settings, database, logger)
    with database.connect(read_only=True) as connection:
        event = connection.execute("""
            SELECT percentile,historical_rank,baseline_label,explanation
            FROM detected_events
            WHERE event_type='accumulo_multigiornaliero' AND variable='precipitation_2d'
        """).fetchone()
    assert event is not None
    assert event[0] >= 98
    assert event[1] == 1
    assert event[2] == "1991-2020"
    assert "rango 1" in event[3]


def test_no_alert_without_sufficient_historical_reference(settings, database, logger):
    settings.values["detection"]["lookback_days"] = 30
    with database.connect() as connection:
        connection.execute("INSERT INTO stations(station_id,name,region) VALUES ('short','Test','Sicilia')")
        for offset in range(3):
            _daily(
                connection, "short", date(2026, 8, 1) + timedelta(days=offset),
                "temperature_max", 49.0,
            )
    assert detect_events(settings, database, logger) == {"events": 0}


def test_scia_monthly_indicator_is_compared_with_1991_2020(settings, database, logger):
    settings.values["detection"]["lookback_days"] = 730
    variable = "temperature_mean_monthly"
    with database.connect() as connection:
        connection.execute("INSERT INTO stations(station_id,name,region) VALUES ('monthly','Test','Italia')")
        for year in range(1991, 2021):
            _daily(connection, "monthly", date(year, 7, 15), variable, 20 + year % 3)
        _daily(connection, "monthly", date(2021, 7, 15), variable, 27.0)
    detect_events(settings, database, logger)
    with database.connect(read_only=True) as connection:
        event = connection.execute("""
            SELECT level,baseline_label,historical_rank,explanation
            FROM detected_events WHERE station_id='monthly'
        """).fetchone()
    assert event[0] == "potenzialmente record"
    assert event[1] == "1991-2020"
    assert event[2] == 1
    assert "temperatura media mensile" in event[3].lower()
