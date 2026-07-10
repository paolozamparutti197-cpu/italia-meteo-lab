from datetime import date

from italiameteolab.climatology import calculate_climatologies


def test_climatology_percentiles_and_trend(settings, database, logger):
    with database.connect() as connection:
        for year, value in zip((1991, 1995, 2000, 2005, 2010, 2015), (20, 21, 22, 23, 24, 25)):
            connection.execute("INSERT INTO daily_summary VALUES ('s1',?,'temperature_max',?,?,?, ?,1,1)", [date(year, 7, 1), value, value, value, value])
    result = calculate_climatologies(settings, database, logger)
    row = None
    with database.connect(read_only=True) as connection:
        row = connection.execute("SELECT sample_count,p95,sens_slope FROM climatologies").fetchone()
    assert result["groups"] == 1
    assert row[0] == 6
    assert row[1] > 24
    assert row[2] > 0

