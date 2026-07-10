from __future__ import annotations

import io
import tarfile

from italiameteolab.quality_control import validate_observations
from italiameteolab.sources.scia_archive import infer_region, parse_scia_archive


def _add_csv(archive: tarfile.TarFile, name: str, content: str) -> None:
    payload = content.encode("utf-8")
    member = tarfile.TarInfo(name)
    member.size = len(payload)
    archive.addfile(member, io.BytesIO(payload))


def test_scia_archive_parses_monthly_indicators_and_deduplicates(tmp_path):
    path = tmp_path / "scia.tar"
    header = "rete,anagrafica,anno,mese,Temperatura media,2 dev standard,ndati\n"
    row = "Regionale ARPA Veneto,Villafranca Veronese,1992,01,1.9,2.9,31\n"
    with tarfile.open(path, "w") as archive:
        _add_csv(archive, "T2M_MEAN/tempmean.csv", header + row)
        _add_csv(archive, "T2M_MEAN/tempmean_duplicate.csv", header + row)

    frame = parse_scia_archive(path, 1991, 2020)
    assert len(frame) == 1
    assert frame.iloc[0]["variable"] == "temperature_mean_monthly"
    assert frame.iloc[0]["value"] == 1.9
    assert frame.iloc[0]["sample_count"] == 31
    assert frame.iloc[0]["region"] == "Veneto"
    assert frame.iloc[0]["station_id"].startswith("scia:")


def test_scia_archive_keeps_monthly_min_and_max_as_distinct_variables(tmp_path):
    path = tmp_path / "scia.tar"
    with tarfile.open(path, "w") as archive:
        _add_csv(
            archive,
            "T2M_MAXMEAN/max.csv",
            "rete,anagrafica,anno,mese,Temperatura massima (media),2 dev standard,ndati\n"
            "Sinottica,Roma,2000,07,30.2,3.0,31\n",
        )
        _add_csv(
            archive,
            "T2M_MINMEAN/min.csv",
            "rete,anagrafica,anno,mese,Temperatura minima (media),2 dev standard,ndati\n"
            "Sinottica,Roma,2000,07,19.1,2.0,31\n",
        )
    frame = parse_scia_archive(path, 1991, 2020)
    assert set(frame["variable"]) == {
        "temperature_max_monthly_mean",
        "temperature_min_monthly_mean",
    }
    assert infer_region("Sinottica") == "Italia"


def test_monthly_indicators_are_not_flagged_as_daily_gaps(settings, database, logger):
    with database.connect() as connection:
        connection.execute("""
            INSERT INTO observations_raw
            (observation_id,station_id,station_name,observed_at,variable,value,unit,source_id)
            VALUES
            ('m1','scia:test','Test','2000-01-15T11:00:00Z','temperature_mean_monthly',5,'°C','scia'),
            ('m2','scia:test','Test','2000-02-15T11:00:00Z','temperature_mean_monthly',6,'°C','scia')
        """)
    result = validate_observations(settings, database, logger)
    assert result["suspect"] == 0
    with database.connect(read_only=True) as connection:
        flags = connection.execute(
            "SELECT flags_json FROM observations_validated ORDER BY observed_at"
        ).fetchall()
    assert all("time_gap" not in row[0] for row in flags)
