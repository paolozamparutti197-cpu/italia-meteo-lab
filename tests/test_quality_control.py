from italiameteolab.quality_control import validate_observations


def test_negative_precipitation_is_rejected(settings, database, logger):
    with database.connect() as connection:
        connection.execute("""
          INSERT INTO observations_raw(observation_id,station_id,station_name,observed_at,variable,value,unit,source_id)
          VALUES ('bad-rain','s1','S1','2020-01-01T00:00:00Z','precipitation',-2,'mm','test')
        """)
    counts = validate_observations(settings, database, logger)
    quality, flags = database.scalar("SELECT quality FROM observations_validated WHERE observation_id='bad-rain'"), database.scalar("SELECT flags_json FROM observations_validated WHERE observation_id='bad-rain'")
    assert counts["rejected"] == 1
    assert quality == "rejected"
    assert "outside_physical_range" in str(flags)


def test_latest_source_revision_is_used_without_deleting_raw(settings, database, logger):
    with database.connect() as connection:
        connection.execute("""
          INSERT INTO observations_raw
            (observation_id,station_id,station_name,observed_at,variable,value,unit,source_id,ingested_at)
          VALUES
            ('version-1','s1','S1','2026-07-09T12:00:00Z','temperature_mean',20,'°C','meteohub','2026-07-09T12:10:00Z'),
            ('version-2','s1','S1','2026-07-09T12:00:00Z','temperature_mean',21.5,'°C','meteohub','2026-07-10T06:00:00Z')
        """)
    validate_observations(settings, database, logger)
    assert database.scalar("SELECT count(*) FROM observations_raw") == 2
    assert database.scalar("SELECT count(*) FROM observations_validated") == 1
    assert database.scalar("SELECT value FROM observations_validated") == 21.5
