from __future__ import annotations

import json

from italiameteolab.config import ensure_directories, load_settings
from italiameteolab.database import Database
from italiameteolab.ingestion.pipeline import _store_frame
from italiameteolab.sources.arpav_veneto import ArpavVenetoSource


def main() -> None:
    settings = load_settings()
    ensure_directories(settings)
    config = next(
        source for source in settings.values["sources"]
        if source.get("id") == "arpav_veneto"
    )
    database = Database(settings.path("database"))
    database.initialize()
    result = ArpavVenetoSource("arpav_veneto", config, settings.root).fetch()
    inserted, touched = _store_frame(
        database, "arpav_veneto", result.frame, result.raw_files
    )
    with database.connect() as connection:
        connection.execute(
            """INSERT OR REPLACE INTO source_metadata
            (source_id, plugin, status, last_checked_at, last_success_at,
             last_observation_at, details_json)
            VALUES ('arpav_veneto', 'arpav_veneto', 'ok', current_timestamp,
                    current_timestamp, ?, ?)""",
            [
                result.newest_observation,
                json.dumps({"raw_files": result.raw_files, "message": result.message}),
            ],
        )
    print(result.message)
    print(f"Righe nuove nel database: {inserted}")
    print(f"Stazioni ARPAV aggiornate: {len(touched)}")


if __name__ == "__main__":
    main()
