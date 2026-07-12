from pathlib import Path

from italiameteolab.dashboard import build_dashboard


def test_minimal_dashboard_is_offline(settings, database, logger):
    with database.connect() as connection:
        connection.execute("INSERT INTO stations(station_id,name,region,latitude,longitude) VALUES ('s1','Test','Lazio',41.9,12.5)")
    output = Path(build_dashboard(settings, database, logger))
    text = output.read_text(encoding="utf-8")
    assert output.exists()
    assert "Italia Meteo Lab" in text
    assert '<script src="http' not in text
    assert "const APP_DATA=" in text
    assert "Climate Detective · classifica nazionale" in text
    assert "Serie, normale e anomalie" in text
    assert "Stato delle fonti" in text
    assert 'id="stationActivity"' in text
    assert "Solo attive negli ultimi 7 giorni" in text
    assert "live_cutoff" in text
