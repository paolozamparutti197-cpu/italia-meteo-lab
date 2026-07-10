import json
from pathlib import Path

from italiameteolab.export import export_all


def test_export_creates_csv_json_and_geojson(settings, database, logger):
    with database.connect() as connection:
        connection.execute("INSERT INTO stations(station_id,name,region,latitude,longitude) VALUES ('s1','Test','Lazio',41.9,12.5)")
    result = export_all(settings, database, logger)
    output = Path(result["directory"])
    geo = json.loads((output / "stations.geojson").read_text(encoding="utf-8"))
    assert (output / "stations.csv").exists()
    assert (output / "events.json").exists()
    assert geo["features"][0]["geometry"]["coordinates"] == [12.5, 41.9]

